"""What a camera coordinator lends and is lent: openers, live controls, listeners.

The camera entity lends the coordinator its session opener and its live-view
controls; the event entity and the sensors subscribe to motion. Each hands back
a remover, and a stale remover (an entity replaced by a reload) must not undo
its successor's registration. Also the extras fetch's guards.
"""

import logging
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from aidot_cameras.camera.sd_events import SdEvent
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.aidot import coordinator as coord_mod
from custom_components.aidot.const import DOMAIN

from .test_account_refresh import _camera_client
from .test_coordinator import _FakeList, _coord


@pytest.fixture
async def camera(hass):
    entry = MockConfigEntry(domain=DOMAIN, data={"id": "u"})
    entry.add_to_hass(hass)
    return coord_mod.AidotCameraUpdateCoordinator(
        hass, entry, _camera_client(), MagicMock()
    )


def test_a_stale_opener_remover_leaves_its_successor_alone(camera):
    async def _first():
        return True

    async def _second():
        return True

    remove_first = camera.register_session_opener(_first)
    remove_second = camera.register_session_opener(_second)
    remove_first()
    assert camera._sd_opener is _second
    remove_second()
    assert camera._sd_opener is None


async def test_an_opener_that_raises_still_lists_what_there_is():
    coord = _coord(_FakeList(records=[1]))

    async def _broken():
        raise RuntimeError("no publisher")

    coord._sd_opener = _broken
    assert await coord.async_list_sd_recordings(open_session=True) is True
    assert coord.sd_cache.records == [1]
    assert coord.device_client.calls == 1  # listed once, no wait for a session


def test_live_controls_are_lent_and_only_their_own_remover_takes_them_back(camera):
    stop, is_warm, rewarm = AsyncMock(), (lambda: True), AsyncMock()
    ended = []
    remove = camera.register_live_controls(
        stop=stop, is_warm=is_warm, rewarm=rewarm, end=ended.append
    )
    camera.end_live_session("why")
    assert ended == ["why"]
    assert (camera._live_stop, camera._live_is_warm, camera._live_rewarm) == (
        stop,
        is_warm,
        rewarm,
    )
    newer = AsyncMock()
    remove_newer = camera.register_live_controls(
        stop=newer, is_warm=is_warm, rewarm=rewarm, end=ended.append
    )
    remove()  # the replaced entity's remover
    assert camera._live_stop is newer
    remove_newer()
    assert camera._live_stop is camera._live_is_warm is camera._live_rewarm is None
    camera.end_live_session("nobody is there to ask")
    assert ended == ["why"]


def test_one_raising_motion_listener_does_not_starve_the_others(camera, caplog):
    seen = []

    def _broken(event):
        raise RuntimeError("entity gone")

    remove_broken = camera.add_motion_listener(_broken)
    remove_seen = camera.add_motion_listener(seen.append)
    event = {"eventType": "motion"}
    with caplog.at_level(logging.ERROR, logger=coord_mod.__name__):
        camera._handle_motion_event(event)
    assert seen == [event]
    assert "motion listener raised" in caplog.text
    # The camera recorded something, so it has been awake.
    assert camera._wifi_awake_seen is True

    remove_broken()
    remove_broken()  # a second removal is harmless
    remove_seen()
    camera._handle_motion_event(event)
    assert seen == [event]


def test_camera_info_and_data_come_from_the_client_and_the_last_poll(camera):
    assert camera.camera_info is camera.device_client.info
    assert camera.camera_data is None  # not polled yet
    camera.data = SimpleNamespace(online=True)
    assert camera.camera_data is camera.data


async def test_no_thumbnails_are_asked_while_a_recording_plays(camera):
    fetch = AsyncMock()
    dc = SimpleNamespace(device_id="cam1", async_get_sd_thumbnails=fetch)
    camera.media_slot_owner = coord_mod.SLOT_SD
    rec = SdEvent(2026, 10, 27, 21, 47, 20, 0, 0, 0)
    assert await camera._async_sd_thumbnails(dc, [rec]) == {}
    fetch.assert_not_awaited()


# ---------------------------------------------------------------- extras guards


def test_extras_not_yet_due_are_not_fetched(camera):
    camera.hass = MagicMock()
    due = time.monotonic() + 600
    camera._extras_due = due
    camera._schedule_camera_extras()
    camera.hass.async_create_background_task.assert_not_called()
    assert camera._extras_due == due


def test_without_hass_nothing_is_claimed(camera):
    camera.hass = None
    camera._schedule_camera_extras()
    # The window is not spent, so a coordinator that can schedule later is
    # not made to wait half an hour.
    assert camera._extras_due == 0.0
    assert camera._extras_inflight is False


def test_a_task_that_cannot_be_created_frees_the_slot(camera):
    def _refuse(coro, name=None):
        coro.close()
        raise RuntimeError("loop closing")

    camera.hass = SimpleNamespace(async_create_background_task=_refuse)
    with pytest.raises(RuntimeError):
        camera._schedule_camera_extras_inner()
    assert camera._extras_inflight is False
    # The guarded entry point used by the poll swallows it.
    camera._extras_due = 0.0
    camera._schedule_camera_extras()
    assert camera._extras_inflight is False


@pytest.mark.parametrize(
    "error", [TimeoutError(), RuntimeError("mqtt down")], ids=["timeout", "error"]
)
async def test_an_extra_the_camera_does_not_give_reads_as_none(camera, error):
    async def _getter():
        raise error

    camera.device_client.async_get_wifi_info = _getter
    assert await camera._async_ask_extra("wifi") is None


async def test_an_extra_the_camera_gives_is_returned(camera):
    camera.device_client.async_get_wifi_info = AsyncMock(return_value={"rssi": -60})
    assert await camera._async_ask_extra("wifi") == {"rssi": -60}
