"""A device added to the AiDot account appears within minutes, not hours.

The account refresh that adds devices runs every 6 hours. Each camera's
5-minute poll already fetches the account's full device list (through a
60 s cache), so a camera or light in that list without a coordinator yet
triggers the account refresh at once: no extra request unless something is
new. An account with no camera has no such poll, so its account refresh
runs every 30 minutes instead.
"""

import asyncio
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from aidot_cameras.const import CONF_DEVICE_LIST

from custom_components.aidot import coordinator as coordinator_module
from custom_components.aidot.coordinator import (
    UPDATE_DEVICE_LIST_INTERVAL,
    UPDATE_DEVICE_LIST_INTERVAL_NO_CAMERAS,
    AidotDeviceManagerCoordinator,
)


def _cam(dev_id):
    return {"id": dev_id, "modelId": "LK.IPC.A000088", "online": True}


def _light(dev_id):
    return {"id": dev_id, "modelId": "bulb", "type": "light", "aesKey": ["k" * 16]}


def _hub(dev_id):
    return {"id": dev_id, "modelId": "hub", "type": "gateway"}


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def time(self):
        return self.now


def _manager(devices, *, cameras=("cam1",), lights=()):
    m = object.__new__(AidotDeviceManagerCoordinator)
    m.hass = SimpleNamespace(loop=_Clock())
    m.config_entry = MagicMock()
    m.client = SimpleNamespace(
        async_get_all_device=AsyncMock(
            side_effect=lambda: {CONF_DEVICE_LIST: list(devices)}
        )
    )
    m.camera_coordinators = {c: object() for c in cameras}
    m.device_coordinators = {d: object() for d in lights}
    m._dev_cache = {}
    m._dev_cache_ts = 0.0
    m._dev_fetch_lock = asyncio.Lock()
    m._new_devices_asked = set()
    m.spawned = []

    def _spawn(coro, name):
        coro.close()
        m.spawned.append(name)

    m.spawn_entry_task = _spawn
    m.async_request_refresh = AsyncMock()
    return m


async def _poll(m, dev_id="cam1", *, later=61.0):
    m.hass.loop.now += later
    return await m.async_get_camera_device(dev_id)


async def test_a_new_camera_in_a_poll_list_refreshes_the_account():
    m = _manager([_cam("cam1"), _cam("cam2")])
    assert (await _poll(m))["id"] == "cam1"
    assert m.spawned == ["aidot-new-devices"]


async def test_a_new_light_refreshes_the_account_too():
    m = _manager([_cam("cam1"), _light("light1")])
    await _poll(m)
    assert m.spawned == ["aidot-new-devices"]


async def test_nothing_new_costs_nothing():
    m = _manager([_cam("cam1"), _light("light1")], lights=("light1",))
    await _poll(m)
    await _poll(m)
    assert m.client.async_get_all_device.await_count == 2
    assert m.spawned == []


async def test_a_device_the_integration_never_claims_does_not_refresh():
    m = _manager([_cam("cam1"), _hub("hub1")])
    await _poll(m)
    assert m.spawned == []


async def test_a_cached_poll_does_not_look():
    m = _manager([_cam("cam1"), _cam("cam2")])
    await _poll(m)
    await _poll(m, later=10.0)  # inside the 60 s cache: no fetch, no check
    assert m.client.async_get_all_device.await_count == 1
    assert m.spawned == ["aidot-new-devices"]


async def test_a_device_left_without_a_coordinator_asks_only_once():
    # A light the owner disabled has no coordinator on purpose.
    m = _manager([_cam("cam1"), _light("light1")])
    for _ in range(4):
        await _poll(m)
    assert m.spawned == ["aidot-new-devices"]


async def test_a_device_removed_and_added_back_asks_again():
    devices = [_cam("cam1"), _light("light1")]
    m = _manager(devices)
    await _poll(m)
    devices.pop()
    await _poll(m)
    devices.append(_light("light1"))
    await _poll(m)
    assert m.spawned == ["aidot-new-devices", "aidot-new-devices"]


async def test_the_check_never_fails_the_poll():
    m = _manager([_cam("cam1"), _cam("cam2")])
    m.device_coordinators = None  # set(None) raises inside the check
    assert (await _poll(m))["id"] == "cam1"
    assert m.spawned == []


async def _refresh(m):
    def _sync_cameras(current):
        m.camera_coordinators = {k: object() for k in current}

    m._note_unclaimed = lambda unclaimed: None
    m._sync_light_coordinators = lambda current: None
    m._sync_camera_coordinators = _sync_cameras
    m._follow_firmware_updates = lambda devices: None
    m._refresh_camera_attributes = lambda current: None
    m.update_interval = UPDATE_DEVICE_LIST_INTERVAL
    await AidotDeviceManagerCoordinator._async_update_data(m)


async def test_an_account_with_a_camera_keeps_the_six_hour_refresh():
    m = _manager([_cam("cam1"), _light("light1")])
    await _refresh(m)
    assert m.update_interval == UPDATE_DEVICE_LIST_INTERVAL == timedelta(hours=6)


async def test_an_account_without_a_camera_refreshes_every_30_minutes():
    m = _manager([_light("light1")], cameras=())
    await _refresh(m)
    assert m.update_interval == UPDATE_DEVICE_LIST_INTERVAL_NO_CAMERAS
    assert UPDATE_DEVICE_LIST_INTERVAL_NO_CAMERAS == timedelta(minutes=30)


def test_the_light_fixture_is_what_the_coordinator_calls_a_light():
    assert coordinator_module._is_light_device(_light("x"))
    assert coordinator_module._is_camera_device(_cam("x"))
    assert not coordinator_module._is_light_device(_hub("x"))
    assert not coordinator_module._is_camera_device(_hub("x"))
