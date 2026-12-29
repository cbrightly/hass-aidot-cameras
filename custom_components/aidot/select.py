"""Support for Aidot camera select entities."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from aidot_cameras.camera.models import (
    AUTO_LIGHT_DURATIONS,
    BATTERY_MODES,
    CARD_RECORDING,
)
from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import AidotCameraUpdateCoordinator, AidotConfigEntry
from .entity import (
    AidotCameraEntity,
    AidotEntityDescription,
    async_add_camera_entities,
    described_entities,
    reports_setting,
)

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class AidotSelectDescription(SelectEntityDescription, AidotEntityDescription):
    """Describes an Aidot camera select entity."""

    get_current_option: Any = None  # callable(DeviceStatusData) -> str | None
    async_select_option_fn: Any = None  # async callable(DeviceClient, str) -> None
    #: callable(DeviceStatusData, DeviceClient) -> bool. None means every
    #: camera gets it. A camera that cannot work the setting must get no entity
    #: at all rather than one stuck at unknown or, worse, one that accepts a
    #: value the camera ignores.
    is_supported: Any = None


#: ``LingerDuration``, in seconds (default 30); a value outside the set is
#: accepted on the wire and ignored. Earlier releases named it for the floodlight,
#: but the app files it under "Person detection settings" as "Linger Duration":
#: how long a person must stay before the camera triggers, to cut false
#: triggers. It is greyed out there unless person detection is on.
LIGHT_LINGER_OPTIONS = ("20", "30", "40", "50")


#: How long the automatic light stays on, in seconds.
AUTO_LIGHT_OPTIONS = tuple(str(s) for s in AUTO_LIGHT_DURATIONS.values())

#: How the floodlight behaves when it triggers, by the names the library uses.
#: The model profile declares exactly two: Constant=0 and Flash=1.
LIGHT_BEHAVIOR_OPTIONS = ("constant", "flash")


def _behavior_option(status: object) -> str | None:
    """The camera's behaviour as one of our options, or None.

    The library carries a value it does not model through as itself, so a
    firmware that grows a third mode arrives here as a bare number. Showing it
    would be an option this select cannot round-trip.
    """
    v = getattr(status, "light_behavior", None)
    return v if v in LIGHT_BEHAVIOR_OPTIONS else None


def _linger_option(status: object) -> str | None:
    """The camera's duration as one of our options, or None.

    A value the camera reports but we do not offer reads as unknown rather than
    being shown: Home Assistant drops an out-of-list option with a log line, and
    a select showing a value it cannot round-trip is worse than showing none.
    """
    v = getattr(status, "light_linger_duration", None)
    return str(v) if str(v) in LIGHT_LINGER_OPTIONS else None


CAMERA_SELECTS: tuple[AidotSelectDescription, ...] = (
    AidotSelectDescription(
        key="light_linger_duration",
        translation_key="light_linger_duration",
        icon="mdi:timer-outline",
        entity_category=EntityCategory.CONFIG,
        options=list(LIGHT_LINGER_OPTIONS),
        get_current_option=_linger_option,
        async_select_option_fn=lambda c, v: c.async_set_light_linger_duration(int(v)),
        # Gated on the MODEL DECLARING it, not only on the cloud reporting a value.
        # 2.23.0 gated on the reported value and offered this on the A000088,
        # whose cloud properties carry LingerDuration = "30" while the camera,
        # asked directly over LAN, has no such attribute and ignores writes to
        # it. The vendor app gates on the profile for exactly this reason.
        profile_property="LingerDuration",
        is_supported=lambda s, c: getattr(s, "light_linger_duration", None) is not None,
    ),
    # How the light behaves when it triggers. Held back until 2026-09-08:
    # the write acked and the value never moved, which read as a problem with
    # the attribute. It was a battery camera never getting time to wake before
    # the command arrived behind its own wake (fixed in library 1.0.0rc18), and
    # it now lands on a sleeping camera - verified by read-back, which is what
    # the resolution-select rule asks for.
    AidotSelectDescription(
        key="light_behavior",
        translation_key="light_behavior",
        icon="mdi:flash",
        entity_category=EntityCategory.CONFIG,
        options=list(LIGHT_BEHAVIOR_OPTIONS),
        get_current_option=_behavior_option,
        async_select_option_fn=lambda c, v: c.async_set_light_behavior(v),
        profile_property="lightBehavior",
        is_supported=lambda s, c: getattr(s, "light_behavior", None) is not None,
    ),
    AidotSelectDescription(
        key="auto_light_duration",
        translation_key="auto_light_duration",
        icon="mdi:timer-outline",
        entity_category=EntityCategory.CONFIG,
        options=list(AUTO_LIGHT_OPTIONS),
        get_current_option=lambda s: (
            None if s.auto_light_duration is None else str(s.auto_light_duration)
        ),
        async_select_option_fn=lambda c, v: c.async_set_auto_light_duration(int(v)),
        profile_property="autoLightTimer",
        is_supported=lambda s, c: getattr(s, "auto_light_duration", None) is not None,
    ),
    # What each mode does was read in the A001513's firmware (library
    # docs/CAMERAS.md). An A000088 reports a mode as well, and has no battery.
    AidotSelectDescription(
        key="battery_mode",
        translation_key="battery_mode",
        entity_category=EntityCategory.CONFIG,
        options=list(BATTERY_MODES.values()),
        get_current_option=lambda s: (
            s.battery_mode if s.battery_mode in BATTERY_MODES.values() else None
        ),
        async_select_option_fn=lambda c, v: c.async_set_battery_mode(v),
        is_supported=lambda s, c: (
            c.is_battery_camera and getattr(s, "battery_mode", None) is not None
        ),
    ),
    # Off until enabled: "continuous" wears the card out and ends the recordings
    # of events. Not on a battery camera, which is hardly ever awake to record.
    AidotSelectDescription(
        key="card_recording",
        translation_key="card_recording",
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        options=list(CARD_RECORDING.values()),
        get_current_option=lambda s: s.card_recording,
        async_select_option_fn=lambda c, v: c.async_set_card_recording(v),
        is_supported=lambda s, c: (
            not c.is_battery_camera and getattr(s, "card_recording", None) is not None
        ),
    ),
    AidotSelectDescription(
        key="night_vision",
        translation_key="night_vision",
        icon="mdi:weather-night",
        entity_category=EntityCategory.CONFIG,
        options=["auto", "on", "off"],
        get_current_option=lambda s: s.night_vision_mode,
        async_select_option_fn=lambda c, v: c.async_set_night_vision(v),
    ),
    # NO resolution select. It was removed in 2.11.9 because the cameras ignore
    # the command it sends. SETSTREAMCTRL (cmd 800) is delivered - the library
    # sends it over the live session and re-sends it at session start - and the
    # encode never changes. Measured 2026-08-07 by reading videoWidth off live
    # WebRTC tracks, which is the encode itself rather than a scaled snapshot:
    #
    #   A001064 PTZ  (SDES)  1280x720 under sd, mid-session AND at session start
    #   A000088 M3 Pro (DTLS) 1280x720 before sd, 1280x720 30s after
    #
    # Two models across both transports, so this is not one camera's firmware.
    #
    # Confirmed again 2026-08-23 on a different observable, which closes the
    # obvious objection that dimensions alone might hide a quality change: the
    # BITRATE does not move either. Measured in-session on the A001064 with a
    # control arm that waits the same gap and sends nothing, sd scored 0.885
    # against control 0.863 (window B over window A of the same session), where
    # a working SD is about 2:1. That run also had the AVIO framing gap closed,
    # so the header is byte-identical to the vendor app's, dSeq included.
    # The entity accepted a value, restored it across restarts and reported a
    # setting the camera had never applied - a control that lies is worse than
    # no control. `async_set_resolution` stays in the library: the command is
    # correct, and a future firmware may honour it.
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AidotConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Aidot camera select entities."""
    # A gated select waits for the camera to report the setting, which lands
    # on the PER-CAMERA coordinator, so each camera is hooked too.
    async_add_camera_entities(
        entry,
        async_add_entities,
        lambda cameras, registered: described_entities(
            cameras,
            registered,
            CAMERA_SELECTS,
            AidotCameraSelect,
            reports_setting,
            hass=hass,
            platform="select",
        ),
        hook_cameras=True,
    )


class AidotCameraSelect(AidotCameraEntity, SelectEntity):
    """A select backed by a cloud-polled device attribute."""

    entity_description: AidotSelectDescription

    def __init__(
        self,
        coordinator: AidotCameraUpdateCoordinator,
        description: AidotSelectDescription,
    ) -> None:
        super().__init__(coordinator, description=description)
        self._attr_options = list(description.options or [])
        if description.key == "night_vision" and (
            getattr(coordinator.device_client, "has_color_night_vision", False) is True
        ):
            self._attr_options.append("color")

    @property
    def current_option(self) -> str | None:
        if self.coordinator.data is None:
            return None
        return self.entity_description.get_current_option(self.coordinator.data)

    async def async_select_option(self, option: str) -> None:
        await self.async_run_command(
            self.entity_description.async_select_option_fn(self.device_client, option),
            f"set {self.name} to {option}",
        )
