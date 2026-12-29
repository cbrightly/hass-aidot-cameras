"""Aidot camera siren.

Exposed as a dedicated ``siren`` entity (not a generic ``switch``) so it is
separate from the switch domain - blanket ``switch.turn_on`` automations and the
generic Switches card can't fire it - and it sits in the device's *config*
section (``EntityCategory.CONFIG``). Both reduce accidental/easy activation of a
loud, neighbour-disturbing actuator.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from aidot_cameras.camera.controls import (
    SIREN_DURATION_S,
    SIREN_LONGEST_S,
    siren_seconds,
)
from aidot_cameras.camera.models import CameraStatusData
from homeassistant.components.siren import SirenEntity
from homeassistant.components.siren.const import ATTR_DURATION, SirenEntityFeature
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_call_later

from .coordinator import AidotCameraUpdateCoordinator, AidotConfigEntry
from .entity import AidotCameraEntity, async_add_per_camera

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AidotConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Aidot camera siren entities."""
    # Not gated on the model profile, unlike the switches in switch.py: no
    # model declares sirenRing (see the note beside CAMERA_SWITCHES), and the
    # app has no settings gate for the siren either.
    async_add_per_camera(entry, async_add_entities, lambda c: [AidotCameraSiren(c)])


class AidotCameraSiren(AidotCameraEntity, SirenEntity):
    """The camera's built-in siren/alarm.

    It sounds for SIREN_DURATION_S, or a ``duration`` rounded up to the next
    30 s, and stops by itself. The camera reports that
    (the coordinator's attribute watch), but the report can be lost and one
    model's is not confirmed, so an "on" also lapses here.
    """

    _lapse_unsub: Callable[[], None] | None = None

    _attr_translation_key = "siren"
    _attr_icon = "mdi:alarm-light"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_supported_features = (
        SirenEntityFeature.TURN_ON
        | SirenEntityFeature.TURN_OFF
        | SirenEntityFeature.DURATION
    )

    def __init__(self, coordinator: AidotCameraUpdateCoordinator) -> None:
        super().__init__(coordinator, key="siren")

    @property
    def is_on(self) -> bool | None:
        data = self.coordinator.data
        if not isinstance(data, CameraStatusData):
            return None
        return data.siren

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._cancel_lapse)

    @callback
    def _handle_coordinator_update(self) -> None:
        if not self.is_on:
            self._cancel_lapse()
        elif self._lapse_unsub is None:
            # Not switched on here, so for how long is not known; the camera's
            # own report of the end is what is waited for.
            self._start_lapse(SIREN_LONGEST_S)
        super()._handle_coordinator_update()

    @callback
    def _cancel_lapse(self) -> None:
        if self._lapse_unsub is not None:
            self._lapse_unsub()
            self._lapse_unsub = None

    @callback
    def _start_lapse(self, seconds: int = SIREN_DURATION_S) -> None:
        self._cancel_lapse()
        self._lapse_unsub = async_call_later(
            self.hass, siren_seconds(seconds) + 2, self._lapsed
        )

    @callback
    def _lapsed(self, _now: datetime) -> None:
        self._lapse_unsub = None
        data = self.coordinator.data
        if isinstance(data, CameraStatusData) and data.siren:
            data.siren = False
            self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        seconds = int(kwargs.get(ATTR_DURATION) or SIREN_DURATION_S)
        await self.async_run_command(
            self.device_client.async_set_siren(True, seconds), f"turn on {self.name}"
        )
        self._start_lapse(seconds)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.async_run_command(
            self.device_client.async_set_siren(False), f"turn off {self.name}"
        )
        self._cancel_lapse()
