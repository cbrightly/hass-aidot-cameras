"""What the camera controls show, and what they send when used.

Each control reads one value the camera (or the cloud, for it) reported and
writes through one library call. The platform tests pin which entities a
camera gets; these pin the entities themselves: unknown before the camera has
answered rather than a guessed value, the library call a change makes, and a
refused or failed write surfacing as an error instead of a silent success.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from pytest_homeassistant_custom_component.common import mock_restore_cache

from aidot_cameras.camera.models import CameraStatusData

from homeassistant.core import State
from homeassistant.exceptions import HomeAssistantError

from custom_components.aidot.const import CONF_CAMERA_AUDIO_DEFAULT
from custom_components.aidot.entity import AidotEntity
from custom_components.aidot.light import AidotCameraFloodlight
from custom_components.aidot.select import CAMERA_SELECTS, AidotCameraSelect
from custom_components.aidot.sensor import (
    CAMERA_EXTRA_SENSORS,
    CAMERA_SENSORS,
    AidotCameraExtraSensor,
    AidotCameraSensor,
)
from custom_components.aidot.switch import (
    CAMERA_SWITCHES,
    AidotCameraAudioSwitch,
    AidotCameraSwitch,
    AidotFullResolutionSwitch,
)


class _Camera:
    """A camera coordinator as an entity reads it: client, data, listeners."""

    def __init__(self, *, data=None, extras=None, options=None) -> None:
        self.device_client = MagicMock()
        self.device_client.info = SimpleNamespace(
            dev_id="cam-1",
            model_id="A000088.x",
            name="cam-1",
            mac="",
            hw_version="",
        )
        self.data = data
        self.camera_extras = extras if extras is not None else {}
        self.last_update_success = True
        self.config_entry = (
            None
            if options is None
            else SimpleNamespace(entry_id="entry-1", options=options)
        )
        self.sdes_audio_override: bool | None = None
        self.listeners: list = []

    def async_add_listener(self, update_callback, context=None):
        self.listeners.append(update_callback)
        return lambda: self.listeners.remove(update_callback)


def _desc(descriptions, key):
    return next(d for d in descriptions if d.key == key)


def _written(entity, name: str = "Control") -> list:
    """Record the entity's state writes instead of making them.

    Outside a platform an entity has no translated name to put in its error
    text, so it is given one here.
    """
    entity._attr_name = name
    writes: list = []
    entity.async_write_ha_state = lambda: writes.append(1)
    return writes


# --------------------------------------------------------------------------- #
# The shared command path
# --------------------------------------------------------------------------- #


async def _ok():
    return True


async def _refused():
    return False


async def _broken():
    raise OSError("socket closed")


async def test_a_command_the_camera_accepts_writes_the_state():
    entity = AidotEntity(_Camera(), "x")
    writes = _written(entity)
    await entity.async_run_command(_ok(), "do it")
    assert writes == [1]


async def test_a_command_the_camera_refuses_is_an_error_not_a_success():
    entity = AidotEntity(_Camera(), "x")
    writes = _written(entity)
    with pytest.raises(HomeAssistantError) as err:
        await entity.async_run_command(_refused(), "do it")
    assert err.value.translation_key == "command_rejected"
    assert err.value.translation_placeholders == {"action": "do it"}
    assert writes == []


async def test_a_command_that_fails_says_why():
    entity = AidotEntity(_Camera(), "x")
    writes = _written(entity)
    with pytest.raises(HomeAssistantError) as err:
        await entity.async_run_command(_broken(), "do it")
    assert err.value.translation_key == "command_failed"
    assert err.value.translation_placeholders == {
        "action": "do it",
        "error": "socket closed",
    }
    assert isinstance(err.value.__cause__, OSError)
    assert writes == []


async def test_a_home_assistant_error_from_a_command_is_passed_through():
    async def _already_explained():
        raise HomeAssistantError("explained already")

    entity = AidotEntity(_Camera(), "x")
    with pytest.raises(HomeAssistantError) as err:
        await entity.async_run_command(_already_explained(), "do it")
    assert str(err.value) == "explained already"
    assert err.value.translation_key is None


def test_an_offline_camera_makes_its_entities_unavailable():
    camera = _Camera(data=SimpleNamespace(online=True))
    entity = AidotEntity(camera, "x")
    assert entity.available is True
    camera.data.online = False
    assert entity.available is False
    camera.data = None
    assert entity.available is False
    camera.data = SimpleNamespace(online=True)
    camera.last_update_success = False
    assert entity.available is False


# --------------------------------------------------------------------------- #
# Switches
# --------------------------------------------------------------------------- #


def test_a_camera_switch_is_unknown_until_the_camera_reports():
    camera = _Camera()
    sw = AidotCameraSwitch(camera, description=_desc(CAMERA_SWITCHES, "hdr"))
    assert sw.unique_id == "cam-1_hdr"
    assert sw.is_on is None
    camera.data = SimpleNamespace(hdr=True)
    assert sw.is_on is True
    camera.data.hdr = False
    assert sw.is_on is False


async def test_a_camera_switch_writes_through_its_library_call():
    camera = _Camera(data=SimpleNamespace(microphone=False))
    camera.device_client.async_set_microphone = AsyncMock(return_value=True)
    sw = AidotCameraSwitch(camera, description=_desc(CAMERA_SWITCHES, "microphone"))
    writes = _written(sw)

    await sw.async_turn_on()
    await sw.async_turn_off()

    assert camera.device_client.async_set_microphone.await_args_list == [
        ((True,),),
        ((False,),),
    ]
    assert writes == [1, 1]


async def test_a_camera_switch_write_the_camera_refuses_is_an_error():
    camera = _Camera(data=SimpleNamespace(status_led=True))
    camera.device_client.async_set_status_led = AsyncMock(return_value=False)
    sw = AidotCameraSwitch(camera, description=_desc(CAMERA_SWITCHES, "status_led"))
    writes = _written(sw, "Status LED")
    with pytest.raises(HomeAssistantError) as err:
        await sw.async_turn_off()
    assert err.value.translation_key == "command_rejected"
    assert err.value.translation_placeholders == {"action": "turn off Status LED"}
    assert writes == []


@pytest.mark.parametrize(("restored", "expected"), [("on", True), ("off", False)])
async def test_the_camera_audio_switch_restores_what_it_was(hass, restored, expected):
    # The restored state wins over the entry's seed, whichever way round.
    camera = _Camera(options={CONF_CAMERA_AUDIO_DEFAULT: not expected})
    sw = AidotCameraAudioSwitch(camera)
    sw.hass = hass
    sw.entity_id = "switch.cam_1_camera_audio"
    mock_restore_cache(hass, [State(sw.entity_id, restored)])

    await sw.async_added_to_hass()

    assert sw.is_on is expected
    # The camera's next stream open reads the override.
    assert camera.sdes_audio_override is expected


@pytest.mark.parametrize(
    ("options", "expected"),
    [({}, True), ({CONF_CAMERA_AUDIO_DEFAULT: False}, False)],
)
async def test_a_new_camera_audio_switch_starts_from_the_entry_seed(
    hass, options, expected
):
    camera = _Camera(options=options)
    sw = AidotCameraAudioSwitch(camera)
    sw.hass = hass
    sw.entity_id = "switch.cam_1_camera_audio"
    # Nothing to restore, or a state that is neither on nor off.
    mock_restore_cache(hass, [State(sw.entity_id, "unavailable")])

    await sw.async_added_to_hass()

    assert sw.is_on is expected
    assert camera.sdes_audio_override is expected


async def test_a_camera_audio_switch_without_an_entry_starts_on(hass):
    camera = _Camera()
    sw = AidotCameraAudioSwitch(camera)
    sw.hass = hass
    sw.entity_id = "switch.cam_1_camera_audio"

    await sw.async_added_to_hass()

    assert sw.is_on is True
    assert camera.sdes_audio_override is True


async def test_the_camera_audio_switch_sets_the_override_and_nothing_else():
    camera = _Camera(data=SimpleNamespace(online=True))
    sw = AidotCameraAudioSwitch(camera)
    writes = _written(sw)
    assert sw.unique_id == "cam-1_camera_audio"

    await sw.async_turn_off()
    assert (sw.is_on, camera.sdes_audio_override) == (False, False)
    await sw.async_turn_on()
    assert (sw.is_on, camera.sdes_audio_override) == (True, True)

    assert writes == [1, 1]
    # A local streaming preference: the camera itself is not told anything.
    assert camera.device_client.method_calls == []


@pytest.mark.parametrize(
    ("restored", "env", "expected", "told"),
    [
        ("on", None, True, True),
        ("off", "1", False, False),
        # Never chosen: the library decides, by its environment variable.
        (None, None, False, None),
        (None, "1", True, None),
    ],
)
async def test_full_resolution_is_off_until_chosen_and_then_kept(
    hass, monkeypatch, restored, env, expected, told
):
    if env is None:
        monkeypatch.delenv("AIDOT_SDES_MAIN_STREAM", raising=False)
    else:
        monkeypatch.setenv("AIDOT_SDES_MAIN_STREAM", env)
    camera = _Camera(data=SimpleNamespace(online=True))
    camera.device_client.sdes_main_stream = None
    sw = AidotFullResolutionSwitch(camera)
    sw.hass = hass
    sw.entity_id = "switch.cam_1_full_resolution"
    last = None if restored is None else SimpleNamespace(state=restored)
    sw.async_get_last_state = AsyncMock(return_value=last)
    await sw.async_added_to_hass()
    assert sw.is_on is expected
    assert camera.device_client.sdes_main_stream is told


async def test_full_resolution_is_the_librarys_to_apply():
    camera = _Camera(data=SimpleNamespace(online=True))
    camera.end_live_session = MagicMock()
    sw = AidotFullResolutionSwitch(camera)
    writes = _written(sw)
    await sw.async_turn_on()
    assert (sw.is_on, camera.device_client.sdes_main_stream) == (True, True)
    await sw.async_turn_off()
    assert (sw.is_on, camera.device_client.sdes_main_stream) == (False, False)
    assert writes == [1, 1]


async def test_switching_the_resolution_ends_the_session_that_has_the_other(hass):
    """A session kept warm went on with the picture it had, for as long as it was
    kept, and the switch read on."""
    camera = _Camera(data=SimpleNamespace(online=True))
    camera.end_live_session = MagicMock()
    sw = AidotFullResolutionSwitch(camera)
    sw.hass, sw.entity_id = hass, "switch.cam_1_full_resolution"
    sw.async_get_last_state = AsyncMock(return_value=SimpleNamespace(state="on"))
    sw.async_write_ha_state = lambda: None
    await sw.async_added_to_hass()
    camera.end_live_session.assert_not_called()  # restored, not switched
    await sw.async_turn_on()
    camera.end_live_session.assert_not_called()  # it was on
    await sw.async_turn_off()
    camera.end_live_session.assert_called_once()


# --------------------------------------------------------------------------- #
# Selects
# --------------------------------------------------------------------------- #


def test_a_select_shows_only_an_option_it_can_round_trip():
    camera = _Camera()
    sel = AidotCameraSelect(camera, _desc(CAMERA_SELECTS, "light_linger_duration"))
    assert sel.options == ["20", "30", "40", "50"]
    assert sel.current_option is None
    camera.data = SimpleNamespace(light_linger_duration=40)
    assert sel.current_option == "40"
    # A duration the camera reports but the select does not offer is unknown.
    camera.data.light_linger_duration = 45
    assert sel.current_option is None


async def test_a_select_sends_the_option_in_the_camera_s_own_form():
    camera = _Camera(data=SimpleNamespace(light_linger_duration=30))
    camera.device_client.async_set_light_linger_duration = AsyncMock(return_value=True)
    sel = AidotCameraSelect(camera, _desc(CAMERA_SELECTS, "light_linger_duration"))
    writes = _written(sel)

    await sel.async_select_option("50")

    # The wire takes seconds as a number, not the option's string.
    camera.device_client.async_set_light_linger_duration.assert_awaited_once_with(50)
    assert writes == [1]


async def test_a_select_change_that_fails_is_an_error():
    camera = _Camera(data=SimpleNamespace(light_behavior="constant"))
    camera.device_client.async_set_light_behavior = AsyncMock(
        side_effect=TimeoutError("no answer")
    )
    sel = AidotCameraSelect(camera, _desc(CAMERA_SELECTS, "light_behavior"))
    _written(sel, "Light behavior")
    with pytest.raises(HomeAssistantError) as err:
        await sel.async_select_option("flash")
    assert err.value.translation_key == "command_failed"
    assert err.value.translation_placeholders == {
        "action": "set Light behavior to flash",
        "error": "no answer",
    }
    camera.device_client.async_set_light_behavior.assert_awaited_once_with("flash")


# --------------------------------------------------------------------------- #
# Sensors
# --------------------------------------------------------------------------- #


def test_a_camera_sensor_is_unknown_until_the_camera_reports():
    camera = _Camera()
    sensor = AidotCameraSensor(camera, description=_desc(CAMERA_SENSORS, "wifi_rssi"))
    assert sensor.native_value is None
    camera.data = SimpleNamespace(wifi_rssi=-61)
    assert sensor.native_value == -61


def test_an_extras_sensor_reads_the_camera_s_own_answer():
    camera = _Camera(extras={"wifi": {"ssid": "example-net"}})
    sensor = AidotCameraExtraSensor(
        camera, description=_desc(CAMERA_EXTRA_SENSORS, "wifi_ssid")
    )
    assert sensor.native_value == "example-net"
    # The camera's next answer replaces the extras; the sensor follows it.
    camera.camera_extras = {"wifi": {}}
    assert sensor.native_value is None


# --------------------------------------------------------------------------- #
# The camera floodlight
# --------------------------------------------------------------------------- #


def test_the_floodlight_is_unknown_without_camera_status():
    camera = _Camera()
    light = AidotCameraFloodlight(camera)
    assert light.unique_id == "cam-1_floodlight"
    assert light.is_on is None
    # A status that is not a camera's (a bare cloud payload) says nothing
    # about a floodlight either.
    camera.data = SimpleNamespace(floodlight=True)
    assert light.is_on is None


def test_the_floodlight_reports_the_camera_status():
    status = CameraStatusData()
    status.floodlight = True
    camera = _Camera(data=status)
    light = AidotCameraFloodlight(camera)
    assert light.is_on is True
    status.floodlight = False
    assert light.is_on is False


async def test_the_floodlight_switches_through_the_camera():
    camera = _Camera(data=CameraStatusData())
    camera.device_client.async_set_floodlight = AsyncMock(return_value=True)
    light = AidotCameraFloodlight(camera)
    writes = _written(light)

    await light.async_turn_on()
    await light.async_turn_off()

    assert camera.device_client.async_set_floodlight.await_args_list == [
        ((True,),),
        ((False,),),
    ]
    assert writes == [1, 1]


async def test_a_floodlight_the_camera_will_not_light_is_an_error():
    camera = _Camera(data=CameraStatusData())
    camera.device_client.async_set_floodlight = AsyncMock(return_value=False)
    light = AidotCameraFloodlight(camera)
    writes = _written(light, "Floodlight")
    with pytest.raises(HomeAssistantError) as err:
        await light.async_turn_on()
    assert err.value.translation_key == "command_rejected"
    assert err.value.translation_placeholders == {"action": "turn on Floodlight"}
    assert writes == []
