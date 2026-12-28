"""One card recording after another on one session, and who gets it after."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.aidot import coordinator as coordinator_mod
from custom_components.aidot.camera import AidotCamera
from tests.test_sd_playback import (  # noqa: F401 - fast is a fixture
    REC,
    _capturing_coordinator,
    _reply,
    _Session,
    fast,
)


class _Kept(_Session):
    """A session of a library that can play on."""

    def __init__(self, plays=3, refuse=False):
        super().__init__(_reply(1), range(0, 2000, 10))
        self.can_play_next = False
        self.log = []
        self._refuse = refuse

    async def async_sd_finish(self, *, hold_s):
        self.log.append(("finished", hold_s))
        self.can_play_next = True

    async def async_sd_play_next(self, record, *, output_path, **options):
        self.log.append(("next", output_path, options))
        self.can_play_next = False
        if self._refuse:
            raise RuntimeError("the camera sent nothing")
        self._packets = iter(range(0, 2000, 10))
        self.last = 0

    async def stop(self):
        self.log.append("stopped")
        self.stopped = True


def _coordinator(hass, session, **kwargs):
    coord, seen = _capturing_coordinator(hass, session, **kwargs)
    opens = []
    real = coord.device_client.async_open_sd_playback

    async def _open(record, **options):
        opens.append(options["output_path"])
        return await real(record, **options)

    coord.device_client.async_open_sd_playback = _open
    return coord, opens


async def _play(coord, path):
    return await coord.async_capture_sd_recording(REC, path)


async def test_the_next_recording_plays_on_the_session_there_is(hass, fast):
    session = _Kept()
    coord, opens = _coordinator(hass, session)
    coord._live_playing = MagicMock()
    assert await _play(coord, "/tmp/1.ts") == "ok"
    # The file is finished, the session and not the slot is held.
    assert session.log == [("finished", coordinator_mod.SD_NEXT_HOLD_S + 5)]
    assert coord.media_slot_owner is None and not session.stopped
    assert await _play(coord, "/tmp/2.ts") == "ok"
    assert opens == ["/tmp/1.ts"]
    assert session.log[1][:2] == ("next", "/tmp/2.ts")
    assert session.log[1][2]["growing"] and session.log[1][2]["whole_sound"]
    coord._live_stop.assert_awaited_once()
    coord._live_playing.assert_called_once_with()
    # The live view was warm before the first of them: warmed after the last.
    await coord.async_let_go_of_sd_session()
    await hass.async_block_till_done()
    assert session.stopped
    assert [c.args for c in coord._live_rewarm.await_args_list][-1] == (True,)


async def test_nobody_asks_for_another_and_the_camera_is_let_go(
    hass, fast, monkeypatch
):
    monkeypatch.setattr(coordinator_mod, "SD_NEXT_HOLD_BATTERY_S", 0.05)
    session = _Kept()
    coord, _ = _coordinator(hass, session, battery=True)
    assert await _play(coord, "/tmp/1.ts") == "ok"
    assert session.log == [("finished", 5.05)] and not session.stopped
    await asyncio.sleep(0.2)
    assert session.stopped and coord._sd_held is None
    # A battery camera is not warmed again.
    assert all(c.args == (False,) for c in coord._live_rewarm.await_args_list)


async def test_a_live_view_takes_the_camera_at_once(hass, fast):
    session = _Kept()
    coord, _ = _coordinator(hass, session)
    assert await _play(coord, "/tmp/1.ts") == "ok"
    cam = object.__new__(AidotCamera)
    cam.coordinator = coord
    order = session.log

    async def _start(**_):
        order.append("live")

    assert await cam._start_live_keepalive(SimpleNamespace(start_keepalive=_start))
    assert order[-2:] == ["stopped", "live"]
    await hass.async_block_till_done()
    # It opens the live view itself: nothing else is to warm it.
    assert (True,) not in [c.args for c in coord._live_rewarm.await_args_list]


async def test_a_live_view_waits_for_a_session_that_is_closing(hass, fast):
    session = _Kept()
    coord, _ = _coordinator(hass, session)
    assert await _play(coord, "/tmp/1.ts") == "ok"
    go = asyncio.Event()
    stop = session.stop

    async def _slow():
        await go.wait()
        await stop()

    session.stop = _slow
    first = asyncio.create_task(coord.async_let_go_of_sd_session())
    await asyncio.sleep(0)
    second = asyncio.create_task(coord.async_let_go_of_sd_session(rewarm=False))
    await asyncio.sleep(0.02)
    first.cancel()  # its viewer has gone; the camera is let go all the same
    assert not second.done()
    go.set()
    await second
    assert session.stopped


async def test_somebody_who_watched_gets_the_picture_back_at_once(hass, fast):
    session = _Kept()
    coord, _ = _coordinator(hass, session)
    coord._live_is_watched = AsyncMock(return_value=True)
    assert await _play(coord, "/tmp/1.ts") == "ok"
    await hass.async_block_till_done()
    assert session.log == ["stopped"]
    coord._live_rewarm.assert_awaited_once_with(True)


async def test_a_session_that_does_not_play_on_is_replaced(hass, fast):
    session = _Kept(refuse=True)
    coord, opens = _coordinator(hass, session)
    assert await _play(coord, "/tmp/1.ts") == "ok"
    session._packets = iter(range(0, 2000, 10))
    session.last = 0
    assert await _play(coord, "/tmp/2.ts") == "ok"
    assert opens == ["/tmp/1.ts", "/tmp/2.ts"]
    assert "stopped" in session.log


async def test_an_older_library_is_stopped_after_each(hass, fast):
    session = _Session(_reply(1), range(0, 2000, 10))
    coord, _ = _coordinator(hass, session)
    assert await _play(coord, "/tmp/1.ts") == "ok"
    assert session.stopped and coord._sd_held is None


async def test_a_file_that_cannot_be_finished_ends_the_session(hass, fast):
    session = _Kept()
    session.async_sd_finish = AsyncMock(side_effect=RuntimeError("gone"))
    coord, _ = _coordinator(hass, session)
    assert await _play(coord, "/tmp/1.ts") == "ok"
    assert session.stopped and coord._sd_held is None


@pytest.mark.parametrize(
    ("answer", "watched"),
    [
        ({"cam": {"consumers": [{"id": 1}]}}, True),
        ({"cam": {"consumers": None}}, False),
        ({"cam": {}}, False),
        ({}, True),
        (None, True),
    ],
)
async def test_who_watches_is_go2rtcs_word(answer, watched):
    cam = object.__new__(AidotCamera)
    client = SimpleNamespace(list_streams=AsyncMock(return_value=answer))
    cam._go2rtc_target = AsyncMock(
        return_value=SimpleNamespace(client=lambda timeout: client)
    )
    cam.coordinator = SimpleNamespace(device_client=SimpleNamespace(device_id="d1"))
    name = cam._go2rtc_name
    if answer and "cam" in answer:
        client.list_streams.return_value = {name: answer["cam"]}
    assert await cam._somebody_watches() is watched
