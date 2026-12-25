"""The entry's options as the library's per-client stream settings.

Each config entry builds its own ``StreamSettings`` and hands it to the account
client it creates (coordinator.py), so two entries never share these switches
and nothing is written to the process environment. The integration states
every one of them explicitly, so an ``AIDOT_*`` variable for these four does
not change what an entry runs with: the publish mode is what the user set, as
it was when the integration wrote the variables itself.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from aidot_cameras import StreamSettings

from .const import (
    CONF_CAMERA_AUDIO_DEFAULT,
    CONF_MAINS_IDLE_S,
    CONF_MAINS_IDLE_S_BY_CAMERA,
    CONF_PUBLISH_MODE,
    DEFAULT_CAMERA_AUDIO,
    DEFAULT_MAINS_IDLE_S,
    DEFAULT_PUBLISH_MODE,
    PUBLISH_MODES,
)

_LOGGER = logging.getLogger(__name__)


def publish_mode(options: Mapping[str, Any]) -> str:
    """The entry's publish mode; an unknown stored value reads as the default."""
    mode = options.get(CONF_PUBLISH_MODE, DEFAULT_PUBLISH_MODE)
    if mode not in PUBLISH_MODES:
        _LOGGER.warning("unknown publish mode %r; using %r", mode, DEFAULT_PUBLISH_MODE)
        return DEFAULT_PUBLISH_MODE
    return mode


def camera_audio_default(options: Mapping[str, Any]) -> bool:
    """Whether a camera's live stream carries its audio before its own switch
    has said: the per-camera "Camera audio" switch starts from this."""
    return bool(options.get(CONF_CAMERA_AUDIO_DEFAULT, DEFAULT_CAMERA_AUDIO))


def mains_warm_hold_s(options: Mapping[str, Any]) -> float:
    """The entry's own mains warm-hold window, in seconds."""
    return float(options.get(CONF_MAINS_IDLE_S, DEFAULT_MAINS_IDLE_S))


def camera_warm_hold_override(options: Mapping[str, Any], dev_id: str) -> float | None:
    """A mains camera's own warm-hold window, or None when it follows the entry's.

    A stored value that is not a number of seconds counts as none."""
    by_camera = options.get(CONF_MAINS_IDLE_S_BY_CAMERA)
    if not isinstance(by_camera, Mapping) or dev_id not in by_camera:
        return None
    try:
        return max(0.0, float(by_camera[dev_id]))
    except (TypeError, ValueError):
        return None


def camera_warm_hold_s(options: Mapping[str, Any], dev_id: str) -> float:
    """The warm-hold window a mains camera opens its sessions with."""
    override = camera_warm_hold_override(options, dev_id)
    return mains_warm_hold_s(options) if override is None else override


def with_camera_warm_hold(
    options: Mapping[str, Any], dev_id: str, seconds: float
) -> dict[str, Any]:
    """The options with this camera's warm-hold set to ``seconds``.

    Setting it to the entry's own window removes the camera's override, so it
    follows the integration-wide option again (and any later change of it).
    """
    out = dict(options)
    by_camera = dict(out.get(CONF_MAINS_IDLE_S_BY_CAMERA) or {})
    if float(seconds) == mains_warm_hold_s(options):
        by_camera.pop(dev_id, None)
    else:
        by_camera[dev_id] = int(seconds)
    if by_camera:
        out[CONF_MAINS_IDLE_S_BY_CAMERA] = by_camera
    else:
        out.pop(CONF_MAINS_IDLE_S_BY_CAMERA, None)
    return out


def stream_settings(options: Mapping[str, Any]) -> StreamSettings:
    """The library's stream settings for one entry's options."""
    direct_publish, hls_audio, hls_direct_ts = PUBLISH_MODES[publish_mode(options)]
    # Every field is stated, on or off: the library's defaults are on, so a
    # field left unset would mean on whatever the option says. The SDES video
    # offer is always pinned to H.264: in-sync audio needs the pin to feed its
    # stream, and without it a camera that flips to H.265 mid-session breaks
    # Media Source Extensions players.
    return StreamSettings(
        direct_publish=direct_publish,
        publish_aac=hls_audio,
        hls_direct_ts=hls_direct_ts,
        sdes_video_pt=96,
    )
