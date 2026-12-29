"""Tests for AiDot light color-mode tracking on RGBW+CCT bulbs.

Regression coverage for the bug where a dual-mode bulb resting at a color
temperature was reported in HA as its last (stale) RGB color. The device sends
unambiguous single-field deltas (CCT-only or RGBW-only) but an ambiguous
login-sync that returns both registers; the entity must default to color temp
at startup and follow the library's active_color_mode on deltas.
"""

from types import SimpleNamespace

from aidot_cameras.device_client import DeviceStatusData

from custom_components.aidot.light import AidotLight

from homeassistant.components.light import ColorMode

# A retained RGB register value the device keeps returning in the ambiguous sync.
_STALE_PURPLE = (157, 0, 137, 0)


def _coord(
    active_color_mode=None,
    cct=3000,
    rgbw=_STALE_PURPLE,
    enable_rgbw=True,
    enable_cct=True,
):
    """Build a stub coordinator sufficient for AidotLight init + _update_status."""
    info = SimpleNamespace(
        dev_id="dev-1",
        model_id="light.A001497",
        name="Stairs Bulb",
        mac="",
        hw_version="",
        enable_rgbw=enable_rgbw,
        enable_cct=enable_cct,
        cct_min=1800,
        cct_max=6500,
    )
    # The library's status class, which tracks the active colour mode.
    data = DeviceStatusData()
    data.online = True
    data.on = True
    data.dimming = 255
    data.cct = cct
    data.rgbw = rgbw
    data.active_color_mode = active_color_mode
    return SimpleNamespace(
        device_client=SimpleNamespace(info=info),
        data=data,
        config_entry=SimpleNamespace(entry_id="entry-1"),
    )


def test_ambiguous_sync_at_init_shows_color_temp_not_stale_rgbw():
    # The crux: at startup the sync is ambiguous (active_color_mode None) and the
    # retained rgbw is a stale purple. A dual-mode bulb must default to color
    # temperature, NOT surface the stale RGB color.
    light = AidotLight(_coord(active_color_mode=None, cct=3000, rgbw=_STALE_PURPLE))
    assert light.color_mode == ColorMode.COLOR_TEMP


def test_cct_delta_sets_color_temp():
    light = AidotLight(_coord(active_color_mode="cct"))
    assert light.color_mode == ColorMode.COLOR_TEMP


def test_rgbw_delta_sets_rgbw():
    light = AidotLight(_coord(active_color_mode="rgbw"))
    assert light.color_mode == ColorMode.RGBW


def test_ambiguous_sync_does_not_revert_established_rgbw_mode():
    # Once a color (rgbw) delta established the mode, a later ambiguous sync
    # (active_color_mode None) must NOT revert color_mode away from RGBW.
    coord = _coord(active_color_mode="rgbw")
    light = AidotLight(coord)
    assert light.color_mode == ColorMode.RGBW
    coord.data.active_color_mode = None
    light._update_status()
    assert light.color_mode == ColorMode.RGBW


def test_color_temp_only_bulb_mode_unaffected():
    # A color-temp-only bulb (no RGBW capability) reports COLOR_TEMP and is not
    # touched by the active-mode logic even if data carries an rgbw tuple.
    light = AidotLight(
        _coord(enable_rgbw=False, enable_cct=True, active_color_mode=None)
    )
    assert light.color_mode == ColorMode.COLOR_TEMP
    assert light.supported_color_modes == {ColorMode.COLOR_TEMP}


async def test_command_cct_sets_active_mode_and_survives_a_later_update():
    # Commanding color temp must also set active_color_mode, so a subsequent
    # (possibly ambiguous) coordinator update does not revert the command back to
    # the pre-command mode. Bulb starts resting in rgbw.
    from unittest.mock import AsyncMock, MagicMock

    coord = _coord(active_color_mode="rgbw")
    coord.device_client.async_set_cct = AsyncMock()
    light = AidotLight(coord)
    light.async_write_ha_state = MagicMock()
    await light.async_turn_on(color_temp_kelvin=3000)
    assert coord.data.active_color_mode == "cct"
    assert light.color_mode == ColorMode.COLOR_TEMP
    light._update_status()  # a later refresh must not revert to RGBW
    assert light.color_mode == ColorMode.COLOR_TEMP


async def test_command_rgbw_sets_active_mode_and_survives_a_later_update():
    from unittest.mock import AsyncMock, MagicMock

    coord = _coord(active_color_mode="cct")
    coord.device_client.async_set_rgbw = AsyncMock()
    light = AidotLight(coord)
    light.async_write_ha_state = MagicMock()
    await light.async_turn_on(rgbw_color=(0, 255, 0, 0))
    assert coord.data.active_color_mode == "rgbw"
    assert light.color_mode == ColorMode.RGBW
    light._update_status()  # a later refresh must not revert to COLOR_TEMP
    assert light.color_mode == ColorMode.RGBW


async def test_command_on_a_bulb_without_mode_tracking_writes_no_mode():
    # A colour-temperature-only bulb keeps upstream's plain status, which has
    # no active_color_mode; a command sets the temperature and adds no field.
    from unittest.mock import AsyncMock, MagicMock

    coord = _coord(enable_rgbw=False, enable_cct=True)
    plain = DeviceStatusData.__mro__[1]()
    plain.online = plain.on = True
    coord.data = plain
    coord.device_client.async_set_cct = AsyncMock()
    light = AidotLight(coord)
    light.async_write_ha_state = MagicMock()
    await light.async_turn_on(color_temp_kelvin=4000)
    coord.device_client.async_set_cct.assert_awaited_once_with(4000)
    assert plain.cct == 4000
    assert not hasattr(plain, "active_color_mode")
    assert light.color_mode == ColorMode.COLOR_TEMP


def _coord_no_lan(**kw):
    """Coordinator whose device never reported over the LAN."""
    c = _coord(**kw)
    c.has_lan_state = False
    return c


def test_no_lan_state_reports_unknown_not_off():
    # A bulb that is powered on but off-LAN must not be published as "off":
    # the library status holds only defaults, and control is LAN-only.
    light = AidotLight(_coord_no_lan(active_color_mode=None, cct=3000))
    assert light.is_on is None
    assert light.brightness is None
    assert light.color_temp_kelvin is None
    assert light.rgbw_color is None


def test_lan_state_reports_real_values():
    coord = _coord(active_color_mode="cct", cct=3000)
    coord.has_lan_state = True
    light = AidotLight(coord)
    assert light.is_on is True
    assert light.color_temp_kelvin == 3000


async def test_command_without_lan_raises_clear_error():
    # Upstream raises a bare ConnectionError when there is no LAN session; the
    # entity must translate it instead of letting it surface as a 500.
    from unittest.mock import AsyncMock, MagicMock
    from homeassistant.exceptions import HomeAssistantError

    coord = _coord(active_color_mode="cct")
    coord.device_client.async_set_cct = AsyncMock(
        side_effect=ConnectionError("Device offline")
    )
    light = AidotLight(coord)
    light.async_write_ha_state = MagicMock()
    try:
        await light.async_turn_on(color_temp_kelvin=3000)
    except HomeAssistantError as exc:
        assert "not reachable over the local network" in str(exc)
    else:
        raise AssertionError("expected HomeAssistantError")


def _commanded_light(active_color_mode="cct"):
    """A light whose device calls are recorded, in order, on one mock."""
    from unittest.mock import AsyncMock, MagicMock

    coord = _coord(active_color_mode=active_color_mode)
    calls = MagicMock()
    for name in ("async_set_brightness", "async_set_cct", "async_set_rgbw"):
        setattr(coord.device_client, name, AsyncMock())
        calls.attach_mock(getattr(coord.device_client, name), name)
    coord.device_client.async_turn_on = AsyncMock()
    calls.attach_mock(coord.device_client.async_turn_on, "async_turn_on")
    light = AidotLight(coord)
    light.async_write_ha_state = MagicMock()
    return light, coord, calls


async def test_brightness_and_rgbw_together_apply_both():
    # A scene (or one call) setting brightness and a colour used to apply only
    # the brightness and drop the colour.
    from unittest.mock import call

    light, coord, calls = _commanded_light(active_color_mode="cct")
    await light.async_turn_on(brightness=128, rgbw_color=(0, 255, 0, 0))
    assert calls.mock_calls == [
        call.async_set_rgbw((0, 255, 0, 0)),
        call.async_set_brightness(128),
    ]
    assert light.brightness == 128
    assert light.rgbw_color == (0, 255, 0, 0)
    assert light.color_mode == ColorMode.RGBW
    assert coord.data.active_color_mode == "rgbw"
    assert light.is_on is True


async def test_brightness_and_color_temp_together_apply_both():
    from unittest.mock import call

    light, coord, calls = _commanded_light(active_color_mode="rgbw")
    await light.async_turn_on(brightness=64, color_temp_kelvin=4000)
    assert calls.mock_calls == [
        call.async_set_cct(4000),
        call.async_set_brightness(64),
    ]
    assert light.brightness == 64
    assert light.color_temp_kelvin == 4000
    assert light.color_mode == ColorMode.COLOR_TEMP
    assert coord.data.active_color_mode == "cct"


async def test_single_attribute_calls_send_only_that_attribute():
    from unittest.mock import call

    light, _coord_, calls = _commanded_light()
    await light.async_turn_on(brightness=10)
    assert calls.mock_calls == [call.async_set_brightness(10)]

    calls.reset_mock()
    await light.async_turn_on(color_temp_kelvin=2700)
    assert calls.mock_calls == [call.async_set_cct(2700)]

    calls.reset_mock()
    await light.async_turn_on(rgbw_color=(1, 2, 3, 4))
    assert calls.mock_calls == [call.async_set_rgbw((1, 2, 3, 4))]

    calls.reset_mock()
    await light.async_turn_on()
    assert calls.mock_calls == [call.async_turn_on()]


def test_a_dimmable_only_bulb_offers_brightness_alone():
    light = AidotLight(_coord(enable_rgbw=False, enable_cct=False))
    assert light.color_mode == ColorMode.BRIGHTNESS
    assert light.supported_color_modes == {ColorMode.BRIGHTNESS}
    assert light.brightness == 255


def test_a_bulb_with_no_status_yet_shows_nothing():
    coord = _coord()
    coord.data = None
    light = AidotLight(coord)
    assert light.is_on is None
    assert light.brightness is None


def test_a_device_update_is_followed_and_written():
    from unittest.mock import MagicMock

    coord = _coord(active_color_mode="cct")
    light = AidotLight(coord)
    light.async_write_ha_state = MagicMock()
    coord.data.on = False
    coord.data.dimming = 40
    coord.data.active_color_mode = "rgbw"

    light._handle_coordinator_update()

    assert light.is_on is False
    assert light.brightness == 40
    assert light.color_mode == ColorMode.RGBW
    light.async_write_ha_state.assert_called_once()


async def test_turning_off_records_off_and_writes():
    from unittest.mock import AsyncMock, MagicMock

    coord = _coord()
    coord.device_client.async_turn_off = AsyncMock()
    light = AidotLight(coord)
    light.async_write_ha_state = MagicMock()

    await light.async_turn_off()

    coord.device_client.async_turn_off.assert_awaited_once_with()
    assert coord.data.on is False
    assert light.is_on is False
    light.async_write_ha_state.assert_called_once()


async def test_turning_off_without_lan_raises_clear_error_and_keeps_state():
    from unittest.mock import AsyncMock, MagicMock

    import pytest

    from homeassistant.exceptions import HomeAssistantError

    coord = _coord()
    coord.device_client.async_turn_off = AsyncMock(
        side_effect=ConnectionError("Device offline")
    )
    light = AidotLight(coord)
    light._attr_name = "Stairs Bulb"
    light.async_write_ha_state = MagicMock()

    with pytest.raises(HomeAssistantError, match="not reachable over the local"):
        await light.async_turn_off()

    # Nothing was delivered, so nothing is recorded as changed.
    assert coord.data.on is True
    assert light.is_on is True
    light.async_write_ha_state.assert_not_called()


def test_the_light_loads_where_home_assistant_has_moved_its_names(monkeypatch):
    """Home Assistant 2028.2 drops ATTR_BRIGHTNESS and its like; the fields of
    light.turn_on that they stand for stay."""
    import importlib.util
    import sys

    from homeassistant.components import light as ha_light
    from homeassistant.components.light import const as ha_const

    from custom_components.aidot import light as ours

    names = ("ATTR_BRIGHTNESS", "ATTR_COLOR_TEMP_KELVIN", "ATTR_RGBW_COLOR")
    for name in names:
        # The oldest supported Home Assistant has them in the first alone.
        for module in (ha_light, ha_const):
            assert getattr(module, name, getattr(ours, name)) == getattr(ours, name)
            monkeypatch.delattr(module, name, raising=False)
    spec = importlib.util.spec_from_file_location(f"{ours.__name__}_2", ours.__file__)
    again = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, again)
    spec.loader.exec_module(again)
    assert again.ATTR_BRIGHTNESS == "brightness"
