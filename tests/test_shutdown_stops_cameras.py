"""Home Assistant stopping stops the cameras, as an unload does.

Home Assistant does not unload config entries when it stops, so a restart
left every camera session open and each camera kept a viewer slot until its
own timeout. The entry now listens for the stop event and runs the unload's
camera stop, side by side and bounded, so a camera that does not answer
cannot hold the shutdown up.
"""

import asyncio
import logging
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.const import EVENT_HOMEASSISTANT_STOP

from custom_components.aidot import _async_stop_cameras_at_shutdown
from custom_components.aidot.coordinator import AidotDeviceManagerCoordinator


def _camera(stop=None):
    client = SimpleNamespace(
        async_stop_motion_polling=AsyncMock(),
        async_stop_streaming=AsyncMock(side_effect=stop),
        async_stop_watching_unbind=AsyncMock(),
        async_stop_watching_events=AsyncMock(),
    )
    return SimpleNamespace(cancel_camera_extras=MagicMock(), device_client=client)


async def test_shutdown_stops_every_camera_side_by_side(caplog, monkeypatch):
    monkeypatch.setattr("custom_components.aidot.SHUTDOWN_STOP_TIMEOUT_S", 2.0)
    count = 3
    started: list[int] = []
    all_in = asyncio.Event()

    async def _stop():
        # Returns only once every camera's stop has begun: one at a time, the
        # first would never finish and the bound would cut them all off.
        started.append(1)
        if len(started) == count:
            all_in.set()
        await all_in.wait()

    cameras = {f"dev{i}": _camera(_stop) for i in range(count)}
    caplog.set_level(logging.INFO, logger="custom_components.aidot")

    await _async_stop_cameras_at_shutdown(SimpleNamespace(camera_coordinators=cameras))

    for cam in cameras.values():
        cam.device_client.async_stop_streaming.assert_awaited_once()
        cam.device_client.async_stop_watching_events.assert_awaited_once()
        cam.cancel_camera_extras.assert_called_once()
    assert "Stopped 3 of 3 cameras for shutdown in" in caplog.text


async def test_a_hung_camera_cannot_hold_shutdown_past_the_bound(caplog, monkeypatch):
    monkeypatch.setattr("custom_components.aidot.SHUTDOWN_STOP_TIMEOUT_S", 0.2)

    async def _hang():
        await asyncio.sleep(3600)

    hung = _camera(_hang)
    good = _camera()
    caplog.set_level(logging.INFO, logger="custom_components.aidot")

    began = time.monotonic()
    await _async_stop_cameras_at_shutdown(
        SimpleNamespace(camera_coordinators={"hung": hung, "good": good})
    )
    assert time.monotonic() - began < 2.0

    good.device_client.async_stop_streaming.assert_awaited_once()
    assert "camera hung: did not stop within" in caplog.text
    assert "Stopped 1 of 2 cameras for shutdown in" in caplog.text
    # The hung stop was cancelled; let it finish so no task lingers.
    await asyncio.sleep(0)


async def test_a_camera_whose_stop_raises_does_not_raise_out(caplog):
    bad = _camera(RuntimeError("boom"))
    caplog.set_level(logging.INFO, logger="custom_components.aidot")

    await _async_stop_cameras_at_shutdown(
        SimpleNamespace(camera_coordinators={"bad": bad})
    )
    # _async_stop_camera logs the failed step and still counts the camera.
    assert "async_stop_streaming failed during unload" in caplog.text
    assert "Stopped 1 of 1 cameras" in caplog.text


async def test_no_cameras_logs_nothing(caplog):
    caplog.set_level(logging.INFO, logger="custom_components.aidot")
    await _async_stop_cameras_at_shutdown(SimpleNamespace(camera_coordinators={}))
    assert "for shutdown" not in caplog.text


async def test_unload_still_stops_every_camera_then_the_client():
    order: list[str] = []
    cams = {
        "a": _camera(lambda: order.append("a")),
        "b": _camera(lambda: order.append("b")),
    }
    manager = SimpleNamespace(
        device_coordinators={},
        camera_coordinators=cams,
        client=SimpleNamespace(
            async_cleanup=AsyncMock(side_effect=lambda: order.append("client"))
        ),
    )

    await AidotDeviceManagerCoordinator.async_cleanup(manager)

    assert sorted(order[:2]) == ["a", "b"]
    assert order[2] == "client"


def _stop_listeners(hass) -> int:
    return hass.bus.async_listeners().get(EVENT_HOMEASSISTANT_STOP, 0)


async def test_the_stop_listener_runs_and_is_removed_on_unload(hass):
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.aidot import DOMAIN, async_setup_entry

    entry = MockConfigEntry(domain=DOMAIN, data={"id": "u"}, options={})
    entry.add_to_hass(hass)

    cam = _camera()
    manager = MagicMock()
    manager.async_config_entry_first_refresh = AsyncMock()
    manager.camera_coordinators = {"dev1": cam}

    # A server the last unload stopped is forgotten by this setup, so the
    # cameras can be given a new one; one that runs is kept.
    from custom_components.aidot import go2rtc_server, go2rtc_target

    hass.data.setdefault(DOMAIN, {})[go2rtc_server._SERVER] = SimpleNamespace(
        stopped=True, is_target=True
    )

    before = _stop_listeners(hass)
    with (
        patch(
            "custom_components.aidot.AidotDeviceManagerCoordinator",
            return_value=manager,
        ),
        patch("custom_components.aidot.AidotMotionNotifier", return_value=MagicMock()),
        patch.object(hass.config_entries, "async_forward_entry_setups", AsyncMock()),
        patch.object(
            go2rtc_target, "async_settle", wraps=go2rtc_target.async_settle
        ) as settle,
    ):
        assert await async_setup_entry(hass, entry) is True
        await hass.async_block_till_done(wait_background_tasks=True)
    assert _stop_listeners(hass) == before + 1
    assert go2rtc_server.current(hass) is None
    assert not go2rtc_server.is_target(hass)
    # Home Assistant is running: which go2rtc the cameras use is settled now,
    # not at the first view (go2rtc_target.async_settle).
    settle.assert_awaited_once_with(hass)

    # This integration's own go2rtc is stopped too, after the cameras that
    # publish into it: a child process outlives Home Assistant otherwise.
    order: list[str] = []
    cam.device_client.async_stop_streaming.side_effect = lambda: order.append("camera")
    own = SimpleNamespace(async_stop=AsyncMock(side_effect=lambda: order.append("own")))
    hass.data[DOMAIN][go2rtc_server._SERVER] = own

    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    cam.device_client.async_stop_streaming.assert_awaited_once()
    assert order == ["camera", "own"]

    # The entry's unload hooks remove the listener: a later stop event finds
    # nothing of this entry's to run. (Counted after the event, which took
    # Home Assistant's own one-time stop listeners with it.)
    remaining = _stop_listeners(hass)
    for cb in entry._on_unload:
        cb()
    entry._on_unload.clear()
    assert _stop_listeners(hass) == remaining - 1
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    cam.device_client.async_stop_streaming.assert_awaited_once()


@pytest.mark.parametrize(
    ("kind", "talk", "started"),
    [("addon", True, True), ("addon", False, False), ("managed", True, False)],
)
async def test_the_microphone_s_relay_is_started_with_home_assistant_not_by_a_view(
    hass, kind, talk, started
):
    """Beside another go2rtc, with two-way audio in use, the integration's
    own go2rtc relays the microphone (camera.py _talk_relay_url). Its first
    start takes a moment a view should not wait for."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.aidot import (
        DOMAIN,
        async_setup_entry,
        card_talk,
        go2rtc_server,
        go2rtc_target,
    )

    entry = MockConfigEntry(domain=DOMAIN, data={"id": "u"}, options={})
    entry.add_to_hass(hass)
    manager = MagicMock()
    manager.async_config_entry_first_refresh = AsyncMock()
    manager.camera_coordinators = {}
    target = go2rtc_target.Go2rtcTarget(
        "http://127.0.0.1:1984", object(), "127.0.0.1", 8554, kind
    )
    with (
        patch(
            "custom_components.aidot.AidotDeviceManagerCoordinator",
            return_value=manager,
        ),
        patch("custom_components.aidot.AidotMotionNotifier", return_value=MagicMock()),
        patch.object(hass.config_entries, "async_forward_entry_setups", AsyncMock()),
        patch.object(go2rtc_target, "async_settle", AsyncMock(return_value=target)),
        patch.object(card_talk, "wanted", return_value=talk),
    ):
        assert await async_setup_entry(hass, entry) is True
        await hass.async_block_till_done(wait_background_tasks=True)
    assert go2rtc_server.async_get_or_start.await_count == (1 if started else 0)
    for cb in entry._on_unload:
        cb()
    entry._on_unload.clear()
