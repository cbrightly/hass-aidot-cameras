"""What only a battery camera itself knows is read while a view has it awake."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.aidot import coordinator as coordinator_module
from custom_components.aidot.camera import AidotCamera
from custom_components.aidot.coordinator import AidotCameraUpdateCoordinator

_GETTERS = AidotCameraUpdateCoordinator._EXTRAS_GETTERS


@pytest.fixture(autouse=True)
def _no_real_waits(monkeypatch):
    monkeypatch.setattr(coordinator_module, "SD_SESSION_POLL_S", 0.01)
    monkeypatch.setattr(coordinator_module, "SD_RIDE_SETTLE_S", 0.0)


def _coord(*, battery=True, session=True):
    coord = AidotCameraUpdateCoordinator.__new__(AidotCameraUpdateCoordinator)
    coord.camera_extras = {}
    coord._extras_tried = set()
    coord._listeners = {}
    coord.device_client = SimpleNamespace(
        device_id="cam1",
        is_battery_camera=battery,
        has_live_session=session,
        cloud_reports_offline=False,
        stream_rtsp_url="rtsp://127.0.0.1:8554/cam1",
        start_keepalive=AsyncMock(),
        async_wake_camera=AsyncMock(),
        **{getter: AsyncMock(return_value={"x": 1}) for getter in _GETTERS.values()},
    )
    return coord


def _asked(coord):
    """The keys whose getter was used (a test may have replaced one)."""
    client = coord.device_client
    return [
        key
        for key, getter in _GETTERS.items()
        if getattr(getattr(client, getter), "await_count", 0)
    ]


async def test_a_view_has_everything_asked_once_and_opens_nothing():
    coord = _coord()
    await coord.async_ride_extras()
    assert set(coord.camera_extras) == set(_GETTERS)
    coord.device_client.start_keepalive.assert_not_awaited()
    coord.device_client.async_wake_camera.assert_not_awaited()
    # The next view finds nothing due.
    assert coord.extras_ride_is_due() is False
    await coord.async_ride_extras()
    assert coord.device_client.async_get_wifi_info.await_count == 1


async def test_a_view_that_ends_stops_the_asking():
    coord = _coord()

    async def _last_answer():
        coord.device_client.has_live_session = False
        return {"humanDetect": True}

    coord.device_client.async_get_detection_types = _last_answer
    await coord.async_ride_extras()
    assert coord.camera_extras == {"detect": {"humanDetect": True}}
    assert _asked(coord) == []
    # Not finished: the next view goes on.
    assert coord.extras_ride_is_due() is True


async def test_a_view_that_never_connects_asks_nothing():
    coord = _coord(session=False)
    coord.device_client.stream_rtsp_url = None
    await coord.async_ride_extras()
    assert _asked(coord) == []
    assert coord.extras_ride_is_due() is True


async def test_an_unanswered_question_leaves_what_was_known():
    coord = _coord()
    coord.camera_extras = {"wifi": {"ssid": "x"}}
    coord.device_client.async_get_wifi_info = AsyncMock(return_value=None)
    await coord.async_ride_extras()
    assert coord.camera_extras["wifi"] == {"ssid": "x"}


async def test_a_mains_camera_is_left_to_its_polls():
    coord = _coord(battery=False)
    assert coord.extras_ride_is_due() is False
    await coord.async_ride_extras()
    assert _asked(coord) == []


async def test_a_change_on_a_battery_camera_is_read_back():
    # The change woke it. A full refresh would be asked of a sleeping camera.
    coord = _coord()
    await coord.async_refresh_camera_extras()
    assert _asked(coord) == []
    await coord.async_refresh_camera_extras(only="detect")
    assert _asked(coord) == ["detect"]


@pytest.mark.parametrize("due", [True, False])
def test_a_served_view_starts_it_in_the_background_when_due(due):
    cam = object.__new__(AidotCamera)
    cam.coordinator = MagicMock()
    cam.coordinator.extras_ride_is_due.return_value = due
    cam.coordinator.async_ride_extras = MagicMock(return_value="ride")
    cam._ask_for_extras_over_this_view()
    calls = cam.coordinator.spawn_entry_task.call_args_list
    assert [c.args for c in calls] == ([("ride", "aidot extras over a view")] * due)


async def test_two_views_at_once_ask_once():
    coord = _coord()
    await asyncio.gather(coord.async_ride_extras(), coord.async_ride_extras())
    assert coord.device_client.async_get_wifi_info.await_count == 1
