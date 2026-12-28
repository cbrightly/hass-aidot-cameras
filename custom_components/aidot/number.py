"""Number entities for Aidot cameras (e.g. motion detection sensitivity)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from aidot_cameras.camera.controls import (
    CLIP_LENGTH_MAX,
    CLIP_LENGTH_MIN,
    CLIP_PAUSE_MAX,
)
from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import library_settings
from .coordinator import AidotCameraUpdateCoordinator, AidotConfigEntry
from .entity import (
    AidotCameraEntity,
    AidotEntityDescription,
    Memo,
    async_add_camera_entities,
    described_entities,
    per_camera_entities,
    reports_setting,
)

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class AidotNumberDescription(NumberEntityDescription, AidotEntityDescription):
    """Describes an Aidot camera number entity."""

    get_value: Any = None  # callable(DeviceStatusData) -> float | None
    async_set_fn: Any = None  # async callable(DeviceClient, float) -> bool
    #: callable(DeviceStatusData, DeviceClient) -> bool. None means every
    #: camera gets it. A camera that does not report the setting gets no entity
    #: rather than one stuck at unknown.
    is_supported: Any = None


CAMERA_NUMBERS: tuple[AidotNumberDescription, ...] = (
    AidotNumberDescription(
        key="light_brightness",
        translation_key="light_brightness",
        icon="mdi:brightness-6",
        entity_category=EntityCategory.CONFIG,
        # The camera's own range (Dimming: min 10, max 100). The floor is 10,
        # not 0 -- 0 is out of range rather than "off", and off is the light
        # entity itself.
        native_min_value=10,
        native_max_value=100,
        native_step=1,
        mode=NumberMode.SLIDER,
        get_value=lambda s: getattr(s, "light_brightness", None),
        async_set_fn=lambda c, v: c.async_set_light_brightness(int(v)),
        # Deliberately NOT profile-gated, unlike the duration select. The
        # A000088's profile omits Dimming too, but the camera really has it: a
        # LAN write on 2026-09-08 was applied by the camera and echoed back by
        # the cloud. Gating this on the profile would remove a control that
        # demonstrably works.
        is_supported=lambda s, c: getattr(s, "light_brightness", None) is not None,
    ),
    AidotNumberDescription(
        key="motion_sensitivity",
        translation_key="motion_sensitivity",
        icon="mdi:motion-sensor",
        entity_category=EntityCategory.CONFIG,
        native_min_value=1,
        native_max_value=5,
        native_step=1,
        mode=NumberMode.SLIDER,
        get_value=lambda s: s.motion_sensitivity,
        async_set_fn=lambda c, v: c.async_set_motion_sensitivity(int(v)),
    ),
    AidotNumberDescription(
        key="speaker_volume",
        translation_key="speaker_volume",
        icon="mdi:volume-high",
        entity_category=EntityCategory.CONFIG,
        native_min_value=0,
        native_max_value=100,
        native_step=25,  # the cameras have five steps
        mode=NumberMode.SLIDER,
        get_value=lambda s: s.speaker_volume,
        async_set_fn=lambda c, v: c.async_set_speaker_volume(int(v)),
    ),
    # A battery camera's own clips. It checks no limits, so these are the
    # library's; the battery modes other than "custom" set both back.
    AidotNumberDescription(
        key="clip_length",
        translation_key="clip_length",
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        device_class=NumberDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        native_min_value=CLIP_LENGTH_MIN,
        native_max_value=CLIP_LENGTH_MAX,
        native_step=5,
        mode=NumberMode.SLIDER,
        get_value=lambda s: s.clip_length,
        async_set_fn=lambda c, v: c.async_set_clip_length(int(v)),
        is_supported=lambda s, c: (
            c.is_battery_camera and getattr(s, "clip_length", None) is not None
        ),
    ),
    AidotNumberDescription(
        key="clip_pause",
        translation_key="clip_pause",
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        device_class=NumberDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        native_min_value=0,
        native_max_value=CLIP_PAUSE_MAX,
        native_step=1,
        mode=NumberMode.BOX,
        get_value=lambda s: s.clip_pause,
        async_set_fn=lambda c, v: c.async_set_clip_pause(int(v)),
        is_supported=lambda s, c: (
            c.is_battery_camera and getattr(s, "clip_pause", None) is not None
        ),
    ),
)


#: A mains camera's own warm-hold window: how long it stays streaming after
#: its last viewer leaves (0 = never released). Stored in the entry's options
#: (CONF_MAINS_IDLE_S_BY_CAMERA), not on the camera.
WARM_HOLD_NUMBER = NumberEntityDescription(
    key="warm_hold",
    translation_key="warm_hold",
    entity_category=EntityCategory.CONFIG,
    device_class=NumberDeviceClass.DURATION,
    native_unit_of_measurement=UnitOfTime.SECONDS,
    # The options form's range for the integration-wide window.
    native_min_value=0,
    native_max_value=3600,
    native_step=1,
    mode=NumberMode.BOX,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AidotConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Aidot camera number entities."""

    def _collect(
        cameras: Mapping[str, AidotCameraUpdateCoordinator], registered: Memo
    ) -> list[Entity]:
        new: list[Entity] = described_entities(
            cameras,
            registered,
            CAMERA_NUMBERS,
            lambda c, desc: AidotCameraNumber(c, description=desc),
            reports_setting,
            hass=hass,
            platform="number",
        )
        # Battery cameras are never held warm, so they get no window.
        new += per_camera_entities(
            cameras,
            registered,
            lambda c: [AidotWarmHoldNumber(c, description=WARM_HOLD_NUMBER)],
            marker="warm_hold",
            supported=lambda c: not c.device_client.is_battery_camera,
        )
        return new

    # A gated entity's data arrives on the PER-CAMERA coordinator, so each
    # camera is hooked too.
    async_add_camera_entities(entry, async_add_entities, _collect, hook_cameras=True)


class AidotCameraNumber(AidotCameraEntity, NumberEntity):
    """A number entity for an Aidot camera setting."""

    entity_description: AidotNumberDescription

    @property
    def native_value(self) -> float | None:
        if self.coordinator.data is None:
            return None
        return self.entity_description.get_value(self.coordinator.data)

    async def async_set_native_value(self, value: float) -> None:
        await self.async_run_command(
            self.entity_description.async_set_fn(self.device_client, value),
            f"set {self.name}",
        )


class AidotWarmHoldNumber(AidotCameraEntity, NumberEntity):
    """How long this mains camera stays streaming after its last viewer leaves.

    Shows the window the camera opens its sessions with: its own value once
    set, else the integration-wide "Mains camera warm-hold" option. Setting it
    to that option's value makes the camera follow the option again. Read when
    the camera opens a session, so a change applies from its next session and
    needs no reload. A Home Assistant setting, not the camera's, so it stays
    available while the camera is offline.
    """

    @property
    def _options(self) -> Any:
        entry = self.coordinator.config_entry
        return entry.options if entry is not None else {}

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> float:
        return library_settings.camera_warm_hold_s(
            self._options, self.device_client.info.dev_id
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        override = library_settings.camera_warm_hold_override(
            self._options, self.device_client.info.dev_id
        )
        return {"follows_integration_option": override is None}

    async def async_set_native_value(self, value: float) -> None:
        entry = self.coordinator.config_entry
        self.hass.config_entries.async_update_entry(
            entry,
            options=library_settings.with_camera_warm_hold(
                entry.options, self.device_client.info.dev_id, value
            ),
        )
        self.async_write_ha_state()
