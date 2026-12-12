"""The account refresh: signing in, the device list, and the coordinators it builds.

The manager coordinator is the one place devices come into being. These tests
drive the real one against a stand-in account client: what its setup reads and
signs in with, how a refresh survives expired tokens, which coordinator each
device record gets, and how each per-device coordinator is brought up.
"""

import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from aidot_cameras.device_client import CameraDeviceClient
from aidot_cameras.exceptions import AidotAuthFailed, AidotUserOrPassIncorrect
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.aidot import coordinator as coord_mod
from aidot_cameras.const import CONF_DEVICE_LIST

from custom_components.aidot.const import DOMAIN

CAMERA = {"id": "cam1", "modelId": "LK.IPC.A000088", "online": True}
LIGHT = {
    "id": "light1",
    "modelId": "LK.light.A001497",
    "type": "light",
    "aesKey": ["k"],
    "online": True,
}
HUB = {"id": "hub1", "modelId": "LK.hub.B1", "type": "gateway"}


def _camera_client(dev_id="cam1"):
    """A camera client the library would build: a CameraDeviceClient."""
    dc = MagicMock(spec=CameraDeviceClient)
    dc.device_id = dev_id
    dc.is_battery_camera = False
    dc.info = SimpleNamespace(dev_id=dev_id, name="Camera", firmware_version=None)
    dc.status = SimpleNamespace(online=True)
    dc.stream_rtsp_url = None
    dc._streaming_active = False
    return dc


def _light_client(dev_id="light1"):
    """Upstream's light client: an on_status_update attribute, no helper."""
    return SimpleNamespace(
        info=SimpleNamespace(dev_id=dev_id, name="Lamp"),
        status=SimpleNamespace(online=False),
        on_status_update=None,
        lan_address=None,
        async_login=AsyncMock(),
    )


@pytest.fixture
def account():
    """The account client the manager builds, standing in for AidotClient."""
    client = MagicMock()
    client.login_info = {"accessToken": "t"}
    client.async_get_all_device = AsyncMock(return_value={CONF_DEVICE_LIST: []})
    client.async_ensure_token = AsyncMock(return_value=True)
    client.async_post_login = AsyncMock()
    client.async_cleanup = AsyncMock()
    with patch.object(coord_mod, "AidotClient", return_value=client):
        yield client


@pytest.fixture
async def manager(hass, account):
    entry = MockConfigEntry(domain=DOMAIN, data={"id": "u"}, options={})
    entry.add_to_hass(hass)
    mgr = coord_mod.AidotDeviceManagerCoordinator(hass, entry)
    entry.runtime_data = mgr
    # Bringing a coordinator up is its own test below; here, only record it.
    mgr._async_init_coordinator = AsyncMock()
    return mgr


def _devices(account, *records):
    account.async_get_all_device.return_value = {CONF_DEVICE_LIST: list(records)}


# ---------------------------------------------------------------- the networks


async def test_ha_networks_are_read_from_the_enabled_adapters(hass):
    adapters = [
        {"enabled": False, "ipv4": [{"address": "198.51.100.2", "network_prefix": 24}]},
        {
            "enabled": True,
            "ipv4": [
                {"address": "192.0.2.10", "network_prefix": 24},
                {"address": "not an address", "network_prefix": 24},
                {"network_prefix": 24},
            ],
        },
        {"enabled": True, "ipv4": None},
    ]
    with patch(
        "homeassistant.components.network.async_get_adapters",
        AsyncMock(return_value=adapters),
    ):
        nets = await coord_mod._ha_ipv4_networks(hass)
    assert [str(n) for n in nets] == ["192.0.2.0/24"]


async def test_unreadable_adapters_mean_no_networks_not_a_guess(hass):
    with patch(
        "homeassistant.components.network.async_get_adapters",
        AsyncMock(side_effect=RuntimeError("no network integration")),
    ):
        assert await coord_mod._ha_ipv4_networks(hass) == []


# ---------------------------------------------------------------- setup


async def test_setup_reads_the_networks_and_signs_in_only_without_a_token(
    manager, account
):
    nets = [object()]
    with patch.object(coord_mod, "_ha_ipv4_networks", AsyncMock(return_value=nets)):
        await manager._async_setup()
    assert manager.lan_networks is nets
    account.async_post_login.assert_not_awaited()

    account.login_info = {}
    with patch.object(coord_mod, "_ha_ipv4_networks", AsyncMock(return_value=[])):
        await manager._async_setup()
    account.async_post_login.assert_awaited_once()


async def test_a_wrong_password_at_setup_asks_for_reauthentication(manager, account):
    account.login_info = {}
    account.async_post_login.side_effect = AidotUserOrPassIncorrect("bad password")
    with (
        patch.object(coord_mod, "_ha_ipv4_networks", AsyncMock(return_value=[])),
        pytest.raises(ConfigEntryAuthFailed),
    ):
        await manager._async_setup()


# ---------------------------------------------------------------- expired tokens


async def test_expired_tokens_are_renewed_headlessly_and_the_list_asked_again(
    manager, account
):
    account.async_get_all_device.side_effect = [
        AidotAuthFailed("expired"),
        {CONF_DEVICE_LIST: [HUB]},
    ]
    await manager._async_update_data()
    account.async_ensure_token.assert_awaited_once()
    assert manager.account_device_ids == {"hub1"}


async def test_no_headless_login_means_reauthentication(manager, account):
    account.async_get_all_device.side_effect = AidotAuthFailed("expired")
    account.async_ensure_token.return_value = False
    with pytest.raises(ConfigEntryAuthFailed):
        await manager._async_update_data()
    assert account.async_get_all_device.await_count == 1


async def test_a_renewed_token_that_is_refused_again_means_reauthentication(
    manager, account
):
    account.async_get_all_device.side_effect = AidotAuthFailed("expired")
    with pytest.raises(ConfigEntryAuthFailed):
        await manager._async_update_data()
    assert account.async_get_all_device.await_count == 2


# ---------------------------------------------------------------- the device list


async def test_each_device_gets_the_coordinator_its_client_can_answer(manager, account):
    cam_dc, light_dc = _camera_client(), _light_client()
    account.get_device_client.side_effect = lambda d: {
        "cam1": cam_dc,
        "light1": light_dc,
    }[d["id"]]
    _devices(account, CAMERA, LIGHT, HUB)
    await manager._async_update_data()

    cam = manager.camera_coordinators["cam1"]
    light = manager.device_coordinators["light1"]
    assert type(cam) is coord_mod.AidotCameraUpdateCoordinator
    assert type(light) is coord_mod.AidotDeviceUpdateCoordinator
    assert cam.device_client is cam_dc and light.device_client is light_dc
    # The camera's coordinator starts from its constructor's state, polling
    # the cloud on its own interval.
    assert cam.update_interval == coord_mod.UPDATE_CAMERA_ATTRS_INTERVAL
    assert cam.camera_extras == {} and cam.media_slot_owner is None
    assert cam.sd_cache is None and not cam.sd_playback_active
    # Each was brought up once; the hub was claimed by neither.
    assert manager._async_init_coordinator.await_count == 2
    assert [u["id"] for u in manager.unclaimed] == ["hub1"]
    assert manager.account_device_ids == {"cam1", "light1", "hub1"}
    # With a camera on the account, its polls find new devices; the account
    # refresh itself can slow down.
    assert manager.update_interval == coord_mod.UPDATE_DEVICE_LIST_INTERVAL

    # A second refresh builds nothing new.
    await manager._async_update_data()
    assert account.get_device_client.call_count == 2
    assert manager._async_init_coordinator.await_count == 2


async def test_the_cloud_online_flag_is_carried_onto_a_light(manager, account):
    light_dc = _light_client()
    account.get_device_client.return_value = light_dc
    _devices(account, LIGHT)
    await manager._async_update_data()
    light = manager.device_coordinators["light1"]
    # Not yet logged in over the LAN, but the cloud says it is reachable.
    assert light_dc.status.online is True
    assert light.data is light_dc.status
    # An account with no camera is refreshed often: nothing else finds devices.
    assert manager.update_interval == coord_mod.UPDATE_DEVICE_LIST_INTERVAL_NO_CAMERAS

    pushed = MagicMock()
    light.async_set_updated_data = pushed
    # No flag, or the same flag again, pushes nothing.
    _devices(account, {k: v for k, v in LIGHT.items() if k != "online"})
    await manager._async_update_data()
    _devices(account, LIGHT)
    await manager._async_update_data()
    pushed.assert_not_called()
    _devices(account, dict(LIGHT, online=False))
    await manager._async_update_data()
    assert light_dc.status.online is False
    pushed.assert_called_once_with(light_dc.status)


async def test_a_camera_the_library_built_a_plain_client_for_is_skipped(
    manager, account, caplog
):
    account.get_device_client.return_value = _light_client("cam1")
    _devices(account, CAMERA)
    with caplog.at_level(logging.WARNING, logger=coord_mod.__name__):
        await manager._async_update_data()
    assert manager.camera_coordinators == {}
    manager._async_init_coordinator.assert_not_awaited()
    assert "plain device client" in caplog.text


async def test_a_disabled_light_gets_no_client_at_all(hass, manager, account):
    reg = dr.async_get(hass)
    device = reg.async_get_or_create(
        config_entry_id=manager.config_entry.entry_id,
        identifiers={(DOMAIN, "light1")},
    )
    reg.async_update_device(device.id, disabled_by=dr.DeviceEntryDisabler.USER)
    _devices(account, LIGHT)
    await manager._async_update_data()
    account.get_device_client.assert_not_called()
    assert manager.device_coordinators == {}


async def test_attribute_refresh_skips_a_camera_without_a_coordinator(manager):
    # A camera in the list that was skipped (see above) has nothing to update.
    manager._refresh_camera_attributes({"cam1": CAMERA})


# ---------------------------------------------------------------- bringing one up


@pytest.mark.parametrize(
    ("state", "first_refresh"),
    [(ConfigEntryState.SETUP_IN_PROGRESS, True), (ConfigEntryState.LOADED, False)],
)
async def test_a_coordinator_is_brought_up_the_way_the_entry_state_allows(
    hass, account, state, first_refresh
):
    entry = MockConfigEntry(domain=DOMAIN, data={"id": "u"}, state=state)
    entry.add_to_hass(hass)
    mgr = coord_mod.AidotDeviceManagerCoordinator(hass, entry)
    coord = SimpleNamespace(
        device_client=_light_client(),
        async_config_entry_first_refresh=AsyncMock(),
        _async_setup=AsyncMock(),
        async_refresh=AsyncMock(),
    )
    await mgr._async_init_coordinator(coord)
    if first_refresh:
        coord.async_config_entry_first_refresh.assert_awaited_once()
        coord._async_setup.assert_not_awaited()
    else:
        # A device found after setup: the setup hook (motion polling on a
        # camera) runs, which a plain refresh would skip.
        coord.async_config_entry_first_refresh.assert_not_awaited()
        coord._async_setup.assert_awaited_once()
        coord.async_refresh.assert_awaited_once()


async def test_a_coordinator_that_fails_to_come_up_is_logged_not_raised(
    hass, account, caplog
):
    entry = MockConfigEntry(
        domain=DOMAIN, data={"id": "u"}, state=ConfigEntryState.LOADED
    )
    entry.add_to_hass(hass)
    mgr = coord_mod.AidotDeviceManagerCoordinator(hass, entry)
    coord = SimpleNamespace(
        device_client=_light_client(),
        _async_setup=AsyncMock(side_effect=RuntimeError("no route")),
        async_refresh=AsyncMock(),
    )
    with caplog.at_level(logging.WARNING, logger=coord_mod.__name__):
        await mgr._async_init_coordinator(coord)
    coord.async_refresh.assert_not_awaited()
    assert "failed to initialise coordinator for light1" in caplog.text


async def test_a_light_coordinator_takes_status_pushes_once_set_up(hass, manager):
    light_dc = _light_client()
    light = coord_mod.AidotDeviceUpdateCoordinator(hass, manager.config_entry, light_dc)
    with patch.object(coord_mod, "device_session_authenticated", return_value=True):
        await light._async_setup()
    light_dc.async_login.assert_awaited_once()
    # Upstream's client has no helper; the attribute is set instead.
    assert light_dc.on_status_update == light._handle_status_update


# ---------------------------------------------------------------- unload


async def test_cleanup_clears_the_light_callbacks_and_stops_the_client(
    manager, account
):
    light_dc = _light_client()
    light_dc.on_status_update = object()
    manager.device_coordinators["light1"] = SimpleNamespace(device_client=light_dc)
    await manager.async_cleanup()
    assert light_dc.on_status_update is None
    account.async_cleanup.assert_awaited_once()


# ---------------------------------------------------------------- other entries


async def test_camera_coordinators_come_only_from_loaded_entries(hass):
    def _entry(state, runtime_data):
        entry = MockConfigEntry(domain=DOMAIN, data={"id": "u"}, state=state)
        entry.add_to_hass(hass)
        if runtime_data is not None:
            entry.runtime_data = runtime_data
        return entry

    first, second = object(), object()
    _entry(ConfigEntryState.LOADED, SimpleNamespace(camera_coordinators={"a": first}))
    _entry(ConfigEntryState.LOADED, None)
    _entry(ConfigEntryState.LOADED, SimpleNamespace(camera_coordinators=None))
    _entry(
        ConfigEntryState.SETUP_RETRY,
        SimpleNamespace(camera_coordinators={"c": object()}),
    )
    _entry(ConfigEntryState.LOADED, SimpleNamespace(camera_coordinators={"b": second}))
    assert coord_mod.get_camera_coordinators(hass) == {"a": first, "b": second}


async def test_a_camera_whose_teardown_fails_still_leaves(
    hass, manager, account, caplog
):
    cam_dc = _camera_client()
    account.get_device_client.return_value = cam_dc
    _devices(account, CAMERA)
    await manager._async_update_data()
    cam = manager.camera_coordinators["cam1"]
    cam.cancel_camera_extras = MagicMock(side_effect=RuntimeError("torn"))

    _devices(account, HUB)
    with caplog.at_level(logging.WARNING, logger=coord_mod.__name__):
        await manager._async_update_data()
        await hass.async_block_till_done()
    assert manager.camera_coordinators == {}
    assert "camera cam1: teardown after removal failed" in caplog.text
    # The stops spawned before the failure still ran.
    cam_dc.async_stop_streaming.assert_awaited_once()
    cam_dc.async_stop_motion_polling.assert_awaited_once()


# ---------------------------------------------------------------- the registry


async def test_a_device_the_registry_does_not_have_has_no_name(hass):
    assert coord_mod.registry_device_name(hass, "entry1", "nobody") is None


async def test_a_registry_that_cannot_be_read_counts_as_enabled(hass):
    with patch.object(coord_mod.dr, "async_get", side_effect=RuntimeError("boom")):
        assert coord_mod._device_disabled(hass, "entry1", "light1") is False
