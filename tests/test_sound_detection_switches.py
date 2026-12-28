"""Sound-detection switches, and the coordinator refresh behind them.

Two behaviours matter more than the plumbing: a camera that has not answered
must read as unknown rather than off, and a user on an older library (which has
no such methods) must not have their cameras broken by a feature they lack.
"""

import asyncio

import pytest

from custom_components.aidot.coordinator import AidotCameraUpdateCoordinator
from custom_components.aidot.switch import AidotSoundDetectionSwitch


class _Client:
    def __init__(self, sound=None, battery=False, set_result=True):
        self.device_id = "dev1"
        self.is_battery_camera = battery
        self._sound = sound
        self._set_result = set_result
        self.set_calls = []
        self.calls = []
        self.async_get_sound_detection = self._get_sound
        self.async_get_wifi_info = self._none
        self.async_get_sd_card_info = self._none
        self.async_get_detection_types = self._none
        self.async_get_auto_alarm = self._none
        self.async_set_sound_detection = self._set_sound

    async def _get_sound(self):
        self.calls.append("sound")
        return self._sound

    async def _none(self):
        self.calls.append("other")
        return

    async def _set_sound(self, key, on):
        self.set_calls.append((key, on))
        return self._set_result


#: Where "sound" sits in the rotation. These tests are about the sound fetch,
#: not about which key a fresh start asks for first (see TestTheRotationOrder),
#: so they start the rotation there.
_SOUND_AT = AidotCameraUpdateCoordinator._EXTRAS_KEYS.index("sound")


def _coord(client):
    c = AidotCameraUpdateCoordinator.__new__(AidotCameraUpdateCoordinator)
    c.device_client = client
    c._extras_index = _SOUND_AT
    # The real DataUpdateCoordinator sets this up; give the stub enough that
    # async_update_listeners() actually runs. It used to be swallowed by a
    # try/except AttributeError in production, which also hid anything the
    # listener callbacks themselves raised.
    c._listeners = {}
    return c


class TestTheRefresh:
    def test_it_stores_what_the_camera_reports(self):
        c = _coord(_Client({"glass_Break": True}))
        asyncio.run(c._async_fetch_one_extra())
        assert c.camera_extras["sound"] == {"glass_Break": True}

    def test_a_silent_camera_does_not_blank_a_good_value(self):
        client = _Client({"glass_Break": True})
        c = _coord(client)
        asyncio.run(c._async_fetch_one_extra())
        client._sound = None
        c._extras_index = _SOUND_AT  # ask for "sound" again
        asyncio.run(c._async_fetch_one_extra())
        assert c.camera_extras["sound"] == {"glass_Break": True}

    def test_battery_cameras_are_never_asked(self):
        """They are asleep; the request only holds a socket open for nothing."""
        client = _Client({"glass_Break": True}, battery=True)
        c = _coord(client)
        c._schedule_camera_extras()
        assert getattr(c, "_extras_task", None) is None
        asyncio.run(c.async_refresh_camera_extras())
        assert getattr(c, "camera_extras", {}) == {}

    def test_one_poll_fetches_one_action_not_three(self):
        """Three inline round trips at 8s each is what stalled the poll before;
        the rotation is what keeps a cycle cheap."""
        client = _Client({"glass_Break": True})
        c = _coord(client)
        asyncio.run(c._async_fetch_one_extra())
        assert client.calls == ["sound"]

    def test_it_rotates_through_the_actions(self):
        client = _Client({"glass_Break": True})
        c = _coord(client)
        for _ in range(3):
            asyncio.run(c._async_fetch_one_extra())
        keys = AidotCameraUpdateCoordinator._EXTRAS_KEYS
        assert c._extras_index == (_SOUND_AT + 2) % len(keys) + 1


class _AnsweringClient:
    """A mains camera that answers every extra, and records the order asked."""

    device_id = "dev1"
    is_battery_camera = False

    def __init__(self):
        self.asked = []
        for key, name in AidotCameraUpdateCoordinator._EXTRAS_GETTERS.items():
            setattr(self, name, self._getter(key))

    def _getter(self, key):
        async def get():
            self.asked.append(key)
            return {"humanDetect": True} if key == "detect" else {}

        return get


class TestTheRotationOrder:
    """A fresh start fills one key per poll, so the order is a waiting time.

    "detect" gates the detection switches and the per-kind "detected" binary
    sensors. Fourth in the rotation, those appeared a quarter of an hour after
    every restart; first, they are there after the first poll.
    """

    def _fresh(self):
        client = _AnsweringClient()
        c = AidotCameraUpdateCoordinator.__new__(AidotCameraUpdateCoordinator)
        c.device_client = client
        c._listeners = {}
        return c, client

    def test_the_first_poll_after_a_start_asks_for_the_detection_types(self):
        c, client = self._fresh()
        asyncio.run(c._async_fetch_one_extra())
        assert client.asked == ["detect"]
        assert c.camera_extras == {"detect": {"humanDetect": True}}

    def test_the_kind_sensors_have_their_answer_after_that_one_poll(self):
        from custom_components.aidot.binary_sensor import kind_sensor_keys

        c, _ = self._fresh()
        c.camera_extras = {}
        assert kind_sensor_keys(c) == []
        asyncio.run(c._async_fetch_one_extra())
        assert kind_sensor_keys(c) == ["humanDetect"]

    def test_moving_it_first_adds_no_request(self):
        """Still one key per poll, and each key once per turn of the rotation."""
        c, client = self._fresh()
        keys = AidotCameraUpdateCoordinator._EXTRAS_KEYS
        for _ in keys:
            asyncio.run(c._async_fetch_one_extra())
        assert client.asked == list(keys)

    def test_a_lost_first_ask_is_made_once_more(self):
        """The first ask races the connection being opened; without a second
        chance its key waits a whole turn of the rotation."""
        c, client = self._fresh()
        answers = iter([None, {"humanDetect": True}])

        async def detect():
            client.asked.append("detect")
            return next(answers)

        client.async_get_detection_types = detect
        asyncio.run(c._async_fetch_one_extra())
        assert "detect" not in c._extras_tried  # still at the fill cadence
        asyncio.run(c._async_fetch_one_extra())
        asyncio.run(c._async_fetch_one_extra())
        assert client.asked == ["detect", "detect", "sound"]
        assert c.camera_extras["detect"] == {"humanDetect": True}

    def test_a_camera_that_never_answers_gets_one_extra_ask_not_more(self):
        c, client = self._fresh()

        async def silent():
            client.asked.append("detect")

        client.async_get_detection_types = silent
        for _ in range(3):
            asyncio.run(c._async_fetch_one_extra())
        assert client.asked == ["detect", "detect", "sound"]
        assert "detect" in c._extras_tried

    def test_a_battery_camera_is_still_never_asked(self):
        c, client = self._fresh()
        client.is_battery_camera = True
        c._schedule_camera_extras()
        asyncio.run(c.async_refresh_camera_extras())
        assert client.asked == []


class TestTheSwitch:
    def _switch(self, extras):
        c = _coord(_Client({"glass_Break": True}))
        c.camera_extras = extras
        sw = AidotSoundDetectionSwitch.__new__(AidotSoundDetectionSwitch)
        sw.coordinator = c
        sw._key = "glass_Break"
        return sw

    def test_it_reads_the_cached_flag(self):
        assert self._switch({"sound": {"glass_Break": True}}).is_on is True

    def test_unknown_when_the_camera_has_not_answered(self):
        """Not False - the camera never said it was off."""
        assert self._switch({}).is_on is None


class TestTheFillCadence:
    """One action is fetched per window. With only the slow cadence, a fresh
    start would take an hour and a half to show a full set of entities."""

    def _coord_with_hass(self, extras):
        c = _coord(_Client({"glass_Break": True}))
        c.camera_extras = dict(extras)
        c._extras_due = 0.0
        c._extras_task = None

        class _Hass:
            def async_create_background_task(self, coro, name=None):
                coro.close()
                return object()

        c.hass = _Hass()
        return c

    def test_an_incomplete_set_is_filled_quickly(self):
        import time as _t
        from custom_components.aidot.coordinator import EXTRAS_FILL_SECONDS

        c = self._coord_with_hass({"sound": {"x": True}})
        c._schedule_camera_extras()
        assert c._extras_due - _t.monotonic() <= EXTRAS_FILL_SECONDS + 1

    def test_a_complete_set_settles_to_the_slow_cadence(self):
        import time as _t
        from custom_components.aidot.coordinator import (
            AidotCameraUpdateCoordinator,
            EXTRAS_REFRESH_SECONDS,
        )

        # Built from the coordinator's own key tuple, not a hard-coded list:
        # this used to name the three keys of the day and started failing the
        # moment a fourth was added, which says nothing about the cadence.
        complete = {k: {} for k in AidotCameraUpdateCoordinator._EXTRAS_KEYS}
        c = self._coord_with_hass(complete)
        c._schedule_camera_extras()
        assert c._extras_due - _t.monotonic() > EXTRAS_REFRESH_SECONDS - 60


class TestTheInFlightSlot:
    """The slot must survive a fetch that finishes without ever suspending.

    Home Assistant eager-starts background tasks, so such a fetch runs its whole
    body -- and its `finally` -- inside `async_create_background_task`. When the
    slot was the task handle itself, that `finally` cleared it and the finished
    Task was assigned back over it, so the guard stayed occupied forever and no
    camera ever fetched an extra again.
    """

    def _coord_with_eager_hass(self, client):
        c = _coord(client)
        c.camera_extras = {}
        c._extras_due = 0.0
        c._extras_index = _SOUND_AT
        c._extras_task = None
        c._extras_inflight = False
        # The first set is behind it: one fetch per task from here on. The
        # task that fetches the first set pauses between keys.
        c._extras_tried = set(c._EXTRAS_KEYS)

        class _Hass:
            def __init__(self):
                self.created = 0

            def async_create_background_task(self, coro, name=None):
                # Mirror HA's eager start: the body runs synchronously here, up
                # to its first suspension. The old stub called coro.close(),
                # which is exactly why this defect was invisible to the suite.
                self.created += 1
                # loop= is required with eager_start: without it the Task
                # constructor raises, the schedule aborts before the fetch ever
                # runs, and these tests pass without exercising anything.
                return asyncio.Task(
                    coro, loop=asyncio.get_running_loop(), eager_start=True
                )

        c.hass = _Hass()
        return c

    def test_a_fetch_that_never_suspends_leaves_the_slot_free(self):
        async def go():
            # The getters return at once, so the fetch never suspends.
            c = self._coord_with_eager_hass(_Client())
            c._schedule_camera_extras()
            assert c._extras_inflight is False, (
                "slot still claimed after a finished fetch"
            )
            assert c._extras_task is None, "a finished task was kept as the handle"
            return c

        asyncio.run(go())

    def test_a_later_poll_can_still_schedule(self):
        """The failure users would see: extras stop updating, permanently."""

        async def go():
            c = self._coord_with_eager_hass(_Client())
            c._schedule_camera_extras()
            c._extras_due = 0.0  # the cadence says it is due again
            c._schedule_camera_extras()
            assert c.hass.created == 2, (
                f"second poll never scheduled (created={c.hass.created}) -- "
                "the in-flight guard was left claimed"
            )

        asyncio.run(go())

    def test_a_fetch_that_suspends_still_holds_the_slot(self):
        """The guard must keep doing its job for a fetch that really is running."""
        gate = None

        class _Slow(_Client):
            async def _get_sound(self):
                await gate  # suspends; the task stays pending
                return {"glass_Break": True}

        async def go():
            nonlocal gate
            gate = asyncio.get_running_loop().create_future()
            c = self._coord_with_eager_hass(_Slow({"glass_Break": True}))
            c._schedule_camera_extras()
            assert c._extras_inflight is True, "slot not held by a running fetch"
            c._extras_due = 0.0
            c._schedule_camera_extras()
            assert c.hass.created == 1, "a second fetch started while one was running"
            gate.set_result(None)
            await c._extras_task
            assert c._extras_inflight is False, (
                "slot not released when the fetch finished"
            )

        asyncio.run(go())


class TestARefusedWrite:
    """A setter that returns False must reach the user as an error.

    async_set_sound_detection returns False when the camera does not answer
    soundAlgorithmGet, or does not report the requested key -- it logs and writes
    nothing. Awaiting it bare made that indistinguishable from success: the
    switch moved, the read-back reverted it, and nothing was ever shown.
    """

    def _switch(self, set_result):
        c = _coord(_Client({"glass_Break": True}, set_result=set_result))
        c.camera_extras = {"sound": {"glass_Break": False}}
        c._extras_tried = set()
        sw = AidotSoundDetectionSwitch.__new__(AidotSoundDetectionSwitch)
        sw.coordinator = c
        sw._key = "glass_Break"
        sw.async_write_ha_state = lambda: None
        return c, sw

    def test_a_refused_write_raises_rather_than_reverting_silently(self):
        from homeassistant.exceptions import HomeAssistantError

        c, sw = self._switch(set_result=False)
        with pytest.raises(HomeAssistantError):
            asyncio.run(sw.async_turn_on())
        assert c.device_client.set_calls == [("glass_Break", True)]

    def test_an_accepted_write_does_not_raise(self):
        c, sw = self._switch(set_result=True)
        asyncio.run(sw.async_turn_on())
        assert c.device_client.set_calls == [("glass_Break", True)]

    def test_the_read_back_asks_only_for_what_changed(self):
        """Three 25 s reads inside a PARALLEL_UPDATES = 1 service call is a
        minute of every other switch on the account queued behind one toggle."""
        c, sw = self._switch(set_result=True)
        asyncio.run(sw.async_turn_on())
        assert c.device_client.calls == ["sound"], (
            f"expected only the sound read-back, got {c.device_client.calls}"
        )


class TestTheFirstSetAfterAStart:
    """The whole set comes from one task, not from one poll each."""

    def _run(self, monkeypatch, answers):
        """Run the scheduler's task; what was asked for, and the pauses."""
        from custom_components.aidot import coordinator as mod

        c = _coord(_Client(None))
        c.camera_extras = {}
        c._extras_tried = set()
        c._extras_index = 0
        c._extras_due = 0.0
        asked, pauses = [], []

        async def ask(key):
            asked.append(key)
            left = answers.get(key, [{}])
            return left.pop(0) if left else None

        async def sleep(seconds):
            pauses.append(seconds)

        monkeypatch.setattr(c, "_async_ask_extra", ask)
        monkeypatch.setattr(mod.asyncio, "sleep", sleep)
        asyncio.run(c._async_fetch_one_extra_task())
        return c, asked, pauses

    def test_every_key_is_asked_for_without_another_poll(self, monkeypatch):
        import time as _t
        from custom_components.aidot.coordinator import (
            EXTRAS_FILL_SECONDS,
            EXTRAS_REFRESH_SECONDS,
        )

        c, asked, pauses = self._run(monkeypatch, {})
        assert asked == list(c._EXTRAS_KEYS)
        assert pauses == [EXTRAS_FILL_SECONDS] * (len(asked) - 1)
        assert c._extras_due - _t.monotonic() > EXTRAS_REFRESH_SECONDS - 60
        assert c._extras_inflight is False

    def test_a_lost_answer_is_asked_for_once_more(self, monkeypatch):
        c, asked, _ = self._run(monkeypatch, {"alarm": [None, {"autoAlarm": False}]})
        assert asked == [*c._EXTRAS_KEYS, "alarm"]
        assert c.camera_extras["alarm"] == {"autoAlarm": False}

    def test_a_camera_that_answers_nothing_is_let_be(self, monkeypatch):
        from custom_components.aidot.coordinator import AidotCameraUpdateCoordinator

        keys = AidotCameraUpdateCoordinator._EXTRAS_KEYS
        c, asked, _ = self._run(monkeypatch, {k: [] for k in keys})
        # The first has its one second chance as well.
        assert len(asked) == 2 * len(keys) + 1
        assert c.camera_extras == {}

    def test_later_each_window_asks_for_one(self, monkeypatch):
        c, _, _ = self._run(monkeypatch, {})
        asked = []

        async def ask(key):
            asked.append(key)
            return {}

        monkeypatch.setattr(c, "_async_ask_extra", ask)
        asyncio.run(c._async_fetch_one_extra_task())
        assert len(asked) == 1


class TestACameraThatAnswersNone:
    """A key counts as covered once asked for, not once it has a value."""

    def _coord_with_hass(self, client):
        c = _coord(client)
        c.camera_extras = {}
        c._extras_due = 0.0
        c._extras_task = None
        c._extras_inflight = False
        c._extras_tried = set()

        class _Hass:
            def async_create_background_task(self, coro, name=None):
                coro.close()

        c.hass = _Hass()
        return c

    def test_it_settles_to_the_slow_cadence_anyway(self):
        import time as _t
        from custom_components.aidot.coordinator import EXTRAS_REFRESH_SECONDS

        # Answers None to everything, so camera_extras never gains a key.
        c = self._coord_with_hass(_Client(None))
        asyncio.run(c.async_refresh_camera_extras())
        assert c.camera_extras == {}, "nothing should have been stored"
        c._extras_due = 0.0
        c._schedule_camera_extras()
        assert c._extras_due - _t.monotonic() > EXTRAS_REFRESH_SECONDS - 60, (
            "a camera that answers None was left polling at the fill rate forever"
        )


class TestUnload:
    """A reload must not leave a fetch running against a dead coordinator."""

    def test_cancel_stops_an_in_flight_fetch(self):
        async def go():
            gate = asyncio.get_running_loop().create_future()

            async def never():
                await gate

            c = _coord(_Client())
            c._extras_inflight = True
            c._extras_task = asyncio.get_running_loop().create_task(never())
            await asyncio.sleep(0)
            task = c._extras_task

            c.cancel_camera_extras()

            assert c._extras_task is None
            assert c._extras_inflight is False
            assert task.cancelled() or task.cancelling(), "the fetch was left running"

        asyncio.run(go())

    def test_cancel_is_safe_with_nothing_running(self):
        c = _coord(_Client())
        c._extras_task = None
        c._extras_inflight = False
        c.cancel_camera_extras()  # must not raise
        assert c._extras_task is None
