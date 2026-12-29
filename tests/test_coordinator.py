"""Tests for AidotDeviceManagerCoordinator's token-refresh persistence.

Focused, lightweight unit coverage for token_fresh_cb: it must persist a
JSON-safe view of login_info, not a shallow .copy() of the live dict - see
the docstring on the method itself for why a shallow copy is not enough.
"""

import asyncio
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from aidot_cameras.camera.sd_events import SdEvent

from custom_components.aidot import coordinator as coordinator_module
from custom_components.aidot.coordinator import (
    AidotCameraUpdateCoordinator,
    AidotDeviceManagerCoordinator,
)
from custom_components.aidot.sd_recordings import SdCache


def _make_coordinator() -> AidotDeviceManagerCoordinator:
    """Build a coordinator with token_fresh_cb's dependencies mocked out,
    bypassing DataUpdateCoordinator.__init__ (no real hass lifecycle needed
    to exercise this one method).
    """
    coord = object.__new__(AidotDeviceManagerCoordinator)
    coord.hass = MagicMock()
    coord.config_entry = MagicMock()
    coord.client = MagicMock()
    return coord


def test_token_fresh_cb_persists_the_json_safe_view_not_a_raw_copy():
    # login_info doubles as the account-shared cache for the persistent-MQTT
    # connection and its guarding asyncio.Lock - a plain .copy() is shallow,
    # so the same live Lock would end up in config_entry.data, which HA later
    # serializes to JSON when persisting config entries to disk. Must use
    # serializable_login_info() instead.
    coord = _make_coordinator()
    coord.client.serializable_login_info.return_value = {"access_token": "abc"}
    coord.token_fresh_cb()
    coord.client.serializable_login_info.assert_called_once()
    coord.hass.config_entries.async_update_entry.assert_called_once_with(
        coord.config_entry, data={"access_token": "abc"}
    )


def test_token_fresh_cb_does_not_touch_login_info_directly():
    # Regression guard for the original bug: login_info.copy() must not be
    # what gets persisted.
    coord = _make_coordinator()
    coord.client.serializable_login_info.return_value = {"access_token": "abc"}
    coord.token_fresh_cb()
    coord.client.login_info.copy.assert_not_called()


class _FakeList:
    """What async_get_sd_recordings returns: records, an optional map, a window."""

    def __init__(
        self,
        records=(),
        hours=None,
        answered=True,
        complete=True,
        continuous_answered=False,
    ):
        self.records = list(records)
        self.hours = hours
        self.answered = answered
        self.complete = complete
        self.continuous_answered = continuous_answered
        self.start_ts = 0.0
        self.end_ts = 0.0


class _FakeClient:
    # A session is already up. The piggyback waits on this flag before it
    # lists, so a fake without it silently skips the wait and the tests below
    # would prove nothing about the code they exercise; a fake that sets it
    # False would make every one of them sit out the full window. Class-level
    # so a subclass can replace it with a property.
    has_live_session = True

    def __init__(self, result=None):
        self._result = result
        self.calls = 0
        self.asked = []
        self.device_id = "dev1"
        self.status = SimpleNamespace(online=True)

    @property
    def cloud_reports_offline(self):
        return not self.status.online

    async def async_get_sd_recordings(self, **kwargs):
        self.calls += 1
        self.asked.append(kwargs)
        return self._result


def _coord(result=None) -> AidotCameraUpdateCoordinator:
    """A camera coordinator with only the SD-cache state initialised.

    __new__ rather than __init__: the constructor needs hass, a config entry
    and the device manager, and none of the behaviour under test touches any of
    them. Building the real thing here would test Home Assistant's plumbing
    instead of this cache's rules.
    """
    import asyncio

    coord = AidotCameraUpdateCoordinator.__new__(AidotCameraUpdateCoordinator)
    coord.device_client = _FakeClient(result)
    coord.sd_cache = None
    coord._sd_opener = None
    coord._sd_lock = asyncio.Lock()
    coord.media_slot_owner = None
    return coord


def test_background_work_is_bound_to_the_entry_and_falls_back_to_hass():
    coord = _coord()
    entry_spawn = MagicMock(return_value="entry task")
    coord.hass = SimpleNamespace(async_create_background_task=MagicMock())
    coord.config_entry = SimpleNamespace(async_create_background_task=entry_spawn)
    assert coord.spawn_entry_task("coro", "n") == "entry task"
    entry_spawn.assert_called_once_with(coord.hass, "coro", "n")
    coord.config_entry = None
    coord.hass.async_create_background_task.return_value = "hass task"
    with patch.object(coordinator_module._LOGGER, "warning") as warning:
        assert coord.spawn_entry_task("coro", "n") == "hass task"
        coord.spawn_entry_task("coro", "m")
    coord.hass.async_create_background_task.assert_any_call("coro", "n")
    # Said once per coordinator, not on every spawn.
    warning.assert_called_once()


async def test_listing_stores_a_cache_with_a_timestamp():
    coord = _coord(_FakeList(records=[1, 2]))
    assert await coord.async_list_sd_recordings() is True
    assert coord.sd_cache.records == [1, 2]
    assert coord.sd_cache.fetched_at > 0


async def test_no_session_leaves_the_cache_alone():
    # None means "could not ask". Writing an empty cache here would turn a
    # missing session into a claim that the card is empty, and the next browse
    # would show that claim for fifteen minutes.
    coord = _coord(None)
    assert await coord.async_list_sd_recordings() is False
    assert coord.sd_cache is None


async def test_a_piggyback_does_not_re_ask_a_fresh_cache():
    coord = _coord(_FakeList())
    coord.sd_cache = SdCache(fetched_at=time.time())
    await coord.async_piggyback_sd_refresh()
    assert coord.device_client.calls == 0


async def test_a_piggyback_re_asks_a_stale_cache():
    coord = _coord(_FakeList())
    coord.sd_cache = SdCache(fetched_at=time.time() - 10_000)
    await coord.async_piggyback_sd_refresh()
    assert coord.device_client.calls == 1


async def test_a_piggyback_never_opens_a_session():
    # The property the whole cost model rests on: a listing that rides an
    # existing session is nearly free, and one that opens its own is 15-70 s
    # and wakes the camera.
    opened = []
    coord = _coord(None)

    async def _open():
        opened.append(1)

    coord.register_session_opener(_open)
    await coord.async_piggyback_sd_refresh()
    assert opened == []


async def test_the_button_path_opens_a_session_first():
    opened = []
    coord = _coord(_FakeList())

    async def _open():
        opened.append(1)

    coord.register_session_opener(_open)
    assert await coord.async_list_sd_recordings(open_session=True) is True
    assert opened == [1] and coord.device_client.calls == 1


def _event(minute, continuous=False):
    return SdEvent(2026, 8, 11, 7, minute, 0, 0, 1, 0, continuous=continuous)


async def _press(coord):
    async def _open():
        return True

    coord.register_session_opener(_open)
    assert await coord.async_list_sd_recordings(open_session=True) is True
    return [r.minute for r in coord.sd_cache.records]


async def test_the_button_asks_for_both_kinds_in_one_listing():
    both = [_event(30), _event(0, True), _event(1, True)]
    coord = _coord(_FakeList(both, continuous_answered=True))
    assert await _press(coord) == [30, 0, 1]
    assert coord.device_client.asked == [
        {"days": 7, "continuous": True, "continuous_days": 1}
    ]
    # A listing that rides a view does not ask, and keeps the ones there are.
    coord.device_client._result = _FakeList([_event(31)])
    assert await coord.async_list_sd_recordings() is True
    assert coord.device_client.asked[1:] == [{"days": 7}]
    assert [r.minute for r in coord.sd_cache.records] == [31, 0, 1]


@pytest.mark.parametrize("complete", [True, False])
async def test_a_round_the_clock_list_not_answered_keeps_the_one_held(complete):
    """The events came, the second list did not: nothing was said about it."""
    coord = _coord(_FakeList([_event(30), _event(0, True)], continuous_answered=True))
    await _press(coord)
    coord.device_client._result = _FakeList([_event(31)], complete=complete)
    assert await _press(coord) == [31, 0]
    assert coord.sd_cache.complete is complete


async def test_a_list_over_a_view_says_that_it_did_not_ask_round_the_clock():
    coord = _coord(_FakeList([]))
    assert await coord.async_list_sd_recordings() is True
    assert coord.sd_cache.continuous_listed is False
    coord.device_client._result = _FakeList([], continuous_answered=True)
    await _press(coord)
    assert coord.sd_cache.continuous_listed is True


async def test_an_answer_of_none_round_the_clock_empties_the_list():
    coord = _coord(_FakeList([_event(30), _event(0, True)], continuous_answered=True))
    await _press(coord)
    coord.device_client._result = _FakeList([_event(30)], continuous_answered=True)
    assert await _press(coord) == [30]


async def test_a_list_cut_short_is_not_shown_as_whole():
    cut = [_event(30), _event(0, True)]
    coord = _coord(_FakeList(cut, complete=False, continuous_answered=True))
    await _press(coord)
    assert coord.sd_cache.complete is False


async def test_thumbnails_are_asked_for_events_alone():
    coord = _coord(_FakeList([_event(30), _event(0, True)], continuous_answered=True))
    asked = []

    async def _thumbnails(_dc, records, **_):
        asked.extend(r.minute for r in records)
        return {}

    coord._async_sd_thumbnails = _thumbnails
    await _press(coord)
    assert asked == [30]


async def test_repeated_silence_never_latches_anything_off():
    # Silence is not evidence about the model: it looks the same for a dead
    # channel, a missing session and an empty slot. Latching "unsupported" off
    # it would tell a user their camera cannot do something it can, and would
    # stay latched after they insert a card.
    coord = _coord(None)
    for _ in range(5):
        assert await coord.async_list_sd_recordings() is False
    coord.device_client = _FakeClient(_FakeList(records=[1]))
    assert await coord.async_list_sd_recordings() is True
    assert coord.sd_cache.records == [1]


class _LateSessionClient(_FakeClient):
    """A client whose session does not exist when the opener returns.

    This is what the library does: starting the keepalive schedules the
    handshake and returns at once, and the session it will hold is assigned
    inside that background loop 15-70 s later. Until then a listing answers
    None, because there is nothing to ask through. The fake in the tests above
    answers regardless of session, which is precisely why they could not see a
    listing taken too early.
    """

    def __init__(self, result=None):
        super().__init__(result)
        self.session = False

    @property
    def has_live_session(self) -> bool:
        return self.session

    async def async_get_sd_recordings(self, **kwargs):
        self.calls += 1
        if not self.session:
            return None
        return self._result


async def test_the_button_waits_for_the_session_it_opened(monkeypatch):
    # The press is the only path allowed to spend a camera wake. Listing at the
    # instant the opener returns spends the wake and lists nothing, and the
    # browser then tells the user to press the button they just pressed.
    monkeypatch.setattr(coordinator_module, "SD_SESSION_POLL_S", 0.01)
    monkeypatch.setattr(coordinator_module, "SD_SESSION_WAIT_S", 5.0)
    coord = _coord()
    client = _LateSessionClient(_FakeList(records=[1]))
    coord.device_client = client
    handshakes = []

    async def _open():
        async def _handshake():
            await asyncio.sleep(0.05)
            client.session = True

        handshakes.append(asyncio.ensure_future(_handshake()))

    coord.register_session_opener(_open)
    assert await coord.async_list_sd_recordings(open_session=True) is True
    assert coord.sd_cache.records == [1]
    await asyncio.gather(*handshakes)


async def test_an_opener_that_opened_nothing_does_not_wait(monkeypatch):
    # An opener can know up front that it opened nothing - an SDES battery
    # camera with no usable go2rtc, say. Reporting that with an explicit
    # False lets the button return at once instead of waiting out the full
    # session-wait window (75 s in production) for a session that will never
    # arrive. None (an older opener's implicit return) must keep waiting -
    # see test_the_button_waits_for_the_session_it_opened above.
    monkeypatch.setattr(coordinator_module, "SD_SESSION_POLL_S", 0.01)
    monkeypatch.setattr(coordinator_module, "SD_SESSION_WAIT_S", 30.0)
    coord = _coord()
    coord.device_client = _LateSessionClient(_FakeList(records=[1]))

    async def _open():
        return False

    coord.register_session_opener(_open)
    started = time.monotonic()
    assert await coord.async_list_sd_recordings(open_session=True) is False
    assert time.monotonic() - started < 1.0
    assert coord.sd_cache is None


async def test_a_session_that_never_arrives_writes_nothing(monkeypatch):
    # Giving up is a result, not a hang: the cache stays untouched rather than
    # recording an empty card the camera never reported.
    monkeypatch.setattr(coordinator_module, "SD_SESSION_POLL_S", 0.01)
    monkeypatch.setattr(coordinator_module, "SD_SESSION_WAIT_S", 0.05)
    coord = _coord()
    coord.device_client = _LateSessionClient(_FakeList(records=[1]))

    async def _open():
        pass

    coord.register_session_opener(_open)
    assert await coord.async_list_sd_recordings(open_session=True) is False
    assert coord.sd_cache is None


async def test_a_listing_that_opened_nothing_does_not_wait_inside_the_lock(monkeypatch):
    # This wait belongs to the path that asked for the session, and it runs
    # while holding the lock. A listing that opened nothing has no open to wait
    # on, so it must answer at once rather than hold the lock - and a pressed
    # button behind it - for a minute. The piggyback's own wait is a separate
    # thing and happens before the lock is taken (see the tests below).
    monkeypatch.setattr(coordinator_module, "SD_SESSION_POLL_S", 0.01)
    monkeypatch.setattr(coordinator_module, "SD_SESSION_WAIT_S", 30.0)
    coord = _coord(None)
    started = time.monotonic()
    assert await coord.async_list_sd_recordings() is False
    assert time.monotonic() - started < 1.0
    assert coord.device_client.calls == 1


async def test_a_piggyback_gives_up_when_no_session_ever_arrives(monkeypatch):
    # Waiting is not the same as opening. Nobody opened a session here, so the
    # piggyback must run out its window and list nothing - and, crucially, send
    # nothing at all on the way: a listing IS the request, so a piggyback that
    # polled by asking would spend the requests it is waiting to be able to
    # spend cheaply.
    monkeypatch.setattr(coordinator_module, "SD_SESSION_POLL_S", 0.01)
    monkeypatch.setattr(coordinator_module, "SD_SESSION_WAIT_S", 0.05)
    coord = _coord()
    coord.device_client = _LateSessionClient(_FakeList(records=[1]))
    await coord.async_piggyback_sd_refresh()
    assert coord.sd_cache is None
    assert coord.device_client.calls == 0


async def test_a_piggyback_lists_once_when_the_session_lands_late(monkeypatch):
    # The defect this whole change exists for. The piggyback is started the
    # instant the keepalive returns, and the keepalive returns before the
    # handshake it scheduled has produced a session - 8 s later on DTLS, up to
    # 70 s on a cold SDES camera. Listing at that instant asks with no session,
    # gets "could not ask", and leaves every card reading "Not listed yet"
    # however many times a session opens.
    monkeypatch.setattr(coordinator_module, "SD_SESSION_POLL_S", 0.01)
    monkeypatch.setattr(coordinator_module, "SD_SESSION_WAIT_S", 5.0)
    coord = _coord()
    client = _LateSessionClient(_FakeList(records=[1]))
    coord.device_client = client

    async def _handshake():
        await asyncio.sleep(0.05)
        client.session = True

    handshake = asyncio.ensure_future(_handshake())
    await coord.async_piggyback_sd_refresh()
    await handshake
    assert coord.sd_cache is not None and coord.sd_cache.records == [1]
    # Once the session is there the listing is one round trip, not a poll.
    assert client.calls == 1


async def test_a_piggyback_stops_waiting_on_a_camera_the_cloud_calls_offline(
    monkeypatch,
):
    # An offline camera is not going to hand anyone a session, so there is
    # nothing to wait for and no reason to keep a task alive for a minute.
    monkeypatch.setattr(coordinator_module, "SD_SESSION_POLL_S", 0.01)
    monkeypatch.setattr(coordinator_module, "SD_SESSION_WAIT_S", 30.0)
    coord = _coord()
    coord.device_client = _LateSessionClient(_FakeList(records=[1]))
    coord.device_client.status = SimpleNamespace(online=False)
    started = time.monotonic()
    await coord.async_piggyback_sd_refresh()
    assert time.monotonic() - started < 1.0
    assert coord.sd_cache is None


async def test_an_offline_camera_does_not_hold_the_lock_for_the_full_wait(monkeypatch):
    # A camera the cloud says is offline will not hand anyone a session, and
    # waiting out the window for it holds both this lock and a pressed button.
    monkeypatch.setattr(coordinator_module, "SD_SESSION_POLL_S", 0.01)
    monkeypatch.setattr(coordinator_module, "SD_SESSION_WAIT_S", 30.0)
    coord = _coord()
    coord.device_client = _LateSessionClient(_FakeList(records=[1]))
    coord.device_client.status = SimpleNamespace(online=False)

    async def _open():
        pass

    coord.register_session_opener(_open)
    started = time.monotonic()
    assert await coord.async_list_sd_recordings(open_session=True) is False
    assert time.monotonic() - started < 1.0


async def test_a_press_does_not_list_the_card_twice():
    # The real opener backgrounds a piggyback refresh as soon as the keepalive
    # is running, so every press schedules one while the press still holds the
    # lock. The lock serialises those two listings; only re-deciding staleness
    # inside it stops the second from being sent at all - two more AVIO
    # requests, up to 16 s of timeouts, to re-fetch what was just written.
    coord = _coord(_FakeList(records=[1]))
    piggybacks = []

    async def _open():
        piggybacks.append(asyncio.ensure_future(coord.async_piggyback_sd_refresh()))
        # Home Assistant starts tasks eagerly, so the piggyback's staleness
        # check really does run before the opener returns.
        await asyncio.sleep(0)

    coord.register_session_opener(_open)
    assert await coord.async_list_sd_recordings(open_session=True) is True
    await asyncio.gather(*piggybacks)
    assert coord.device_client.calls == 1


async def test_a_map_with_no_records_reads_as_nothing_recorded():
    # The occupancy map names no recording to play; the app only marks days on
    # a calendar with it. A camera that answers the map and lists nothing is
    # shown the same note as an empty card, not hour rows.
    from custom_components.aidot.sd_recordings import sd_empty_message

    coord = _coord(_FakeList(records=[], hours=b"\x01" * 24, answered=True))
    assert await coord.async_list_sd_recordings() is True
    assert coord.sd_cache.records == []
    assert "nothing recorded" in sd_empty_message(coord.sd_cache)


async def test_a_listing_does_not_push_entity_state():
    # The camera coordinator's listeners are entity state writes driven by
    # device data. A background listing has no new device data behind it, so
    # firing them would write state for every camera entity for nothing.
    coord = _coord(_FakeList())
    fired = []
    coord.async_update_listeners = lambda: fired.append(1)
    await coord.async_list_sd_recordings()
    assert fired == []


async def test_an_unbind_notice_refreshes_the_device_list(hass):
    """The cloud's devUnbindNotif for a camera triggers the manager refresh
    that removes it, instead of waiting for the next poll."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from custom_components.aidot.coordinator import AidotCameraUpdateCoordinator

    manager = SimpleNamespace(async_request_refresh=AsyncMock())
    coord = AidotCameraUpdateCoordinator.__new__(AidotCameraUpdateCoordinator)
    coord.hass = hass
    coord._manager = manager
    coord.device_client = SimpleNamespace(device_id="dev1")
    coord._on_device_unbound()
    await hass.async_block_till_done()
    manager.async_request_refresh.assert_awaited_once()


async def test_setup_watches_for_the_unbind_notice(hass):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from custom_components.aidot.coordinator import AidotCameraUpdateCoordinator

    coord = AidotCameraUpdateCoordinator.__new__(AidotCameraUpdateCoordinator)
    coord.hass = hass
    coord.device_client = SimpleNamespace(
        device_id="dev1",
        async_start_motion_polling=AsyncMock(),
        async_watch_unbind=AsyncMock(return_value=True),
    )
    coord._handle_motion_event = lambda e: None
    await coord._async_setup()
    coord.device_client.async_watch_unbind.assert_awaited_once_with(
        coord._on_device_unbound
    )


def test_token_fresh_cb_keeps_stored_keys_the_fresh_login_lacks():
    # A headless re-login rebuilds login_info from the login reply, which has
    # no country_code. Writing it over the entry's data dropped that key.
    coord = _make_coordinator()
    coord.config_entry.data = {
        "id": "user-1",
        "country_code": "US",
        "username": "user@example.com",
        "accessToken": "old-access",
        "refreshToken": "old-refresh",
        # Runtime-only: must not be carried over from what was stored.
        "mqttPassword": "stale",
    }
    coord.client.serializable_login_info.return_value = {
        "id": "user-1",
        "username": "user@example.com",
        "accessToken": "new-access",
        "refreshToken": "new-refresh",
    }
    coord.token_fresh_cb()
    coord.hass.config_entries.async_update_entry.assert_called_once_with(
        coord.config_entry,
        data={
            "id": "user-1",
            "country_code": "US",
            "username": "user@example.com",
            "accessToken": "new-access",
            "refreshToken": "new-refresh",
        },
    )


async def test_reauth_after_a_headless_relogin_does_not_lose_the_country(hass):
    # The reauth form reads the stored country_code. After a token refresh
    # that came from a full re-login it used to raise KeyError.
    from unittest.mock import AsyncMock

    from homeassistant.data_entry_flow import FlowResultType
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(
        domain="aidot",
        unique_id="user-1",
        data={
            "id": "user-1",
            "username": "user@example.com",
            "password": "pw",
            "country_code": "GB",
            "accessToken": "old-access",
        },
    )
    entry.add_to_hass(hass)
    coord = object.__new__(AidotDeviceManagerCoordinator)
    coord.hass = hass
    coord.config_entry = entry
    coord.client = MagicMock()
    coord.client.serializable_login_info.return_value = {
        "id": "user-1",
        "username": "user@example.com",
        "password": "pw",
        "region": "eu",
        "country": "United Kingdom",
        "accessToken": "new-access",
    }
    coord.token_fresh_cb()
    assert entry.data["country_code"] == "GB"
    assert entry.data["accessToken"] == "new-access"

    result = await entry.start_reauth_flow(hass)
    login = AsyncMock()
    login.async_post_login = AsyncMock(return_value={"id": "user-1"})
    with (
        patch(
            "custom_components.aidot.config_flow.AidotClient", return_value=login
        ) as client_cls,
        patch(
            "custom_components.aidot.async_setup_entry", return_value=True
        ) as setup_entry,
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"password": "new-pw"}
        )
        # A successful reauth reloads the entry in the background. Let that
        # reload finish while setup is still patched: left running, it ran
        # the real setup after the patch was gone and was cancelled at
        # teardown, leaving a lingering Store write (flaky on HA current).
        await hass.async_block_till_done()
    assert setup_entry.call_count == 1
    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert client_cls.call_args.kwargs["country_code"] == "GB"


async def test_a_camera_that_leaves_the_account_stops_polling(hass):
    # Its coordinator was dropped from the dict but never shut down. A
    # listener hooked on it for the entry's lifetime kept its refresh
    # scheduled, so it went on polling a camera that was gone every five
    # minutes and logging UpdateFailed.
    from datetime import timedelta
    from unittest.mock import AsyncMock

    from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import (
        MockConfigEntry,
        async_fire_time_changed,
    )

    entry = MockConfigEntry(domain="aidot")
    entry.add_to_hass(hass)
    polls = []

    async def _poll():
        polls.append(1)

    class _Camera(DataUpdateCoordinator):
        def cancel_camera_extras(self):
            pass

    cam = _Camera(
        hass,
        coordinator_module._LOGGER,
        config_entry=entry,
        name="cam",
        update_interval=timedelta(minutes=5),
        update_method=_poll,
    )
    cam.device_client = MagicMock()
    for name in (
        "async_stop_streaming",
        "async_stop_motion_polling",
        "async_stop_watching_unbind",
        "async_stop_watching_events",
    ):
        setattr(cam.device_client, name, AsyncMock())
    cam.device_client.info.dev_id = "cam1"
    cam.async_add_listener(lambda: None)  # what the entry-long hook does
    await cam.async_refresh()
    assert polls == [1]

    mgr = object.__new__(AidotDeviceManagerCoordinator)
    mgr.hass = hass
    mgr.config_entry = entry
    mgr.device_coordinators = {}
    mgr.camera_coordinators = {"cam1": cam}
    mgr._sync_coordinators(mgr.camera_coordinators, {}, is_camera=True)
    await hass.async_block_till_done()

    assert mgr.camera_coordinators == {}
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=20))
    await hass.async_block_till_done()
    assert polls == [1]


def test_a_light_that_leaves_the_account_is_shut_down_too():
    coord = object.__new__(AidotDeviceManagerCoordinator)
    coord.hass = MagicMock()
    coord.config_entry = MagicMock()
    coord._purge_deleted_entries = MagicMock()
    gone = MagicMock()
    coords = {"bulb1": gone}
    with patch("custom_components.aidot.lan_issue.note_light_off_subnet"):
        coord._sync_coordinators(coords, {}, is_camera=False)
    assert coords == {}
    gone.async_shutdown.assert_called_once_with()
    spawned = [
        c.args[1]
        for c in coord.config_entry.async_create_background_task.call_args_list
    ]
    assert gone.async_shutdown.return_value in spawned
