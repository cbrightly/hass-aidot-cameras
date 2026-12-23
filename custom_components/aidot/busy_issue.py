"""A repair issue for a camera that keeps refusing its stream as busy.

A camera serves a limited number of viewers at once. With every one of them
taken by something else (the AiDot app, an Alexa screen, another program
connected to the same camera) it refuses one more, and the library reports
the open as ended for the reason ``busy``. The only sign here was an
attribute of the stream status sensor, so a camera that stayed busy looked
broken. This module says so in Settings, per camera, with what to do.

The signal is the library's own: the camera's stream health. One refusal is
normal and resolves by itself, so the issue is raised only when BOTH hold:

- at least BUSY_ISSUE_MIN_REFUSALS opens in a row ended as busy, with no
  other kind of end and no streaming in between, and
- the first of them is at least BUSY_ISSUE_MIN_SPAN_S older than the newest.

const.py says why those figures. What counts as one refusal is one end of an
open the library reports with the reason ``busy``: the state leaves
``connecting`` (``waking`` on a battery camera) for ``retrying``, when the
library will ask again, or for ``idle``, when it lets a busy camera go
because nobody here is watching. A stream the integration stopped itself
(``stopped``) says nothing about the camera and neither counts nor breaks
the run. Any other end does break it: a battery camera that is asleep or
slow to wake fails its opens as ``not_ready``, ``no_media`` or
``open_failed``, never as busy, so it never gets this issue.

A camera that is switched off, or that the cloud reports offline, has no
issue and no run: it is not being refused, it is not there.

The issue is cleared when the camera streams again, and when it is switched
off or reported offline. It is not cleared by time: after the library has
let a busy camera go nothing asks the camera until the next view, so nothing
here can know that it is free again before then.

The state lives in memory, so a restart starts the count again.
"""

from __future__ import annotations

from collections.abc import Iterable
import logging
import time
from typing import Any

from homeassistant.core import HomeAssistant, callback

from . import repair_issue
from .const import (
    BUSY_ISSUE_MIN_REFUSALS,
    BUSY_ISSUE_MIN_SPAN_S,
    BUSY_ISSUE_SLOT_HOLD_S,
)

_LOGGER = logging.getLogger(__name__)

ISSUE_KEY = "camera_busy"
#: The stream-health end reason the library reports for a refused stream.
END_REASON = "busy"
_STREAMING = "streaming"
_OFF = "off"
#: The states an open attempt is in flight in (the second on a battery camera).
_OPENING_STATES = ("connecting", "waking")
#: The states a refused open leaves behind: waiting to ask again, or let go.
#: ``dormant`` is listed for a library that reports letting go that way.
_REFUSED_STATES = ("retrying", "idle", "dormant")
#: End reasons that say nothing about the camera: nothing has ended yet, the
#: integration stopped the stream, or it was released with nobody watching.
_NEUTRAL_REASONS = (None, "stopped", "idle_release")


def issue_id(dev_id: str) -> str:
    return repair_issue.issue_id(ISSUE_KEY, dev_id)


def _supported(device_client: Any) -> bool:
    return callable(getattr(device_client, "add_stream_health_listener", None))


def note_busy(hass: HomeAssistant, dev_id: str, *, name: str, raise_it: bool) -> None:
    """Raise or clear one camera's issue. Best-effort: never raises."""
    repair_issue.update_issue(
        hass,
        ISSUE_KEY,
        dev_id,
        raise_it=raise_it,
        placeholders=lambda: {
            "name": name,
            "count": str(BUSY_ISSUE_MIN_REFUSALS),
            "minutes": str(int(BUSY_ISSUE_MIN_SPAN_S // 60)),
            "hold": str(int(BUSY_ISSUE_SLOT_HOLD_S // 60)),
        },
        logger=_LOGGER,
        what="busy camera",
    )


def clear_for(hass: HomeAssistant, dev_ids: Iterable[str]) -> None:
    """Delete the busy issues of these cameras (unload, removal).

    Best-effort: never raises.
    """
    repair_issue.clear_issues(
        hass, ISSUE_KEY, dev_ids, logger=_LOGGER, what="busy camera"
    )


class BusyIssueWatch:
    """Follows one camera's stream health and keeps its issue in step."""

    def __init__(
        self, hass: HomeAssistant, device_client: Any, *, dev_id: str, name: str
    ) -> None:
        self._hass = hass
        self._dc = device_client
        self._dev_id = dev_id
        self._name = name
        #: Whether this watch raised the issue and has not cleared it since.
        self.raised = False
        #: Refusals in the current unbroken run.
        self.refusals = 0
        # When the first refusal of the run was seen (time.monotonic).
        self._first_at: float | None = None
        # The state and failure count read on the previous change, which is
        # what tells a new refusal from the same one read again.
        self._seen: tuple[Any, Any] = (None, None)
        self._remove: Any = None
        try:
            health = device_client.stream_health
            self._seen = (
                getattr(health, "state", None),
                getattr(health, "failures", None),
            )
        except Exception:  # read again on the first change
            _LOGGER.debug("%s: stream health unreadable", dev_id, exc_info=True)

    def start(self) -> bool:
        """Listen for stream health changes; False when the client cannot."""
        try:
            remove = self._dc.add_stream_health_listener(self.changed)
        except Exception:
            _LOGGER.debug(
                "%s: stream health listener unavailable", self._dev_id, exc_info=True
            )
            return False
        if not callable(remove):
            return False
        self._remove = remove
        return True

    def stop(self) -> None:
        """Stop listening. The issue, if raised, is left to ``clear_for``."""
        remove, self._remove = self._remove, None
        if remove is not None:
            remove()

    @callback
    def changed(self) -> None:
        """Stream health changed, or a poll refreshed the camera's status.

        Safe to call when nothing changed: the same snapshot read twice is
        one refusal, not two.
        """
        try:
            health = self._dc.stream_health
            state = getattr(health, "state", None)
            reason = getattr(health, "last_end_reason", None)
            failures = getattr(health, "failures", None)
            offline = bool(getattr(self._dc, "cloud_reports_offline", False))
        except Exception:  # a client mid-teardown; nothing to say
            return
        was_state, was_failures = self._seen
        self._seen = (state, failures)
        if state in (_STREAMING, _OFF) or offline:
            # Streaming again, or not there to be busy: no run and no issue.
            self._forget_run()
            self._clear("streams again" if state == _STREAMING else "is off or offline")
            return
        if reason != END_REASON:
            if reason not in _NEUTRAL_REASONS:
                # It ended some other way, so the refusals are not in a row.
                self._forget_run()
            return
        # A refusal already counted reads the same on a later call: neither
        # an open in flight just before it, nor a failure more than then.
        opened = was_state in _OPENING_STATES or failures != was_failures
        if state in _REFUSED_STATES and opened:
            self._note_refusal()

    def _note_refusal(self) -> None:
        """Count one more refusal in a row; raise the issue once it is due."""
        now = time.monotonic()
        if self._first_at is None:
            self._first_at = now
        self.refusals += 1
        span = now - self._first_at
        if (
            self.raised
            or self.refusals < BUSY_ISSUE_MIN_REFUSALS
            or span < BUSY_ISSUE_MIN_SPAN_S
        ):
            return
        self.raised = True
        _LOGGER.info(
            "%s: busy camera repair issue raised (%d refusals in a row over %d s)",
            self._dev_id,
            self.refusals,
            span,
        )
        note_busy(self._hass, self._dev_id, name=self._name, raise_it=True)

    def _forget_run(self) -> None:
        self.refusals = 0
        self._first_at = None

    def _clear(self, why: str) -> None:
        if not self.raised:
            return
        self.raised = False
        _LOGGER.info(
            "%s: busy camera repair issue cleared (the camera %s)", self._dev_id, why
        )
        note_busy(self._hass, self._dev_id, name=self._name, raise_it=False)


def watch(
    hass: HomeAssistant, device_client: Any, *, dev_id: str, name: str
) -> BusyIssueWatch | None:
    """Start following one camera; returns the watch, which ``stop()`` ends.

    None for a library without stream health, where there is nothing to
    follow. The watch is returned, not just its stop function, because the
    coordinator also calls ``changed()`` after each poll: a power switch or
    an offline report that arrives in a status update is not announced to
    stream health listeners.
    """
    if not _supported(device_client):
        return None
    tracker = BusyIssueWatch(hass, device_client, dev_id=dev_id, name=name)
    return tracker if tracker.start() else None
