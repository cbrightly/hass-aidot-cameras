"""Talking to a camera from Home Assistant's camera card.

Home Assistant (2026.12, behind its "Two-way audio" preview feature) puts a
microphone button on the live view of a camera that declares the capability,
and sends the viewer's microphone to its go2rtc over WebRTC. This module is
the camera end of that: talk_endpoint receives the audio from this
integration's own go2rtc (the one the cameras publish into, or a relay beside
another: camera.py _talk_relay_url), and what arrives is played through the
camera's speaker over the session the viewer is already watching, the way a
clip is (talk.py).

One CardTalk per camera. Audio starts a talk; a talk ends when the audio
stops for a moment (the button released), when its connection closes (the
view closed), or at the same ceiling a clip has.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections import deque
from typing import Any

from aidot_cameras.camera.constants import TALK_PCM_FRAME_BYTES
from homeassistant.components import camera as camera_component
from homeassistant.core import HomeAssistant

from .talk import MAX_SECONDS
from .talk_endpoint import TalkListener

_LOGGER = logging.getLogger(__name__)

#: ``0`` keeps cameras out of the card's two-way audio whatever Home
#: Assistant's preview feature says.
ENV = "AIDOT_CARD_TALK"

#: Home Assistant's own names for its preview feature (camera/const.py).
_LABS_DOMAIN = "camera"
_LABS_FEATURE = "two_way_audio"

#: Frames held before the first is played, and again after the queue runs
#: dry: go2rtc forwards the microphone a packet at a time and the camera is
#: fed on a clock of its own, so with nothing in hand every late packet would
#: be a gap. 60 ms.
_PRIME_FRAMES = 3
#: The most kept waiting, oldest dropped first: what is said must not arrive
#: later and later. Half a second.
_MAX_FRAMES = 25
#: Silence on the connection after which the talk is over. The card stops
#: sending when the button is released and keeps the connection.
_QUIET_END_S = 1.5
#: After a talk the camera would not take, how long audio is dropped before
#: it is asked again.
_RETRY_S = 5.0
#: A talk rides the session the viewer is watching. With none there, this is
#: how long opening one may take before the talk is given up.
_OPEN_TIMEOUT_S = 15.0

#: A talk whose frames were being taken and have not been for this long is
#: not playing: the session that carried it has gone, or an ``aidot.talk``
#: clip took the camera's speaker. The library polls every 20 ms.
#:
#: The library ends a talk itself when its session closes, from the release
#: after 1.5.11; this still covers an older library, and the clip, which no
#: library release tells the displaced talk about.
_STALLED_S = 3.0


def capabilities() -> Any | None:
    """What a camera entity declares to get the card's microphone button.

    None on a Home Assistant that has no such declaration (before 2026.12),
    and when this is switched off: a button with nothing behind it would be
    worse than none.
    """
    if os.environ.get(ENV, "1") == "0":
        return None
    declare = getattr(camera_component, "CameraEntityCapabilities", None)
    return None if declare is None else declare(two_way_audio=True)


def wanted(hass: HomeAssistant, camera: Any | None = None) -> bool:
    """Whether the card's two-way audio is in use on this Home Assistant.

    Home Assistant shows the button only with its preview feature on, so
    nothing here changes a camera's stream until someone has switched it on.

    Once the feature leaves the preview features, Home Assistant reads it there
    as off and shows the button to everyone. What it tells its frontend about
    ``camera`` decides then: ``Camera.camera_capabilities``, which is what the
    button goes by. While it is a preview feature that says no more than the
    first question does, and less before the camera has a WebRTC provider, so
    it is asked second. It reads what we declare (``capabilities``) and calls
    nothing that would come back here. Without a camera to ask, only the
    preview feature answers.
    """
    if capabilities() is None:
        return False
    if _preview_feature_on(hass):
        return True
    try:
        resolved = getattr(camera, "camera_capabilities", None)
        return getattr(resolved, "two_way_audio", False) is True
    except Exception:
        _LOGGER.debug("could not read the camera's capabilities", exc_info=True)
        return False


def _preview_feature_on(hass: HomeAssistant) -> bool:
    """Whether Home Assistant's two-way audio preview feature is on."""
    try:
        from homeassistant.components.labs import async_is_preview_feature_enabled
    except ImportError:
        return False
    try:
        return bool(async_is_preview_feature_enabled(hass, _LABS_DOMAIN, _LABS_FEATURE))
    except Exception:
        _LOGGER.debug("could not read the two-way audio preview feature", exc_info=True)
        return False


class CardTalk:
    """One camera's talk from the card: its endpoint and what plays it."""

    def __init__(self, hass: HomeAssistant, name: str, device_client: Any) -> None:
        self._hass = hass
        self._name = name
        self._dc = device_client
        self._listener = TalkListener(name, self)
        self._pending = bytearray()
        # Appended in the event loop, taken by the library's talk pump, which
        # for an SDES camera runs in a thread; a deque is safe for that.
        self._frames: deque[bytes] = deque(maxlen=_MAX_FRAMES)
        self._primed = False
        self._closed = False
        self._last_audio = 0.0
        #: When the playing side last asked for a frame; None before it has.
        self._polled_at: float | None = None
        self._not_before = 0.0
        self._task: asyncio.Task[None] | None = None
        self._said_refused = False

    async def async_source(self) -> str:
        """The go2rtc source for this camera's return audio, started if need be."""
        await self._listener.async_start()
        return self._listener.url

    async def async_stop(self) -> None:
        await self._listener.async_stop()
        self._closed = True
        task = self._task
        if task is not None:
            task.cancel()

    @property
    def talking(self) -> bool:
        return self._task is not None

    # -- talk_endpoint.TalkSink ------------------------------------------- #

    def feed(self, pcm: bytes) -> None:
        now = time.monotonic()
        self._last_audio = now
        self._closed = False
        self._pending += pcm
        size = TALK_PCM_FRAME_BYTES
        while len(self._pending) >= size:
            self._frames.append(bytes(self._pending[:size]))
            del self._pending[:size]
        if (
            self._task is not None
            and self._polled_at is not None
            and now - self._polled_at > _STALLED_S
        ):
            # Nothing is taking the frames, and the talk would hold its place
            # until its time limit while the button did nothing. Ended here;
            # the audio that follows starts another.
            _LOGGER.info(
                "camera %s: talk from the card was no longer being played; ending it",
                self._name,
            )
            self._task.cancel()
            return
        if self._task is None and now >= self._not_before:
            task = self._hass.async_create_background_task(
                self._speak(), f"aidot card talk {self._name}"
            )
            # Home Assistant runs a new task at once, up to its first wait: a
            # talk refused on the spot is over before this line, and has
            # already cleared the handle it must not then be given.
            self._task = None if task.done() else task

    def end(self) -> None:
        self._closed = True
        self._pending.clear()

    # --------------------------------------------------------------------- #

    def _next_frame(self) -> bytes | None:
        """One 20 ms frame for the camera; b"" for silence; None when over."""
        self._polled_at = time.monotonic()
        if self._closed and not self._frames:
            return None
        if time.monotonic() - self._last_audio > _QUIET_END_S:
            return None
        if not self._primed:
            if len(self._frames) < _PRIME_FRAMES:
                return b""
            self._primed = True
        try:
            return self._frames.popleft()
        except IndexError:
            self._primed = False
            return b""

    async def _speak(self) -> None:
        started = time.monotonic()
        self._polled_at = None
        try:
            _LOGGER.info("camera %s: talk from the card started", self._name)
            ok = await self._dc.async_speak(
                self._next_frame,
                max_seconds=MAX_SECONDS,
                open_timeout=_OPEN_TIMEOUT_S,
                retries=1,
            )
            if ok:
                self._said_refused = False
                _LOGGER.info(
                    "camera %s: talk from the card ended after %.1f s",
                    self._name,
                    time.monotonic() - started,
                )
                return
            self._not_before = time.monotonic() + _RETRY_S
            log = _LOGGER.debug if self._said_refused else _LOGGER.warning
            self._said_refused = True
            log(
                "camera %s: talk from the card could not be played: the camera"
                " has no session that can carry it, or would not open its"
                " speaker",
                self._name,
            )
        except Exception:
            self._not_before = time.monotonic() + _RETRY_S
            _LOGGER.warning(
                "camera %s: talk from the card failed", self._name, exc_info=True
            )
        finally:
            self._task = None
            self._frames.clear()
            self._primed = False
