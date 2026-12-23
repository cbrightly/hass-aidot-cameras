"""A mains camera's own warm-hold window (its Warm-hold number).

The integration-wide "Mains camera warm-hold" option still sets every mains
camera's window. A camera's Warm-hold number overrides it for that camera;
setting the number back to the option's value makes the camera follow the
option again. The windows are kept in the entry's options, read when a
camera opens a session, and changing one does not reload the entry.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from homeassistant.components.number import NumberDeviceClass
from homeassistant.const import EntityCategory, UnitOfTime

from custom_components.aidot import (
    _async_reload_on_options,
    _options_that_reload,
    library_settings,
    number,
)
from custom_components.aidot.const import (
    CONF_MAINS_IDLE_S,
    CONF_MAINS_IDLE_S_BY_CAMERA,
    DEFAULT_MAINS_IDLE_S,
    DOMAIN,
)
from custom_components.aidot.number import WARM_HOLD_NUMBER, AidotWarmHoldNumber

from .test_camera import _make_camera
from .test_platform_discovery import _camera, _keys, _setup

DEV = "eeee4444ffff5555"  # test_camera._make_camera's device id


# --------------------------------------------------------------------------- #
# Which window a camera opens with
# --------------------------------------------------------------------------- #


def test_a_camera_without_its_own_window_follows_the_option():
    assert _make_camera(options={CONF_MAINS_IDLE_S: 200})._stream_idle_s() == 200.0
    assert _make_camera(options={})._stream_idle_s() == float(DEFAULT_MAINS_IDLE_S)


def test_a_camera_with_its_own_window_opens_with_it():
    opts = {CONF_MAINS_IDLE_S: 200, CONF_MAINS_IDLE_S_BY_CAMERA: {DEV: 0}}
    assert _make_camera(options=opts)._stream_idle_s() == 0.0
    opts = {CONF_MAINS_IDLE_S_BY_CAMERA: {DEV: 90}}
    assert _make_camera(options=opts)._stream_idle_s() == 90.0


def test_another_cameras_window_does_not_apply():
    opts = {CONF_MAINS_IDLE_S: 200, CONF_MAINS_IDLE_S_BY_CAMERA: {"other": 5}}
    assert _make_camera(options=opts)._stream_idle_s() == 200.0


def test_a_battery_camera_ignores_any_window():
    opts = {CONF_MAINS_IDLE_S_BY_CAMERA: {DEV: 600}}
    assert _make_camera(is_battery=True, options=opts)._stream_idle_s() == 15.0


def test_a_stored_value_that_is_not_seconds_counts_as_none():
    for bad in ("x", None, [1]):
        opts = {CONF_MAINS_IDLE_S: 40, CONF_MAINS_IDLE_S_BY_CAMERA: {DEV: bad}}
        assert library_settings.camera_warm_hold_override(opts, DEV) is None
        assert library_settings.camera_warm_hold_s(opts, DEV) == 40.0
    opts = {CONF_MAINS_IDLE_S_BY_CAMERA: "not a mapping"}
    assert library_settings.camera_warm_hold_s(opts, DEV) == DEFAULT_MAINS_IDLE_S


def test_setting_the_options_value_clears_the_override():
    opts = {CONF_MAINS_IDLE_S: 30, "other": 1}
    set_ = library_settings.with_camera_warm_hold(opts, DEV, 120)
    assert set_[CONF_MAINS_IDLE_S_BY_CAMERA] == {DEV: 120}
    assert set_["other"] == 1 and opts == {CONF_MAINS_IDLE_S: 30, "other": 1}
    cleared = library_settings.with_camera_warm_hold(set_, DEV, 30)
    assert CONF_MAINS_IDLE_S_BY_CAMERA not in cleared
    # Another camera's override is kept when one is cleared.
    both = library_settings.with_camera_warm_hold(set_, "other-cam", 0)
    assert library_settings.with_camera_warm_hold(both, DEV, 30)[
        CONF_MAINS_IDLE_S_BY_CAMERA
    ] == {"other-cam": 0}


# --------------------------------------------------------------------------- #
# No reload
# --------------------------------------------------------------------------- #


def test_the_windows_are_a_live_option():
    a = {CONF_MAINS_IDLE_S: 30}
    b = {CONF_MAINS_IDLE_S: 30, CONF_MAINS_IDLE_S_BY_CAMERA: {DEV: 5}}
    assert _options_that_reload(a) == _options_that_reload(b)


async def test_changing_a_window_does_not_reload_but_the_option_still_does():
    hass = MagicMock()
    hass.data = {DOMAIN: {"options-e1": {CONF_MAINS_IDLE_S: 30}}}
    hass.config_entries.async_reload = AsyncMock()
    entry = MagicMock(
        entry_id="e1",
        options={CONF_MAINS_IDLE_S: 30, CONF_MAINS_IDLE_S_BY_CAMERA: {DEV: 5}},
    )
    await _async_reload_on_options(hass, entry)
    hass.config_entries.async_reload.assert_not_awaited()

    entry.options = {CONF_MAINS_IDLE_S: 60, CONF_MAINS_IDLE_S_BY_CAMERA: {DEV: 5}}
    await _async_reload_on_options(hass, entry)
    hass.config_entries.async_reload.assert_awaited_once_with("e1")


# --------------------------------------------------------------------------- #
# The number entity
# --------------------------------------------------------------------------- #


async def test_every_mains_camera_gets_one_and_a_battery_camera_none():
    account, entry, added, add_entities = _setup()
    account.camera_coordinators["m"] = _camera("m", data=SimpleNamespace())
    account.camera_coordinators["b"] = _camera(
        "b", data=SimpleNamespace(), is_battery=True
    )
    await number.async_setup_entry(None, entry, add_entities)
    assert "m_warm_hold" in _keys(added)
    assert "b_warm_hold" not in _keys(added)
    account.refresh()
    assert _keys(added).count("m_warm_hold") == 1


def _entity(options):
    coord = _camera(DEV, data=SimpleNamespace(online=False))
    coord.last_update_success = True
    entry = SimpleNamespace(entry_id="e1", options=dict(options))
    coord.config_entry = entry
    entity = AidotWarmHoldNumber(coord, description=WARM_HOLD_NUMBER)
    hass = MagicMock()

    def _update(e, *, options):
        e.options = options

    hass.config_entries.async_update_entry = MagicMock(side_effect=_update)
    entity.hass = hass
    entity.async_write_ha_state = MagicMock()
    return entity, entry


def test_the_entity_is_a_config_duration_in_seconds():
    entity, _ = _entity({})
    assert entity._attr_unique_id == f"{DEV}_warm_hold"
    assert entity.entity_category == EntityCategory.CONFIG
    assert entity.device_class == NumberDeviceClass.DURATION
    assert entity.native_unit_of_measurement == UnitOfTime.SECONDS
    assert (entity.native_min_value, entity.native_max_value) == (0, 3600)


def test_it_shows_the_window_the_camera_opens_with():
    entity, _ = _entity({CONF_MAINS_IDLE_S: 45})
    assert entity.native_value == 45.0
    assert entity.extra_state_attributes == {"follows_integration_option": True}
    entity, _ = _entity({CONF_MAINS_IDLE_S: 45, CONF_MAINS_IDLE_S_BY_CAMERA: {DEV: 0}})
    assert entity.native_value == 0.0
    assert entity.extra_state_attributes == {"follows_integration_option": False}


def test_it_stays_available_while_the_camera_is_offline():
    entity, _ = _entity({})
    assert entity.available is True


async def test_setting_it_stores_the_window_and_back_follows_the_option():
    entity, entry = _entity({CONF_MAINS_IDLE_S: 30})
    await entity.async_set_native_value(300)
    assert entry.options[CONF_MAINS_IDLE_S_BY_CAMERA] == {DEV: 300}
    assert entity.native_value == 300.0
    entity.async_write_ha_state.assert_called()

    await entity.async_set_native_value(30)
    assert CONF_MAINS_IDLE_S_BY_CAMERA not in entry.options
    assert entity.extra_state_attributes == {"follows_integration_option": True}
    # The integration-wide option is untouched throughout.
    assert entry.options[CONF_MAINS_IDLE_S] == 30


async def test_saving_the_streaming_options_keeps_the_cameras_windows(
    hass, mock_setup_entry
):
    from homeassistant.data_entry_flow import FlowResultType
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"id": "u"},
        options={CONF_MAINS_IDLE_S: 30, CONF_MAINS_IDLE_S_BY_CAMERA: {DEV: 0}},
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "streaming"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], user_input={CONF_MAINS_IDLE_S: 60}
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_MAINS_IDLE_S] == 60
    assert entry.options[CONF_MAINS_IDLE_S_BY_CAMERA] == {DEV: 0}
