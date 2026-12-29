"""Playback proxy for AiDot cloud event clips.

The AiDot cloud only ever returns a *type-2 HLS* (``.m3u8``) playback URL for an
event clip (``getEventVideoUrl`` offers no MP4).  Those HLS segments are
**H.265/HEVC video + AAC audio**, which browsers cannot decode via MSE - so
feeding the playlist (or its raw ``.ts`` segments) to a ``<video>`` element just
produces an endless "loading" flicker no remux or MIME tweak can fix.

This view fixes playback by handing the ``.m3u8`` URL to **ffmpeg** and serving
a real ``video/mp4`` the browser can play natively.  Two strategies are used:

* **HEVC passthrough** (Apple WebKit - Safari, iOS/macOS HA app): iOS and
  macOS support HEVC natively, so we remux the raw HEVC stream into an MP4
  container with ``-c:v copy`` - ~2 s instead of ~20 s for a cold clip.
  Prewarm always uses this path; ``get()`` uses it for any Apple WebKit
  ``User-Agent`` that is playing the clip.
* **H.264 transcode** (Chrome, Firefox, other non-WebKit clients, and every
  download): the HEVC video is decoded and re-encoded to H.264 (downscaled to
  1280 wide) so the clip plays everywhere.

Playing and saving want different things. A play wants the first frame soon,
so each client gets the encode it decodes fastest. A saved file wants to open
on whatever machine it ends up on, and HEVC does not play on Windows without
a paid codec extension. So a request with ``dl=1`` (the clip page's Download
button) always gets the H.264 encode, as an attachment; a play is never slowed
down for it.

Both strategies write a complete ``+faststart`` MP4 and serve it with
:class:`aiohttp.web.FileResponse`, which supports HTTP ``Range`` (``206``).
WebKit *requires* Range for ``<video>`` and refuses a chunked ``200`` stream, so
an MP4 cannot be served while it is still being written - hence file-first for
both paths. A cloud clip is there in whole and is ready in seconds. A card
recording takes as long to fetch as it plays, so sd_proxy.py serves that one as
HLS segments meanwhile.

* **Cache by ``eventUuid`` + codec**: finished files are promoted from a
  ``.part`` temp to the cache so replays are served instantly; entries are
  evicted on a size/age budget.
* **Auth**: the view is unauthenticated (``requires_auth = False``) because the
  media-browser ``<video>`` request carries no HA ``authSig``.  Instead the media
  source signs each playback URL with an HMAC over ``device + event + expiry``
  (:func:`sign_playback_url`) and the view verifies it (:func:`verify_sig`), so
  a leaked or guessed ``eventUuid`` can't be replayed against this endpoint past
  the expiry window.  The key is persisted in HA storage
  (:func:`async_load_url_secret`), so a signed link survives a restart.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import logging
import os
import secrets
import re
import time
import unicodedata
import urllib.parse
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, ClassVar, Literal, overload

from aidot_cameras.camera import hwaccel
from aiohttp import web

from homeassistant.helpers.http import HomeAssistantView
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import SD_CLIP_MAX_AGE_S
from .coordinator import (
    AidotCameraUpdateCoordinator,
    get_camera_coordinators,
    registry_device_name,
)

_LOGGER = logging.getLogger(__name__)

PROXY_PATH = "/api/aidot/video"

# Cache budget for transcoded clips (clips are short; this holds plenty).
# Kept under the config directory's .cache/, which Supervisor (HA OS) backups
# skip: it is a regenerable cache of up to CACHE_MAX_BYTES that has no place in
# a backup. One relative path, so hass.config.path() takes it as one argument.
CACHE_DIRNAME = os.path.join(".cache", "aidot", "clips")
# Where the cache used to live, directly in the config directory (and so in
# every backup). Emptied of its clips on setup; see remove_legacy_clip_cache.
LEGACY_CACHE_DIRNAME = "aidot_clips"
CACHE_MAX_BYTES = 512 * 1024 * 1024  # 512 MiB total
CACHE_MAX_AGE = 24 * 3600  # 24 h
# Card recordings (sd_proxy.py) share the directory and the size budget under
# this prefix, and are kept longer: replaying one costs a camera session.
SD_CACHE_PREFIX = "sd_"

# ffmpeg input flags shared by every attempt.  The protocol whitelist is the
# minimum HLS-over-HTTPS needs (``crypto`` for AES-128 keyed segments); ``file``
# is deliberately excluded so a malicious playlist can't make ffmpeg read local
# files.  We also only ever feed ffmpeg a URL we resolved server-side from the
# AiDot cloud - never a client-supplied one - so there is no SSRF surface.
_INPUT_ARGS = (
    "-hide_banner",
    "-loglevel",
    "error",
    "-nostdin",
    # Start emitting output sooner: cap input probing (the default ~5s/5MB
    # analyse delays the first frame).  2s/2MB still reliably detects the
    # HEVC+AAC streams in the first HLS segment.  Never "-fflags +nobuffer": it
    # drops every packet read while probing - the clip's whole first segment,
    # with the motion that triggered its notification (2026-10-07).
    "-analyzeduration",
    "2000000",
    "-probesize",
    "2000000",
    "-protocol_whitelist",
    "https,tls,tcp,crypto,http",
)
# Output args shared by every plan: write a complete +faststart MP4 so
# FileResponse can serve it with Range (required by WebKit for <video>).
OUTPUT_ARGS = (
    # Start the clip at 0. The cloud's HLS starts its timestamps a few seconds
    # in (3.16 s on an A001513 clip); ffmpeg keeps that offset, and Safari -
    # where a notification tap opens the clip - would show the gap as blank
    # picture before anything played.
    "-avoid_negative_ts",
    "make_zero",
    "-movflags",
    "+faststart",
    "-f",
    "mp4",
)

# HEVC passthrough plan: remux the raw HEVC stream into an MP4 container without
# decode/encode.  Safari and the iOS HA app support HEVC natively, so this is
# the fast path for WebKit clients (~2 s vs ~20 s for a full transcode on Pi).
# -tag:v hvc1 is required: Safari/iOS refuse the hev1 fourcc that ffmpeg writes
# by default for stream-copy; hvc1 carries in-band parameter sets and plays fine.
_HEVC_PASSTHROUGH_PLAN: tuple[str, list[str], list[str]] = (
    "hevc-passthrough",
    [],
    ["-c:v", "copy", "-tag:v", "hvc1"],
)

_TRANSCODE_TIMEOUT = 300  # hard ceiling for one ffmpeg transcode

# hass.data key of the hardware-encoder probe: a future resolving to the
# library's encoder verdict (hwaccel.probe_encoder). One per Home Assistant run.
_HW_PROBE = "aidot_hw_encoder_probe"
# HEVC passthrough is ~2 s per clip on Pi; pre-warm more clips so tapping any
# of the most recent ones plays instantly.
_PREWARM_COUNT = 5  # recent clips to warm ahead on browse

# The registered view (singleton) - lets the media source pre-warm the cache.
_instance: "AidotVideoProxyView | None" = None

# One transcode at a time per event so concurrent plays share a cache entry
# instead of racing two ffmpeg runs onto the same file.
_EVENT_LOCKS: dict[str, asyncio.Lock] = {}

# Cap concurrent cold transcodes so several clips opened at once can't pin the
# CPU (each cold clip runs an ffmpeg).  Generous default - rarely blocks; caps
# runaway.  Override with AIDOT_MAX_TRANSCODES.
TRANSCODE_SEM = asyncio.Semaphore(int(os.environ.get("AIDOT_MAX_TRANSCODES", "3")))

# A motion push fires the instant motion is detected, but the recorded clip
# takes a few seconds to finish uploading to the cloud, so a tap on the push can
# reach this view before the clip's playback URL exists. Poll for it a bounded
# number of times (total ~ retries * delay) before giving up, so the common
# "tapped the notification" case just plays. Override with
# AIDOT_CLIP_READY_RETRIES / AIDOT_CLIP_READY_DELAY_S.
_CLIP_READY_RETRIES = int(os.environ.get("AIDOT_CLIP_READY_RETRIES", "5"))
_CLIP_READY_DELAY_S = float(os.environ.get("AIDOT_CLIP_READY_DELAY_S", "2.0"))
# Retry-After hint (seconds) on the "clip not ready yet" response.
_CLIP_RETRY_AFTER_S = 5


# --------------------------------------------------------------------------- #
# Signed-URL auth for the unauthenticated playback view
# --------------------------------------------------------------------------- #
# The <video> element fetches PROXY_PATH without HA's authSig, so the view can't
# use requires_auth. Instead the media source signs device+event+expiry with this
# secret and the view verifies it. This module-level value is a per-process
# fallback ONLY - a random secret good until async_load_url_secret runs at entry
# setup and swaps in the persisted one (or creates and persists it, on first
# run). With that in place, a signed URL - including the week-long links inside
# push notifications - survives an HA restart up to its own TTL rather than
# dying at the next process start.
_url_secret = secrets.token_bytes(32)
# Validity window for a signed playback URL. The media source mints it at browse
# time; the user taps a clip moments later, so a few hours is ample while still
# bounding indefinite replay of a leaked URL.
_URL_TTL = 6 * 3600
# Longer window for a link put INSIDE a push notification, which is tapped
# whenever the user next picks up their phone rather than moments after
# browsing. The secret is persisted (see async_load_url_secret below), so a
# minted link stays valid for this full window regardless of an HA restart.
NOTIFY_URL_TTL = 7 * 24 * 3600

STORAGE_KEY = "aidot_url_secret"
STORAGE_VERSION = 1

# Serializes the load-or-create body below so two config entries setting up
# concurrently can't both see an empty store, mint DIFFERENT secrets, and
# write the same file through independent Store instances (each Store has its
# own write lock, and atomic_writes defaults off, so interleaved writes could
# corrupt the JSON). _secret_loaded short-circuits every call after the first
# in this process: the store only needs to be consulted once per process, not
# once per config-entry reload, since _url_secret is a single module global.
_SECRET_LOCK = asyncio.Lock()
_secret_loaded = False


async def async_load_url_secret(hass: HomeAssistant) -> None:
    """Load (or create and persist) the URL-signing secret.

    The secret was per-process, which invalidated every signed clip link -
    including the week-long links inside push notifications - at each restart.
    Persisted under .storage it lives in the same trust domain as Home
    Assistant's own auth store; replay of a leaked URL is bounded by the
    link's TTL instead of the next restart. Idempotent and cheap to call
    again: once a secret has been loaded or created in this process, later
    calls (e.g. from a second config entry, or a reload) return immediately
    without touching the store. Tolerant of a missing, corrupt, or
    unwritable store (regenerates and keeps going on the in-memory secret
    rather than failing setup). A failed persist is not retried until the
    next restart - the freshly generated secret still serves this process,
    just without surviving it.
    """
    global _url_secret, _secret_loaded

    async with _SECRET_LOCK:
        if _secret_loaded:
            return

        from homeassistant.helpers.storage import Store

        store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        data = None
        try:
            data = await store.async_load()
        except Exception:  # corrupt store: regenerate below rather than fail setup
            _LOGGER.warning("URL-secret store unreadable; issuing a fresh secret")
        secret = None
        if isinstance(data, dict):
            raw = data.get("secret")
            if isinstance(raw, str):
                try:
                    candidate = bytes.fromhex(raw)
                except ValueError:
                    candidate = b""
                if len(candidate) == 32:
                    secret = candidate
        if secret is None:
            secret = secrets.token_bytes(32)
            try:
                await store.async_save({"secret": secret.hex()})
            except Exception:
                _LOGGER.warning(
                    "could not persist the clip-link signing key; "
                    "links will not survive a restart"
                )
        _url_secret = secret
        _secret_loaded = True


# A clip is meant to be PLAYED where it is opened, not saved. aiohttp's
# FileResponse infers video/mp4 from the extension but sends no
# Content-Disposition, and a bare MP4 navigation is exactly the case a WebView
# is entitled to treat as a download - which is how the notification's
# clickAction can end up saving a file instead of playing it. Saying "inline"
# explicitly is the standards-correct answer for content intended for playback
# and costs nothing on clients that already got it right.
#
# The filename is never the event id or anything else taken verbatim from the
# cloud or the request: it is built by clip_filename from the camera's name in
# Home Assistant's device registry and a time the URL's signature covers, both
# reduced to [A-Za-z0-9_-], so nothing outside that set can reach the header.
# The camera and the time tell saved clips apart: under one fixed name a
# second save overwrites the first or becomes "clip (2).mp4".
_CLIP_FALLBACK_NAME = "clip.mp4"
_SAFE_FILENAME = re.compile(r"[A-Za-z0-9_-]{1,80}\.mp4")
_NOT_SLUG = re.compile(r"[^A-Za-z0-9]+")


def _slug(label: str | None, limit: int = 40) -> str:
    """``label`` as ASCII letters and digits joined by ``_``; '' if none left."""
    ascii_label = (
        unicodedata.normalize("NFKD", label or "").encode("ascii", "ignore").decode()
    )
    return _NOT_SLUG.sub("_", ascii_label).strip("_")[:limit].strip("_")


def clip_filename(camera: str | None, when: datetime | None) -> str:
    """The download name of a clip: ``<camera>_<YYYY-MM-DD_HH-MM-SS>.mp4``.

    ``when`` is shown in Home Assistant's time zone. A part that is missing is
    left out; with neither the name is the old ``clip.mp4``.
    """
    slug = _slug(camera)
    parts = [slug] if slug else []
    if when is not None:
        parts.append(dt_util.as_local(when).strftime("%Y-%m-%d_%H-%M-%S"))
    if not parts:
        return _CLIP_FALLBACK_NAME
    # clip_response checks the result against _SAFE_FILENAME before it goes
    # into the header; that is the one place the header's safety is enforced.
    return "_".join(parts) + ".mp4"


def clip_response(
    cache_path: str, filename: str = _CLIP_FALLBACK_NAME, *, download: bool = False
) -> "web.FileResponse":
    """Serve a cached clip: inline for playback, or as an attachment for a
    download; named ``filename`` either way if it is saved."""
    if not _SAFE_FILENAME.fullmatch(filename):
        filename = _CLIP_FALLBACK_NAME
    disposition = "attachment" if download else "inline"
    return web.FileResponse(
        cache_path,
        headers={"Content-Disposition": f'{disposition}; filename="{filename}"'},
    )


def camera_label(hass: HomeAssistant, device_id: str) -> str | None:
    """The camera's name in Home Assistant (the user's own name if they set
    one), for a download name; None when it cannot be found."""
    try:
        coord = get_camera_coordinators(hass).get(device_id)
    except AttributeError:  # no config entries (a bare hass in tests)
        return None
    if coord is None:
        return None
    entry = getattr(coord, "config_entry", None)
    return registry_device_name(hass, getattr(entry, "entry_id", None), device_id)


def is_download(request: web.Request) -> bool:
    """A request for the clip as a file to keep (``dl=1``), not to play."""
    return request.query.get("dl") == "1"


def serve_hevc(request: web.Request) -> bool:
    """Whether this request gets the HEVC copy: an Apple WebKit client
    playing the clip. A download, and every other client, gets H.264."""
    return _is_webkit(request) and not is_download(request)


def _clip_error_response(status: str) -> web.Response:
    """Map a non-ok transcode outcome to its HTTP response.

    ``"not_ready"`` means the clip's playback URL could not be resolved yet -
    the cloud has not finished the recording - so no transcode was even
    attempted. That is transient and worth retrying, and it is a different thing
    from ffmpeg failing. Returning the same 502 "clip transcode failed" for both
    (the old behaviour) told a user tapping a motion push seconds after the
    event that transcoding failed when nothing was transcoded. Answer 503 with
    Retry-After so the client - and a human reading it - knows to try again
    shortly.

    Anything else is a genuine encode failure: ffmpeg ran and every plan failed.
    """
    if status == "not_ready":
        return web.Response(
            status=503,
            headers={"Retry-After": str(_CLIP_RETRY_AFTER_S)},
            text="clip not ready yet, try again shortly",
        )
    return web.Response(status=502, text="clip transcode failed")


def _compute_sig(device_id: str, event: str, exp: int) -> str:
    """HMAC-SHA256 over device+event+expiry, hex-encoded."""
    msg = f"{device_id}\n{event}\n{exp}".encode()
    return hmac.new(_url_secret, msg, hashlib.sha256).hexdigest()


def _cloud_event(event: str, event_time: str = "") -> str:
    """The signed name of a cloud event clip, prefixed like the card names in
    sd_proxy so the three views' signatures can never stand in for each other.

    ``event_time`` (Unix seconds, digits) is signed with it when the URL
    carries one, so the time in a clip's download name is one this
    integration issued; a URL without it - every one issued before it
    existed - is signed exactly as before and still verifies. The two are
    joined by NUL, which _safe_event refuses in an event id, so no event id
    can be made to sign the same as another event id plus a time.
    """
    return f"cloud:{event}\x00{event_time}" if event_time else f"cloud:{event}"


def _event_time_param(event_time: float | int | str | None) -> str:
    """``event_time`` as the ``t`` query value (whole Unix seconds), or ''."""
    try:
        t = int(event_time or 0)
    except (TypeError, ValueError):
        return ""
    return str(t) if 0 < t < 10**11 else ""


def cloud_event_seconds(event: Mapping[str, Any]) -> int | None:
    """A cloud event's time in whole Unix seconds (from ``eventTime``, else
    ``begin``, both milliseconds), or None. The one reader of it for clip
    URLs and identifiers, so a clip is named the same wherever it is opened."""
    raw = event.get("eventTime") or event.get("begin")
    try:
        t = int(float(raw) / 1000.0) if raw not in (None, "") else None
    except (TypeError, ValueError, OverflowError):
        return None
    return t if t and _event_time_param(t) else None


def event_time_suffix(event_time: float | int | None) -> str:
    """``@<seconds>`` to append to an event id in a media identifier or the
    clip page's path, or '' when there is no usable time. Writes only what
    split_event_time reads back, so a suffix can never stay on the id."""
    t = _event_time_param(event_time)
    return f"@{t}" if t else ""


def split_event_time(event_part: str) -> tuple[str, int | None]:
    """``uuid@seconds`` -> ``(uuid, seconds)``; the inverse of
    event_time_suffix. A part without a time (listed before the time was
    added, or a card recording) comes back whole, with None."""
    uuid, sep, tail = event_part.rpartition("@")
    if sep and uuid and _is_seconds(tail):
        return uuid, int(tail)
    return event_part, None


def _is_seconds(value: str) -> bool:
    """Whether ``value`` is exactly what _event_time_param writes: ASCII
    digits, no leading zero, below 10**11. str.isdigit() alone is not enough:
    it is also True for digits such as superscript two, which int() refuses."""
    return (
        value.isascii()
        and value.isdigit()
        and not value.startswith("0")
        and len(value) <= 11
    )


def _parse_event_time(value: str) -> datetime | None:
    """A ``t`` query value back as an aware UTC datetime; None if malformed."""
    if not _is_seconds(value):
        return None
    return datetime.fromtimestamp(int(value), tz=UTC)


def signed_url(
    path: str,
    device_id: str,
    param: str,
    value: str,
    signed_name: str,
    *,
    now: float | None = None,
    ttl: int | None = None,
    extra: Mapping[str, str] | None = None,
) -> str:
    """``path`` with the signed query every view here checks.

    ``param`` is the query name that carries ``value`` (the event id or the
    recording key); ``signed_name`` is the prefixed form the signature covers.
    ``extra`` query values ride along; the caller folds them into
    ``signed_name`` if they must be signed.
    """
    exp = int(
        (time.time() if now is None else now) + (_URL_TTL if ttl is None else ttl)
    )
    sig = _compute_sig(device_id, signed_name, exp)
    q = urllib.parse.urlencode(
        {"device": device_id, param: value, **(extra or {}), "exp": exp, "sig": sig}
    )
    return f"{path}?{q}"


def sign_playback_url(
    device_id: str,
    event: str,
    *,
    now: float | None = None,
    ttl: int | None = None,
    event_time: float | int | None = None,
) -> str:
    """Return a signed, time-limited proxy URL for an event clip.

    Called by the media source when resolving a clip to a playback URL. Binds the
    signature to ``device`` + ``event`` + ``exp`` so a token can't be replayed for
    a different clip or past its expiry. ``event_time`` (Unix seconds), when the
    caller knows it, names the downloaded file and is signed too.
    """
    t = _event_time_param(event_time)
    return signed_url(
        PROXY_PATH,
        device_id,
        "event",
        event,
        _cloud_event(event, t),
        now=now,
        ttl=ttl,
        extra={"t": t} if t else None,
    )


@contextlib.asynccontextmanager
async def keyed_lock(key: str):
    """One holder per key; the lock is dropped from the shared table once
    nobody holds or awaits it."""
    lock = _EVENT_LOCKS.setdefault(key, asyncio.Lock())
    try:
        async with lock:
            yield
    finally:
        # Bound _EVENT_LOCKS growth, but evict only when nobody holds OR awaits
        # the lock. release() wakes a queued waiter before lock.locked() flips
        # back, so a bare not-locked check can drop a lock a pending waiter
        # still references - letting a second ffmpeg encode race the same cache
        # path. _waiters stays non-empty until the woken waiter actually
        # resumes, so it closes that window.
        if not lock.locked() and not getattr(lock, "_waiters", None):
            _EVENT_LOCKS.pop(key, None)


def verify_sig(
    device_id: str, event: str, exp_raw: str, sig: str, *, now: float | None = None
) -> bool:
    """Validate a signed playback URL: signature matches and not expired."""
    try:
        exp = int(exp_raw)
    except (TypeError, ValueError):
        return False
    if exp < (time.time() if now is None else now):
        return False
    return hmac.compare_digest(_compute_sig(device_id, event, exp), sig or "")


def signed_at(exp: str) -> int:
    """When a URL with this (verified) expiry was signed, if for the usual time."""
    return int(exp) - _URL_TTL


async def async_resolve_event_url(
    coord: AidotCameraUpdateCoordinator, event_uuid: str
) -> str | None:
    """Resolve an event's playback (``.m3u8``) URL.

    ``async_get_event_video_media`` returns ``(url, mime)``; when it has nothing,
    ``async_get_event_video_url`` is asked as well.
    """
    dc = coord.device_client
    result = await dc.async_get_event_video_media(event_uuid)
    if result:
        url = result[0]
        if url:
            return url
    return await dc.async_get_event_video_url(event_uuid)


async def async_prewarm_events(device_id: str, event_uuids: list[str]) -> None:
    """Transcode the most recent clips to the cache ahead of a user play.

    Called by the media source when a camera's event list is browsed, so tapping
    a recent clip plays instantly instead of waiting on a cold transcode.  Runs
    sequentially (one clip at a time) and is fully best-effort.
    """
    view = _instance
    if view is None:
        return
    for event_uuid in event_uuids[:_PREWARM_COUNT]:
        await view.warm(device_id, event_uuid)


def start_hw_encoder_probe(
    hass: HomeAssistant,
) -> asyncio.Future[hwaccel.EncoderPlan]:
    """Prove the hardware encoder off the event loop, once per Home Assistant run.

    Started at setup, so the first clip does not wait out the test encodes; a
    clip that comes first starts it itself. Resolves to the library's
    ``EncoderPlan``, a software one when no hardware encoder works. The library
    keeps that verdict on disk, keyed to the ffmpeg build.
    """
    probe = hass.data.get(_HW_PROBE)
    if probe is None:
        probe = hass.data[_HW_PROBE] = asyncio.ensure_future(
            hass.async_add_executor_job(hwaccel.probe_encoder, "h264")
        )

        def _forget_a_failure(fut: asyncio.Future[hwaccel.EncoderPlan]) -> None:
            # A probe that raised (an executor refusing the job during a
            # reload, say) or was cancelled is no verdict: drop it, so the
            # next clip asks again rather than failing for the rest of the
            # run, and take its exception so asyncio does not report it
            # unretrieved.
            if not fut.cancelled() and fut.exception() is None:
                return
            if hass.data.get(_HW_PROBE) is fut:
                hass.data.pop(_HW_PROBE, None)
            if not fut.cancelled():
                _LOGGER.debug("encoder probe failed", exc_info=fut.exception())

        probe.add_done_callback(_forget_a_failure)
    return probe


def library_ffmpeg_binary() -> str:
    """The ffmpeg the library's encoder probe proved its plan with.

    A hardware plan is run with this binary, not Home Assistant's configured
    one: the probe's verdict (and its on-disk cache, keyed to the build) is
    about this build, and the two can differ on a host with more than one
    ffmpeg. Software encoding keeps Home Assistant's.
    """
    from aidot_cameras import settings as aidot_settings

    return aidot_settings.read("AIDOT_FFMPEG") or "ffmpeg"


def get_ffmpeg_binary(hass: HomeAssistant) -> str:
    """Return the configured ffmpeg binary path, or 'ffmpeg'."""
    try:
        from homeassistant.components.ffmpeg import get_ffmpeg_manager

        return get_ffmpeg_manager(hass).binary
    except Exception:
        return "ffmpeg"


def _safe_event(event: str) -> str | None:
    """Validate an event id, returning it unchanged, or ``None`` if unsafe.

    The id is kept verbatim (event uuids look like ``v1:<uuid>`` - the colon is
    significant and must survive for the library re-fetch).  Only path-traversal
    and absurd lengths are rejected; the filesystem-safe form is derived
    separately by :func:`_cache_name`.
    """
    if not event or len(event) > 200:
        return None
    if "/" in event or "\\" in event or ".." in event or "\x00" in event:
        return None
    return event


#: Bumped when the cached file's contents change, so clips cached by an older
#: version (v2: clips start at 0; v3: they keep their opening seconds) are made
#: again instead of served.
_CACHE_VERSION = "v3"


def _cache_name(event: str) -> str:
    """Derive a filesystem-safe cache filename stem from an event id."""
    safe = "".join(c if (c.isalnum() or c in "-_.") else "_" for c in event)
    return f"{safe}_{_CACHE_VERSION}"


def ffmpeg_stderr_line(err: bytes | None) -> str:
    """Decode and truncate ffmpeg stderr for a log line."""
    return (err or b"").decode("utf-8", "replace").strip()[:300]


def _is_webkit(request: web.Request) -> bool:
    """Return True for Apple WebKit clients (iOS/macOS Safari, HA app) that natively decode HEVC."""
    ua = request.headers.get("User-Agent", "")
    if "Chrome" in ua or "AppleWebKit" not in ua:
        return False
    return any(p in ua for p in ("iPhone", "iPad", "iPod", "Macintosh", "Mac OS"))


class AidotVideoProxyView(HomeAssistantView):
    """Transcode an AiDot event clip's HLS stream to a playable MP4."""

    url = PROXY_PATH
    name = "api:aidot:video"
    # The media-browser play dialog fetches this URL in a <video> element without
    # adding HA's authSig, so the view must self-authenticate.  Access is gated by
    # the media source's HMAC signature (device+event+expiry; see verify_sig); the
    # only thing fed to ffmpeg is a CloudFront URL we resolve server-side (never a
    # client-supplied one) - so no SSRF surface.
    requires_auth = False

    #: The binaries that could not be started, each logged once.
    _ffmpeg_missing: ClassVar[set[str]] = set()

    def __init__(self, hass: HomeAssistant) -> None:
        """Capture hass at registration (avoids relying on request.app keys)."""
        global _instance
        self.hass = hass
        self._cache_dir = hass.config.path(CACHE_DIRNAME)
        _instance = self

    def _variant(self, event: str, hevc: bool) -> tuple[str, str]:
        """``(cache_path, lock_key)`` of one encode of ``event``."""
        stem = _cache_name(event)
        if hevc:
            return os.path.join(self._cache_dir, f"{stem}_hevc.mp4"), f"{event}:hevc"
        return os.path.join(self._cache_dir, f"{stem}.mp4"), event

    async def warm(self, device_id: str, event_uuid: str) -> None:
        """Best-effort: remux a clip to the HEVC cache ahead of a user play.

        Uses HEVC passthrough (fast) so iOS plays instantly.  Skips clips
        already cached or currently being produced.  Shares the per-event lock
        and semaphore with interactive plays, so a concurrent play just waits
        and is then served the cached file.
        """
        event = _safe_event(event_uuid)
        if not event:
            return
        cache_path, lock_key = self._variant(event, True)
        try:
            await self._produce_clip(
                device_id,
                event,
                cache_path,
                lock_key,
                hevc=True,
                wait_ready=False,
                skip_if_busy=True,
                recheck=is_usable,
            )
        except Exception as exc:
            _LOGGER.debug("aidot clip prewarm failed for %s: %s", event, exc)

    async def get(self, request: web.Request) -> web.StreamResponse:
        """Serve an MP4 for the requested event clip.

        Takes only ``device`` + ``event``; the playback URL is resolved
        server-side from the AiDot cloud - a client-supplied ``url`` is never
        trusted (would be an SSRF/LFI vector on this unauthenticated endpoint).

        WebKit (Safari / iOS HA app) playing it: remux HEVC directly - fast,
        no transcode. Other clients (Chrome, Firefox), and any download
        (``dl=1``): transcode to H.264, which plays on any machine.
        """
        device_id = request.query.get("device", "")
        event = _safe_event(request.query.get("event", ""))
        if not event:
            return web.Response(status=400, text="event parameter required")
        t = request.query.get("t", "")
        when = _parse_event_time(t) if t else None
        if t and when is None:
            return web.Response(status=403, text="invalid or expired signature")
        # This endpoint is unauthenticated; require the media source's signature
        # (HMAC over device+event[+time]+expiry) so a leaked/guessed event id
        # can't be replayed here past the short expiry window.
        if not verify_sig(
            device_id,
            _cloud_event(event, t),
            request.query.get("exp", ""),
            request.query.get("sig", ""),
        ):
            return web.Response(status=403, text="invalid or expired signature")

        hevc = serve_hevc(request)
        cache_path, lock_key = self._variant(event, hevc)
        status = await self._produce_clip(
            device_id,
            event,
            cache_path,
            lock_key,
            hevc=hevc,
            wait_ready=True,
            skip_if_busy=False,
            recheck=touch_if_usable,
        )
        if status != "ok":
            return _clip_error_response(status)
        return clip_response(
            cache_path,
            clip_filename(camera_label(self.hass, device_id), when),
            download=is_download(request),
        )

    @overload
    async def _produce_clip(
        self,
        device_id: str,
        event: str,
        cache_path: str,
        lock_key: str,
        *,
        hevc: bool,
        wait_ready: bool,
        skip_if_busy: Literal[False],
        recheck: Callable[[str], bool],
    ) -> str: ...

    @overload
    async def _produce_clip(
        self,
        device_id: str,
        event: str,
        cache_path: str,
        lock_key: str,
        *,
        hevc: bool,
        wait_ready: bool,
        skip_if_busy: bool,
        recheck: Callable[[str], bool],
    ) -> str | None: ...

    async def _produce_clip(
        self,
        device_id: str,
        event: str,
        cache_path: str,
        lock_key: str,
        *,
        hevc: bool,
        wait_ready: bool,
        skip_if_busy: bool,
        recheck: Callable[[str], bool],
    ) -> str | None:
        """See that ``cache_path`` holds the clip; the outcome, or None if skipped.

        The one sequence a play and a prewarm share. A clip already in the
        cache is the fast path. Otherwise one per-event lock serialises the
        plays and prewarms of that clip, so a concurrent play waits and is
        then served the cached file, and one semaphore bounds how many ffmpegs
        run at once.

        ``skip_if_busy`` returns None instead of queueing behind whoever holds
        the lock: a prewarm has nothing to add to a play already under way.
        ``recheck`` is the cache test run once the lock is held, since another
        request may have produced the clip while this one waited: a play
        touches the file to keep it hot, a prewarm only looks.
        """
        if await self.hass.async_add_executor_job(touch_if_usable, cache_path):
            return "ok"
        held = _EVENT_LOCKS.get(lock_key)
        if skip_if_busy and held is not None and held.locked():
            return None
        async with keyed_lock(lock_key):
            if await self.hass.async_add_executor_job(recheck, cache_path):
                return "ok"
            async with TRANSCODE_SEM:
                return await self._transcode_to_cache(
                    device_id, event, cache_path, hevc=hevc, wait_ready=wait_ready
                )

    async def _transcode_to_cache(
        self,
        device_id: str,
        event: str,
        cache_path: str,
        *,
        hevc: bool = False,
        wait_ready: bool = True,
    ) -> str:
        """Produce a clip MP4 in the cache; return the outcome.

        Returns ``"ok"`` when a usable file was cached, ``"not_ready"`` when the
        clip's playback URL could not be resolved (the cloud has not finished the
        recording yet - no ffmpeg was run), or ``"failed"`` when a URL resolved
        but every encoder plan failed. ``get`` maps these to 200 / 503 / 502 so a
        clip that is merely not ready yet is not reported as a transcode failure.

        ``wait_ready`` polls briefly for the URL (the interactive path); prewarm
        passes it False so warming a not-yet-uploaded clip does not block.

        When ``hevc=True``, remux the HEVC stream directly (passthrough) -
        fast for WebKit/iOS clients that support HEVC natively.  Otherwise
        transcode to H.264 for broad browser compatibility.

        Resolves the URL server-side, tries each plan, and on all-fail
        re-resolves a fresh signed URL once (expired-CloudFront case).  Writes
        a complete ``+faststart`` MP4 so FileResponse can serve it with Range.

        We deliberately do NOT abort on client disconnect: WebKit issues a Range
        request, gets nothing during the cold encode, and disconnects/retries -
        aborting would mean it never finishes.  The per-event lock ensures only
        one encode runs; it completes, caches, and the retry is served the file.
        """
        await self.hass.async_add_executor_job(ensure_dir, self._cache_dir)
        tmp_path = f"{cache_path}.part"
        try:
            url = (
                await self._resolve_when_ready(device_id, event)
                if wait_ready
                else await self._resolve_url(device_id, event)
            )
            if not url:
                return "not_ready"
            urls = [url]
            tried_refresh = False
            plans = await self._encoder_plans()
            if hevc:
                plans = [_HEVC_PASSTHROUGH_PLAN, *plans]
            while True:
                for plan_name, input_args, video_args in plans:
                    for candidate in urls:
                        # Always re-encode audio: -c:a copy preserves HLS per-segment
                        # DTS/PTS discontinuities verbatim, producing periodic jitter at
                        # the segment interval (~2-10 s).  Re-encoding establishes a
                        # monotonic clock.  Overhead is sub-second; -c:v copy is untouched.
                        argv = [
                            self._binary_for(plan_name),
                            *_INPUT_ARGS,
                            *input_args,
                            "-i",
                            candidate,
                            *video_args,
                            "-c:a",
                            "aac",
                            "-ac",
                            "2",
                            *OUTPUT_ARGS,
                            tmp_path,
                        ]
                        # Redact the signed, time-limited media URL from the
                        # argv log (bearer credential) - same policy as the
                        # event/thumbnail signed-URL truncation.
                        _safe_argv = [
                            "<signed-url>" if a == candidate else a for a in argv
                        ]
                        _LOGGER.debug(
                            "aidot clip plan=%s: %s", plan_name, " ".join(_safe_argv)
                        )
                        rc, err = await self._run_ffmpeg(argv)
                        if rc == 0 and await self.hass.async_add_executor_job(
                            is_usable, tmp_path
                        ):
                            await self.hass.async_add_executor_job(
                                finalize_clip,
                                tmp_path,
                                cache_path,
                                self._cache_dir,
                                CACHE_MAX_BYTES,
                                CACHE_MAX_AGE,
                            )
                            return "ok"
                        await self.hass.async_add_executor_job(unlink_quietly, tmp_path)
                        _LOGGER.debug(
                            "aidot clip plan=%s rc=%s err=%s",
                            plan_name,
                            rc,
                            ffmpeg_stderr_line(err),
                        )

                if tried_refresh:
                    _LOGGER.warning("aidot clip encode failed for event %s", event)
                    return "failed"
                tried_refresh = True
                fresh = await self._resolve_url(device_id, event)
                if not fresh:
                    # We already resolved a URL and tried to encode it; a URL we
                    # can no longer refresh is an encode failure, not "not ready".
                    return "failed"
                urls = [fresh]
        finally:
            await self.hass.async_add_executor_job(unlink_quietly, tmp_path)

    async def _run_ffmpeg(self, argv: list[str]):
        """Run one ffmpeg transcode to completion; return ``(returncode, stderr)``."""
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as exc:
            # This ffmpeg is gone; the next plan may run on another.
            if argv[0] not in self._ffmpeg_missing:
                self._ffmpeg_missing.add(argv[0])
                _LOGGER.warning("aidot clip: ffmpeg could not be started: %s", exc)
            return (-1, str(exc).encode())
        try:
            _, err = await asyncio.wait_for(
                proc.communicate(), timeout=_TRANSCODE_TIMEOUT
            )
        except TimeoutError:
            _LOGGER.warning("aidot clip: transcode timed out, killing ffmpeg")
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            try:
                await proc.communicate()
            except Exception:
                pass
            return (-1, b"transcode timed out")
        except asyncio.CancelledError:
            # It may have ended this very moment. That is not to take the
            # cancellation's place: the caller would carry on, uncancelled.
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            try:
                await proc.wait()
            except Exception:
                pass
            raise
        return (proc.returncode, err)

    async def _resolve_url(self, device_id: str, event: str) -> str | None:
        """Resolve the clip's signed HLS URL server-side from device+event."""
        coord = get_camera_coordinators(self.hass).get(device_id)
        if coord is None:
            _LOGGER.debug("aidot clip: no coordinator for device %s", device_id)
            return None
        try:
            return await async_resolve_event_url(coord, event)
        except Exception as exc:
            _LOGGER.debug("aidot clip url resolve failed: %s", exc)
            return None

    async def _resolve_when_ready(self, device_id: str, event: str) -> str | None:
        """Resolve the clip URL, retrying briefly while the cloud finishes it.

        A motion push fires the moment motion is detected; the recorded clip
        takes a few seconds to upload, so a tap right after the push finds no
        playback URL yet. Poll a bounded number of times before giving up, so
        the common case just plays instead of showing an error.
        """
        for attempt in range(_CLIP_READY_RETRIES + 1):
            url = await self._resolve_url(device_id, event)
            if url:
                return url
            if attempt < _CLIP_READY_RETRIES:
                await asyncio.sleep(_CLIP_READY_DELAY_S)
        return None

    def _ffmpeg_binary(self) -> str:
        return get_ffmpeg_binary(self.hass)

    def _binary_for(self, plan_name: str) -> str:
        """Home Assistant's ffmpeg for software plans and the passthrough; the
        library's, which proved it, for a hardware plan (library_ffmpeg_binary)."""
        if plan_name in ("libx264", _HEVC_PASSTHROUGH_PLAN[0]):
            return self._ffmpeg_binary()
        return library_ffmpeg_binary()

    async def _encoder_plans(self) -> list[tuple[str, list[str], list[str]]]:
        """Ordered (name, input_args, video_args) encoder plans, HW preferred.

        A hardware plan comes first only once a test encode has proven it (the
        library's hwaccel.probe_encoder); libx264 is always appended as the fallback, and
        because this is file-first a HW failure falls through to it before any
        bytes are served (a card recording's segments go on from where it
        failed: sd_proxy.py). ``input_args`` precede ``-i``; ``video_args`` are the
        output codec/filter options.
        """
        software = (
            "libx264",
            [],
            # Downscale 2560x1920 (5MP) -> 1280x960: ~halves the cold
            # transcode and shrinks the file - plenty for a media-browser
            # preview. -g 30 keeps keyframes ~2s apart for smooth scrubbing.
            [
                "-vf",
                "scale=1280:-2",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-g",
                "30",
                "-pix_fmt",
                "yuv420p",
            ],
        )
        hw = await self._detect_hw()
        return ([hw] if hw else []) + [software]

    async def _detect_hw(self) -> tuple[str, list[str], list[str]] | None:
        """The proven hardware plan, from the probe setup started."""
        plan = hwaccel.cached_encoder("h264")
        if plan is None:
            # Waited on, not shielded: a clip request that is cancelled must
            # not cancel the probe every later clip shares, and Python 3.14's
            # shield logs a probe that fails after its clip has gone as an
            # error of its own. start_hw_encoder_probe takes that failure.
            probe = start_hw_encoder_probe(self.hass)
            await asyncio.wait((probe,))
            if probe.cancelled() or probe.exception() is not None:
                # No verdict (start_hw_encoder_probe drops such a probe): this
                # clip encodes in software. A cancelled probe is read here
                # rather than through result(), which would raise a
                # CancelledError into a clip nobody cancelled.
                return None
            plan = probe.result()
        encoder = plan.encoder
        if plan.is_software or encoder is None:
            return None
        # input_args go before -i (a VAAPI device), output_args after it (the
        # upload filter and codec), exactly as the library's test encode ran.
        return (encoder, list(plan.input_args), list(plan.output_args))


# --------------------------------------------------------------------------- #
# Blocking helpers (run in executor)
# --------------------------------------------------------------------------- #
def ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def is_usable(path: str) -> bool:
    try:
        return os.path.getsize(path) > 0
    except OSError:
        return False


def touch_if_usable(path: str) -> bool:
    """Return True and refresh mtime if path is usable, for LRU promotion."""
    if not is_usable(path):
        return False
    try:
        os.utime(path, None)
    except OSError:
        pass
    return True


def unlink_quietly(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


def _is_legacy_cache_file(name: str) -> bool:
    """Whether ``name`` is a file this integration wrote to the old cache.

    Event clips (``<event>[_v<n>][_hevc].mp4``) and their ``.part`` temps, and
    card recordings (``sd_``-prefixed captures, audio and MP4s, their temps,
    and the marker beside a partial capture). Nothing else in that directory
    is touched.
    """
    if name.endswith((".mp4", ".mp4.part")):
        return True
    return name.startswith(SD_CACHE_PREFIX) and name.endswith(
        (".ts", ".alaw", ".alaw.part", ".incomplete")
    )


def remove_legacy_clip_cache(legacy_dir: str) -> int:
    """Delete the clips cached in the old location; return how many went.

    It is only a cache, so the files are removed rather than moved. Regular
    files whose names the cache uses are removed; anything else (another
    file, a subdirectory, a symlink) is left, and so is the directory unless
    that leaves it empty.
    """
    try:
        if os.path.islink(legacy_dir) or not os.path.isdir(legacy_dir):
            return 0
        names = os.listdir(legacy_dir)
    except OSError:
        return 0
    removed = 0
    for name in names:
        if not _is_legacy_cache_file(name):
            continue
        full = os.path.join(legacy_dir, name)
        try:
            if os.path.islink(full) or not os.path.isfile(full):
                continue
            os.unlink(full)
        except OSError:
            continue
        removed += 1
    try:
        os.rmdir(legacy_dir)  # only succeeds if nothing else was in it
    except OSError:
        pass
    return removed


def finalize_clip(
    tmp_path: str, cache_path: str, cache_dir: str, max_bytes: int, max_age: float
) -> None:
    os.replace(tmp_path, cache_path)
    _enforce_cache_limits(cache_dir, max_bytes, max_age)


def _enforce_cache_limits(cache_dir: str, max_bytes: int, max_age: float) -> None:
    try:
        entries = []
        now = time.time()
        total = 0
        for name in os.listdir(cache_dir):
            sd = name.startswith(SD_CACHE_PREFIX)
            # A card recording's raw capture (.ts) and its rebuilt audio
            # (.alaw) count too; a file still being written (.part) does not.
            if not (name.endswith(".mp4") or (sd and name.endswith((".ts", ".alaw")))):
                continue
            if ".part" in name:
                continue
            full = os.path.join(cache_dir, name)
            try:
                st = os.stat(full)
            except OSError:
                continue
            # Age eviction.
            if now - st.st_mtime > (SD_CLIP_MAX_AGE_S if sd else max_age):
                unlink_quietly(full)
                continue
            entries.append((st.st_mtime, st.st_size, full))
            total += st.st_size
        # Size eviction: drop oldest until under budget.
        for _mtime, size, full in sorted(entries):
            if total <= max_bytes:
                break
            unlink_quietly(full)
            total -= size
    except OSError:
        pass
