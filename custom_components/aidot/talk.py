"""Playing audio through a camera's speaker.

Shared by the ``aidot.talk`` action (camera.py) and the speaker media player
(media_player.py): resolve a media-source id or URL, transcode it with ffmpeg
to 8 kHz mono s16le PCM, and stream it to the camera over the session's audio
channel (DTLS and SDES cameras alike).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

from aidot_cameras.camera.constants import TALK_PCM_FRAME_BYTES, TALK_PCM_RATE
from aidot_cameras.device_client import CameraDeviceClient
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

#: Longest clip played through a speaker, in seconds: the ceiling of
#: aidot.talk's max_seconds and what the speaker media player plays up to.
MAX_SECONDS = 300


async def resolve_media(hass: HomeAssistant, media: str, entity_id: str | None) -> str:
    """Resolve a HA media-source id to a playable URL; pass URLs/paths through."""
    from homeassistant.components import media_source

    if media_source.is_media_source_id(media):
        item = await media_source.async_resolve_media(hass, media, entity_id)
        from homeassistant.components.media_player.browse_media import (
            async_process_play_media_url,
        )

        return async_process_play_media_url(hass, item.url)
    return media


def _is_home_assistant_url(hass: HomeAssistant, url: str) -> bool:
    """Does ``url`` point at this Home Assistant, as its own network settings
    know it? Such an address often has a certificate the machine itself does
    not trust: a self-signed one, or one for another of its names. ffmpeg
    checks certificates from 9.0 on. Not sure counts as no.
    """
    from homeassistant.helpers.network import is_hass_url

    try:
        return is_hass_url(hass, url) is True
    except Exception:
        _LOGGER.debug("could not tell whose address a clip has", exc_info=True)
        return False


async def decode_pcm_8k(
    hass: HomeAssistant, source: str, max_seconds: int = 35
) -> bytes:
    """Transcode any audio source to raw s16le 8 kHz mono PCM via ffmpeg."""
    from urllib.parse import urlparse

    scheme = urlparse(source).scheme.lower()
    if scheme not in ("http", "https"):
        _LOGGER.warning("aidot.talk: rejecting media source with scheme %r", scheme)
        return b""
    from .proxy import get_ffmpeg_binary

    binary = get_ffmpeg_binary(hass)
    # ffmpeg takes this option for an https address alone; with http it stops
    # with "Option not found".
    own_https = scheme == "https" and _is_home_assistant_url(hass, source)
    proc = await asyncio.create_subprocess_exec(
        binary,
        "-nostdin",
        "-protocol_whitelist",
        "http,https,tcp,tls",
        *(("-tls_verify", "0") if own_https else ()),
        "-t",
        str(max_seconds),
        "-i",
        source,
        "-f",
        "s16le",
        "-ar",
        str(TALK_PCM_RATE),
        "-ac",
        "1",
        "pipe:1",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        pcm, _ = await asyncio.wait_for(proc.communicate(), timeout=max_seconds + 5)
    except TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        await proc.communicate()
        pcm = b""
    except asyncio.CancelledError:
        # A cancelled service call must not abandon a process whose
        # stdout nobody reads (it would block on a full pipe forever).
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        try:
            await proc.wait()
        except Exception:
            pass
        raise
    return pcm


async def speak(
    hass: HomeAssistant,
    device_client: CameraDeviceClient,
    media: str,
    *,
    max_seconds: int,
    entity_id: str | None,
) -> None:
    """Play ``media`` through the camera's speaker; raise if it cannot."""
    source = await resolve_media(hass, media, entity_id)
    pcm = await decode_pcm_8k(hass, source, max_seconds=max_seconds)
    if not pcm:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="talk_no_audio",
            translation_placeholders={"media": media},
        )

    n = TALK_PCM_FRAME_BYTES
    frames = (pcm[i : i + n].ljust(n, b"\x00") for i in range(0, len(pcm), n))

    def _provider() -> bytes | None:
        return next(frames, None)

    ok = await device_client.async_speak(_provider, max_seconds=max_seconds)
    if not ok:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="talk_session_failed",
        )
