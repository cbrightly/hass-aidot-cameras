"""When the cameras publish into this integration's own go2rtc.

The order is: an explicit AIDOT_GO2RTC_API, a go2rtc on port 1984, then the
integration's own server, started only when neither of the first two is
there. An install that has a go2rtc on 1984 must never be moved off it by a
restart on which that server was slow: whatever else reads it (an NVR, a
dashboard card) would lose the cameras.
"""

import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import CoreState

from custom_components.aidot import go2rtc_server as gs
from custom_components.aidot import go2rtc_target as gt
from custom_components.aidot.const import DOMAIN

_API = "http://127.0.0.1:41001"


@pytest.fixture(autouse=True)
def _fresh(hass, monkeypatch):
    monkeypatch.delenv("AIDOT_GO2RTC_API", raising=False)
    hass.set_state(CoreState.running)
    gt.invalidate(hass)
    # An install known, from an earlier run, to have no go2rtc on port 1984
    # (conftest's default, said again here where the tests turn on it).
    hass.data.setdefault(DOMAIN, {})[gs._SEEN] = False


@pytest.fixture
def own(hass, monkeypatch):
    """A go2rtc program is here: starting it gives a running server."""
    server = SimpleNamespace(
        api_url=_API,
        rtsp_port=41002,
        running=True,
        started_once=True,
        is_target=False,
        query_url=_API.replace("//", "//user:password@"),
    )

    async def _start(h):
        h.data.setdefault(DOMAIN, {})[gs._SERVER] = server
        return server

    start = AsyncMock(side_effect=_start)
    monkeypatch.setattr(gs, "async_get_or_start", start)
    server.start = start
    return server


def _port_1984(answers: bool):
    return patch.object(gt, "_addon_answers", AsyncMock(return_value=answers))


def _is_own(target) -> bool:
    return (target.kind, target.api_url, target.rtsp_host, target.rtsp_port) == (
        "managed",
        _API,
        "127.0.0.1",
        41002,
    )


async def test_with_nothing_on_1984_the_cameras_get_this_integration_s_server(
    hass, own, caplog
):
    caplog.set_level(logging.INFO)
    with _port_1984(False):
        target = await gt.resolve_go2rtc_target(hass)
        again = await gt.resolve_go2rtc_target(hass)
    assert _is_own(target) and again is target
    assert target.answered is True
    # Home Assistant's go2rtc pulls from it; it never reads its stream list.
    assert target.ha_reads is False
    assert target.rtsp_url("aidot_x") == "rtsp://127.0.0.1:41002/aidot_x"
    # Its API asks for a password: a client of the target is built with the
    # address that has it, which the target does not show.
    assert target.client().base_url == _API
    assert target.client_url == own.query_url
    assert "password" not in repr(target)
    assert gs.is_target(hass)
    # And nothing off this host reaches it: what must not be open to the
    # network (the source that takes a microphone) may go on it.
    assert target.private
    assert own.start.await_count == 1  # cached for a minute, as any target
    assert f"publishing to the managed server at {_API}" in caplog.text


async def test_it_is_not_started_while_home_assistant_is_still_starting(hass, own):
    """An add-on may simply not be up yet; that None is not cached either."""
    hass.set_state(CoreState.starting)
    with _port_1984(False):
        assert await gt.resolve_go2rtc_target(hass) is None
    own.start.assert_not_awaited()
    hass.set_state(CoreState.running)
    with _port_1984(False):
        assert _is_own(await gt.resolve_go2rtc_target(hass))


async def test_a_go2rtc_on_1984_comes_first_and_ours_is_not_started(hass, own):
    with _port_1984(True):
        target = await gt.resolve_go2rtc_target(hass)
    assert target.kind == "addon" and not target.private
    own.start.assert_not_awaited()
    assert await gs.async_other_seen(hass) is True


async def test_an_explicit_url_comes_first_and_ours_is_not_started(
    hass, own, monkeypatch
):
    monkeypatch.setenv("AIDOT_GO2RTC_API", "http://198.51.100.5:1984")
    monkeypatch.setenv(gs.ENV, "1")
    target = await gt.resolve_go2rtc_target(hass)
    assert target.kind == "explicit"
    own.start.assert_not_awaited()


async def test_an_install_that_had_a_go2rtc_on_1984_waits_for_it(
    hass, own, monkeypatch, caplog
):
    """Seen in an earlier run, not answering now: slow to start, most likely.
    Ours is not started until the wait is over, then the old one is forgotten
    so the next restart does not wait again."""
    caplog.set_level(logging.INFO)
    await gs.async_note_other_seen(hass, True)
    clock = [1000.0]
    monkeypatch.setattr(gt.time, "monotonic", lambda: clock[0])
    with _port_1984(False):
        assert await gt.resolve_go2rtc_target(hass) is None
        clock[0] += gt._OTHER_GRACE_S - 1
        assert await gt.resolve_go2rtc_target(hass) is None
        own.start.assert_not_awaited()
        clock[0] += gt._TTL_S + 1
        target = await gt.resolve_go2rtc_target(hass)
    assert _is_own(target)
    assert "has not answered" in caplog.text
    assert await gs.async_other_seen(hass) is False


async def test_an_install_nothing_is_known_about_waits_a_little_once(
    hass, own, monkeypatch, caplog
):
    """The first start of a version that remembers whether 1984 answered.

    An install with an add-on that is slow to come up must not be moved to
    this integration's server by the update that introduced it; one with no
    other go2rtc must not wait long, and never again.
    """
    caplog.set_level(logging.INFO)
    hass.data[DOMAIN][gs._SEEN] = None  # nothing known yet
    assert await gs.async_other_seen(hass) is None
    clock = [1000.0]
    monkeypatch.setattr(gt.time, "monotonic", lambda: clock[0])
    with _port_1984(False):
        assert await gt.resolve_go2rtc_target(hass) is None
        own.start.assert_not_awaited()
        clock[0] += gt._FIRST_GRACE_S - 1
        gt.invalidate(hass)
        assert await gt.resolve_go2rtc_target(hass) is None
        own.start.assert_not_awaited()
        clock[0] += 2
        gt.invalidate(hass)
        assert _is_own(await gt.resolve_go2rtc_target(hass))
    assert await gs.async_other_seen(hass) is False
    # Nothing was there to stop answering: that line is for the other case.
    assert "has not answered" not in caplog.text
    assert gt._FIRST_GRACE_S < gt._OTHER_GRACE_S


async def test_an_add_on_coming_up_inside_that_first_wait_is_used(
    hass, own, monkeypatch
):
    hass.data[DOMAIN][gs._SEEN] = None  # nothing known yet
    clock = [1000.0]
    monkeypatch.setattr(gt.time, "monotonic", lambda: clock[0])
    with _port_1984(False):
        assert await gt.resolve_go2rtc_target(hass) is None
    clock[0] += gt._FIRST_GRACE_S - 5
    gt.invalidate(hass)
    with _port_1984(True):
        assert (await gt.resolve_go2rtc_target(hass)).kind == "addon"
    own.start.assert_not_awaited()
    assert await gs.async_other_seen(hass) is True


async def test_the_wait_is_begun_when_home_assistant_has_started_not_at_a_view(
    hass, own, monkeypatch
):
    """Nothing else asks which go2rtc to use until a camera is viewed, and
    the wait would then be the viewer's."""
    hass.data[DOMAIN][gs._SEEN] = None  # nothing known yet
    clock = [1000.0]
    monkeypatch.setattr(gt.time, "monotonic", lambda: clock[0])
    slept = []

    async def _sleep(seconds):
        slept.append(seconds)
        assert gt.waiting_for_other(hass) == gt._FIRST_GRACE_S
        clock[0] += seconds

    assert gt.waiting_for_other(hass) is None
    with _port_1984(False):
        # Only here: it is the one asyncio, and Home Assistant sleeps too.
        with patch.object(gt.asyncio, "sleep", _sleep):
            await gt.async_settle(hass)
        assert slept == [gt._FIRST_GRACE_S + 0.5]
        assert gt.waiting_for_other(hass) is None  # over: ours is the target
        assert _is_own(await gt.resolve_go2rtc_target(hass))
    assert own.start.await_count == 1


async def test_settling_does_not_wait_where_there_is_nothing_to_wait_for(
    hass, own, monkeypatch
):
    no_sleep = patch.object(gt.asyncio, "sleep", AsyncMock(side_effect=AssertionError))
    with _port_1984(False), no_sleep:
        await gt.async_settle(hass)  # known to have no other: ours at once
    assert gs.is_target(hass)
    gt.invalidate(hass)
    with _port_1984(True), no_sleep:
        await gt.async_settle(hass)
    monkeypatch.setenv(gs.ENV, "0")
    hass.data[DOMAIN].clear()
    with _port_1984(False), no_sleep:
        await gt.async_settle(hass)  # switched off: nothing will come


async def test_a_go2rtc_answering_ends_the_wait(hass, own, monkeypatch):
    await gs.async_note_other_seen(hass, True)
    with _port_1984(False):
        assert await gt.resolve_go2rtc_target(hass) is None
    assert gt.waiting_for_other(hass) is not None
    gt.invalidate(hass)
    with _port_1984(True):
        await gt.resolve_go2rtc_target(hass)
    assert gt.waiting_for_other(hass) is None


async def test_running_only_as_the_microphone_s_relay_it_is_not_the_target(hass, own):
    """Started beside a go2rtc on 1984 (camera.py's relay), it exists, and
    the cameras still publish into the one on 1984."""
    await gs.async_get_or_start(hass)
    assert gs.current(hass) is own and not gs.is_target(hass)
    own.start.reset_mock()
    with _port_1984(True):
        assert (await gt.resolve_go2rtc_target(hass)).kind == "addon"
    # And an outage of that one does not hand the cameras to the relay.
    gt.invalidate(hass)
    with _port_1984(False):
        target = await gt.resolve_go2rtc_target(hass)
    assert target.kind == "addon" and target.answered is False
    own.start.assert_not_awaited()


async def test_the_old_one_coming_up_inside_the_wait_is_used(hass, own, monkeypatch):
    await gs.async_note_other_seen(hass, True)
    clock = [1000.0]
    monkeypatch.setattr(gt.time, "monotonic", lambda: clock[0])
    with _port_1984(False):
        assert await gt.resolve_go2rtc_target(hass) is None
    clock[0] += gt._TTL_S + 1
    with _port_1984(True):
        assert (await gt.resolve_go2rtc_target(hass)).kind == "addon"
    own.start.assert_not_awaited()


async def test_once_ours_runs_a_go2rtc_appearing_on_1984_waits_for_a_restart(
    hass, own, caplog
):
    """A running session keeps the server it first published into, so the
    target does not move under it; the next start uses the one on 1984."""
    caplog.set_level(logging.INFO)
    with _port_1984(False):
        assert _is_own(await gt.resolve_go2rtc_target(hass))
    with _port_1984(True):
        for _ in range(3):
            gt.invalidate(hass)
            assert _is_own(await gt.resolve_go2rtc_target(hass))
    said = [r for r in caplog.records if "now answers on 127.0.0.1:1984" in r.message]
    assert len(said) == 1
    assert await gs.async_other_seen(hass) is True


async def test_ours_having_stopped_stays_the_target_marked_unanswered(hass, own):
    """As a go2rtc on 1984 does: an outage, not a change of target. Each
    resolve asks for it to be started again (go2rtc_server paces that)."""
    with _port_1984(False):
        assert (await gt.resolve_go2rtc_target(hass)).answered is True
        own.running = False
        gt.invalidate(hass)
        target = await gt.resolve_go2rtc_target(hass)
    assert target.kind == "managed" and target.answered is False
    assert own.start.await_count == 2


async def test_one_that_never_started_is_no_target(hass, own):
    own.started_once = own.running = False
    with _port_1984(False):
        assert await gt.resolve_go2rtc_target(hass) is None


async def test_no_go2rtc_program_resolves_to_nothing_as_before(hass):
    """Home Assistant Core: conftest's default, no program on the PATH."""
    with _port_1984(False):
        assert await gt.resolve_go2rtc_target(hass) is None


async def test_switched_off_it_is_never_started(hass, own, monkeypatch):
    monkeypatch.setenv(gs.ENV, "0")
    with _port_1984(False):
        assert await gt.resolve_go2rtc_target(hass) is None
    own.start.assert_not_awaited()


async def test_forced_it_is_used_even_beside_a_go2rtc_on_1984(hass, own, monkeypatch):
    monkeypatch.setenv(gs.ENV, "1")
    with _port_1984(True):
        assert _is_own(await gt.resolve_go2rtc_target(hass))


async def test_forced_with_no_program_falls_back_to_1984(hass, monkeypatch):
    monkeypatch.setenv(gs.ENV, "1")
    with _port_1984(True):
        assert (await gt.resolve_go2rtc_target(hass)).kind == "addon"


async def test_a_resolved_own_server_clears_the_no_go2rtc_repair(hass, own):
    gt.note_sdes_no_go2rtc(hass, True)
    with _port_1984(False):
        await gt.resolve_go2rtc_target(hass)
    assert hass.data[DOMAIN][gt._NO_GO2RTC_RAISED] is False
