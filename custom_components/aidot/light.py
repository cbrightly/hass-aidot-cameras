"""Support for Aidot lights."""

from dataclasses import dataclass
from typing import Any

from aidot_cameras.camera.models import CameraStatusData
from aidot_cameras.device_client import DeviceStatusData

# The ATTR_* names are public here on every supported Home Assistant; newer
# ones define them in light.const, where the oldest supported one does not.
from homeassistant.components.light import (
    ATTR_BRIGHTNESS,  # pyright: ignore[reportPrivateImportUsage]
    ATTR_COLOR_TEMP_KELVIN,  # pyright: ignore[reportPrivateImportUsage]
    ATTR_RGBW_COLOR,  # pyright: ignore[reportPrivateImportUsage]
    LightEntity,
    LightEntityDescription,
)
from homeassistant.components.light.const import (
    DEFAULT_MAX_KELVIN,
    DEFAULT_MIN_KELVIN,
    ColorMode,
)
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import (
    AidotCameraUpdateCoordinator,
    AidotConfigEntry,
    AidotDeviceUpdateCoordinator,
)
from .entity import (
    AidotCameraEntity,
    AidotEntity,
    AidotEntityDescription,
    async_add_camera_entities,
    async_add_when_discovered,
    described_entities,
    pending_coordinators,
)

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class AidotLightDescription(LightEntityDescription, AidotEntityDescription):
    """Describes an Aidot camera light."""


#: Only on a model whose profile declares the light (the app's
#: LightOnOffConfig); a camera with no floodlight gets no light entity.
FLOODLIGHT = AidotLightDescription(key="floodlight", profile_property="LightOnOff")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AidotConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Aidot bulbs (device coordinators) and camera floodlights (camera coordinators)."""
    coordinator = entry.runtime_data
    registered: set[str] = set()

    def _add_new_lights() -> None:
        new_devs = pending_coordinators(coordinator.device_coordinators, registered)
        if new_devs:
            registered.update(new_devs)
            async_add_entities([AidotLight(c) for c in new_devs.values()])

    async_add_when_discovered(entry, _add_new_lights)
    # Camera floodlight/spotlight as a light entity, so it's out of the switch
    # domain (not hit by blanket switch.turn_on automations).
    async_add_camera_entities(
        entry,
        async_add_entities,
        lambda cameras, memo: described_entities(
            cameras,
            memo,
            (FLOODLIGHT,),
            lambda c, _desc: AidotCameraFloodlight(c),
            hass=hass,
            platform="light",
        ),
    )


class AidotCameraFloodlight(AidotCameraEntity, LightEntity):
    """The camera's floodlight/spotlight, as an on/off light.

    A ``light`` (not a ``switch``) so it's separate from the switch domain, and in
    the device's *config* section - both reduce accidental activation of a bright
    outdoor light by stray switch automations or mis-taps.
    """

    _attr_translation_key = "floodlight"
    _attr_icon = "mdi:light-flood-down"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_color_mode = ColorMode.ONOFF

    def __init__(self, coordinator: AidotCameraUpdateCoordinator) -> None:
        super().__init__(coordinator, key="floodlight")
        self._attr_supported_color_modes = {ColorMode.ONOFF}

    @property
    def is_on(self) -> bool | None:
        data = self.coordinator.data
        if not isinstance(data, CameraStatusData):
            return None
        return data.floodlight

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.async_run_command(
            self.device_client.async_set_floodlight(True), f"turn on {self.name}"
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.async_run_command(
            self.device_client.async_set_floodlight(False), f"turn off {self.name}"
        )


class AidotLight(AidotEntity[AidotDeviceUpdateCoordinator], LightEntity):
    """Representation of an Aidot Wi-Fi Light."""

    _attr_name = None

    def __init__(self, coordinator: AidotDeviceUpdateCoordinator) -> None:
        super().__init__(coordinator)
        # The bulb is the device: its id alone, where every other entity
        # carries a key suffix.
        self._attr_unique_id = coordinator.device_client.info.dev_id
        # Always set kelvin bounds (with HA defaults) so color-temp lights never
        # fall back to the deprecated mireds properties - RGBW lights enable
        # COLOR_TEMP without a CCT service that provides cct_min/cct_max.
        self._attr_max_color_temp_kelvin = (
            getattr(coordinator.device_client.info, "cct_max", None)
            or DEFAULT_MAX_KELVIN
        )
        self._attr_min_color_temp_kelvin = (
            getattr(coordinator.device_client.info, "cct_min", None)
            or DEFAULT_MIN_KELVIN
        )

        if coordinator.device_client.info.enable_rgbw:
            # Dual-mode (RGBW + color temp) bulbs return both registers in the
            # ambiguous login-sync, so the active mode is unknown at startup.
            # Default to COLOR_TEMP - the common resting state - rather than
            # surfacing a stale RGB color; _update_status flips to RGBW as soon
            # as the device sends an unambiguous color delta.
            self._attr_color_mode = ColorMode.COLOR_TEMP
            self._attr_supported_color_modes = {ColorMode.RGBW, ColorMode.COLOR_TEMP}
        elif coordinator.device_client.info.enable_cct:
            self._attr_color_mode = ColorMode.COLOR_TEMP
            self._attr_supported_color_modes = {ColorMode.COLOR_TEMP}
        else:
            self._attr_color_mode = ColorMode.BRIGHTNESS
            self._attr_supported_color_modes = {ColorMode.BRIGHTNESS}
        self._update_status()

    def _update_status(self) -> None:
        if self.coordinator.data is None:
            return
        # Without a LAN session the library's status holds only defaults
        # (on=False and no colour), which are not the device's real state.  A
        # bulb that is powered on but off-LAN must read as unknown rather than
        # be reported "off" - control is LAN-only, so a fabricated state would
        # also invite a command that cannot be delivered.
        if not getattr(self.coordinator, "has_lan_state", True):
            self._attr_is_on = None
            self._attr_brightness = None
            self._attr_color_temp_kelvin = None
            self._attr_rgbw_color = None
            return
        self._attr_is_on = self.coordinator.data.on
        self._attr_brightness = self.coordinator.data.dimming
        self._attr_color_temp_kelvin = self.coordinator.data.cct
        self._attr_rgbw_color = self.coordinator.data.rgbw
        # Follow the device's active color mode when it is known. Dual-mode bulbs
        # send deltas carrying only the active register (CCT-only or RGBW-only),
        # which the library records as active_color_mode; the ambiguous login-sync
        # (both registers) leaves it None, so we keep the current mode rather than
        # surfacing the stale RGBW color.
        if ColorMode.RGBW in (self._attr_supported_color_modes or ()):
            active = getattr(self.coordinator.data, "active_color_mode", None)
            if active == "cct":
                self._attr_color_mode = ColorMode.COLOR_TEMP
            elif active == "rgbw":
                self._attr_color_mode = ColorMode.RGBW

    def _note_active_mode(self, mode: str) -> None:
        """Record the colour mode a command set, where the status tracks one.

        Only an RGBW+CCT bulb's status (the library's DeviceStatusData) has
        ``active_color_mode``, and only such a bulb's mode is read back
        (_update_status); a plain status has nowhere to put it.
        """
        status = self.coordinator.data
        if isinstance(status, DeviceStatusData):
            status.active_color_mode = mode

    @callback
    def _handle_coordinator_update(self) -> None:
        self._update_status()
        super()._handle_coordinator_update()

    def _lan_required(self, exc: Exception) -> HomeAssistantError:
        """Translate the library's LAN-offline refusal into a clear HA error.

        Control of these devices is LAN-only: upstream raises a bare
        ``ConnectionError("Device offline")`` when there is no authenticated
        session, which would otherwise surface to the user as HTTP 500.
        """
        return HomeAssistantError(
            f"{self.name} cannot be controlled right now: it is not reachable "
            "over the local network. These devices are controlled on the LAN, "
            "so Home Assistant must be able to reach the device directly "
            f"(original error: {exc})"
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        try:
            await self._async_turn_on(**kwargs)
        except ConnectionError as exc:
            raise self._lan_required(exc) from exc

    async def _async_turn_on(self, **kwargs: Any) -> None:
        # A call can carry several attributes at once (a scene, or brightness
        # with a colour): apply every one given. Each is its own write to the
        # device; the colour goes first and the brightness last, so the
        # brightness asked for is the one the bulb ends on.
        sent = False
        if ATTR_COLOR_TEMP_KELVIN in kwargs:
            color_temp_kelvin = kwargs[ATTR_COLOR_TEMP_KELVIN]
            await self.coordinator.device_client.async_set_cct(color_temp_kelvin)
            self.coordinator.data.cct = color_temp_kelvin
            # Optimistically record the active mode too, so a subsequent ambiguous
            # sync (e.g. the polled getDevAttr keepalive) does not revert this
            # command before the device echoes an unambiguous delta.
            self._note_active_mode("cct")
            self._attr_color_temp_kelvin = color_temp_kelvin
            self._attr_color_mode = ColorMode.COLOR_TEMP
            sent = True
        elif ATTR_RGBW_COLOR in kwargs:
            rgbw_color = kwargs[ATTR_RGBW_COLOR]
            await self.coordinator.device_client.async_set_rgbw(rgbw_color)
            self.coordinator.data.rgbw = rgbw_color
            self._note_active_mode("rgbw")
            self._attr_rgbw_color = rgbw_color
            self._attr_color_mode = ColorMode.RGBW
            sent = True
        if ATTR_BRIGHTNESS in kwargs:
            brightness = kwargs[ATTR_BRIGHTNESS]
            await self.coordinator.device_client.async_set_brightness(brightness)
            self.coordinator.data.dimming = brightness
            self._attr_brightness = brightness
            sent = True
        if not sent:
            await self.coordinator.device_client.async_turn_on()

        self.coordinator.data.on = True
        self._attr_is_on = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        try:
            await self.coordinator.device_client.async_turn_off()
        except ConnectionError as exc:
            raise self._lan_required(exc) from exc
        self.coordinator.data.on = False
        self._attr_is_on = False
        self.async_write_ha_state()
