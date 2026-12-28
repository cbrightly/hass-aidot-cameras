"""Repair issues for a battery camera that has stopped watching.

Two things a battery camera does by itself look like a fault from here, and
neither changes a setting anybody can see. Both were read in the firmware of
the A001513 (V3.01.03):

- **It pauses motion detection.** In its battery saving mode (the library's
  ``saver``) it switches its own detection off below 20 % and on again from 51 %. The
  motion detection setting goes on reading "on".
- **Its battery is flat.** At 0 % it goes to sleep and only charging wakes it,
  so a live view cannot start (``lowPowerStatus`` 1).

The notices follow what the camera last reported, on every poll. A flat
battery stands above a paused detection: a camera has one of the two.

The pause is remembered between 20 % and 51 %, in memory only. After a restart
in between, nothing here can know whether the camera has paused, so nothing is
said until the charge is below 20 % again.
"""

from __future__ import annotations

from collections.abc import Iterable
import logging
from typing import Any

from homeassistant.core import HomeAssistant

from . import repair_issue

_LOGGER = logging.getLogger(__name__)

FLAT_KEY = "battery_flat"
PAUSED_KEY = "battery_motion_paused"

#: The ``battery_mode`` in which the camera pauses its detection.
SAVING_MODE = "saver"
#: It pauses below this charge, in per cent ...
PAUSED_BELOW = 20
#: ... and goes on from this one.
RESUMES_AT = 51


def is_flat(status: Any) -> bool:
    """Whether only charging wakes this camera, and it is not charging."""
    return (
        getattr(status, "battery_flat", None) is True
        and getattr(status, "charging", None) is not True
    )


def detection_is_paused(status: Any, was_paused: bool) -> bool:
    """Whether the camera has motion detection off although it is set to on."""
    if (
        getattr(status, "battery_mode", None) != SAVING_MODE
        or getattr(status, "motion_detection", None) is not True
    ):
        return False
    charge = getattr(status, "battery_remaining", None)
    if not isinstance(charge, int):
        return was_paused
    return charge < PAUSED_BELOW or (was_paused and charge < RESUMES_AT)


class BatteryIssueWatch:
    """Keeps one camera's two battery notices in step with its status."""

    def __init__(self, hass: HomeAssistant, dev_id: str, name: str) -> None:
        self._hass = hass
        self._dev_id = dev_id
        self._name = name
        self._paused = False
        # What is shown, so that a poll that changes nothing does nothing.
        self._shown: tuple[bool, int | None] | None = None

    def note(self, status: Any) -> None:
        """One poll's status."""
        flat = is_flat(status)
        self._paused = detection_is_paused(status, self._paused)
        charge = getattr(status, "battery_remaining", None)
        paused = self._paused and not flat
        shown = (flat, charge if paused else None)
        if shown == self._shown:
            return
        self._shown = shown
        for key, wanted in ((FLAT_KEY, flat), (PAUSED_KEY, paused)):
            repair_issue.update_issue(
                self._hass,
                key,
                self._dev_id,
                raise_it=wanted,
                placeholders=lambda: {
                    "name": self._name,
                    "charge": str(charge),
                    "below": str(PAUSED_BELOW),
                    "resumes": str(RESUMES_AT),
                },
                logger=_LOGGER,
                what="battery",
            )


def clear_for(hass: HomeAssistant, dev_ids: Iterable[str]) -> None:
    """Delete the battery notices of these cameras. Never raises."""
    ids = list(dev_ids)
    for key in (FLAT_KEY, PAUSED_KEY):
        repair_issue.clear_issues(hass, key, ids, logger=_LOGGER, what="battery")
