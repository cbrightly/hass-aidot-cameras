"""A camera that keeps refusing its stream as busy gets a repair issue.

One refusal is normal and resolves by itself, so the issue needs a run of
them, with nothing else in between, that has lasted some minutes. A camera
that is asleep, switched off or reported offline is not busy and never gets
it, and it clears when the camera streams again.
"""

import json
import logging
import pathlib
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from aidot_cameras import StreamHealth
from aidot_cameras.camera import stream_health as lib_health
from homeassistant.helpers import issue_registry as ir
import pytest

from custom_components.aidot import busy_issue, repairs
from custom_components.aidot import coordinator as coord_mod
from custom_components.aidot.const import (
    BUSY_ISSUE_MIN_REFUSALS,
    BUSY_ISSUE_MIN_SPAN_S,
    BUSY_ISSUE_SLOT_HOLD_S,
    DOMAIN,
)

#: The library's waits after a refusal: standard models, battery and PTZ.
DTLS_RETRY_S = 45.0
SDES_RETRY_S = 20.0


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now


@pytest.fixture
def clock():
    fake = _Clock()
    with patch.object(busy_issue, "time", fake):
        yield fake


class _Camera:
    """A device client reduced to stream health and what the cloud says."""

    device_id = "cam1"

    def __init__(self, *, battery=False):
        self.stream_health = StreamHealth()
        self.cloud_reports_offline = False
        self.listeners = []
        self._opening = "waking" if battery else "connecting"
        self._reason = None
        self._failures = 0

    def add_stream_health_listener(self, cb):
        self.listeners.append(cb)
        return lambda: self.listeners.remove(cb)

    def report(self, state, reason="keep", *, failures=None, retry_delay_s=None):
        if reason != "keep":
            self._reason = reason
        if failures is not None:
            self._failures = failures
        self.stream_health = StreamHealth(
            state=state,
            last_end_reason=self._reason,
            retry_delay_s=retry_delay_s,
            failures=self._failures,
        )
        for cb in list(self.listeners):
            cb()

    # What the library's serve loops report, in its own order.
    def open(self):
        """An open attempt begins; the last end reason is kept."""
        self.report(self._opening)

    def fail(self, reason, delay=DTLS_RETRY_S):
        """The open ended without media and is retried after ``delay``."""
        self.report(
            "retrying", reason, failures=self._failures + 1, retry_delay_s=delay
        )

    def refuse(self, delay=DTLS_RETRY_S):
        """The camera refused the open as busy; the loop will ask again."""
        self.open()
        self.fail(busy_issue.END_REASON, delay)

    def refuse_and_let_go(self):
        """Refused with nobody here watching: released, not retried. The
        library counts no failure for it."""
        self.open()
        self.report("idle", busy_issue.END_REASON)

    def stream(self):
        self.open()
        self.report("streaming", failures=0)


def _watch(hass, cam, name="Porch"):
    watch = busy_issue.watch(hass, cam, dev_id="cam1", name=name)
    assert watch is not None
    return watch


def _issue(hass):
    return ir.async_get(hass).async_get_issue(DOMAIN, busy_issue.issue_id("cam1"))


def _refused_throughout(cam, clock, seconds, every=DTLS_RETRY_S):
    """Somebody is watching: asked again every ``every`` s, refused each time."""
    end = clock.now + seconds
    while True:
        cam.refuse(every)
        if clock.now + every > end:
            return
        clock.now += every


def _raised(hass, clock, **kwargs):
    cam = _Camera(**kwargs)
    watch = _watch(hass, cam)
    _refused_throughout(cam, clock, BUSY_ISSUE_MIN_SPAN_S + DTLS_RETRY_S)
    assert _issue(hass) is not None
    return cam, watch


# ------------------------------------------------------------ the thresholds


def test_the_thresholds_outlast_what_resolves_by_itself():
    # The span is longer than the camera holds a viewer's place, so the
    # refusals that follow closing the app never raise it.
    assert BUSY_ISSUE_MIN_SPAN_S >= 2 * BUSY_ISSUE_SLOT_HOLD_S
    # More than one refusal, and more than two views refused once each.
    assert BUSY_ISSUE_MIN_REFUSALS >= 3
    # A camera asked again at either of the library's waits passes the count
    # before the span, so the span is what a watched camera waits for.
    for wait in (DTLS_RETRY_S, SDES_RETRY_S):
        assert (BUSY_ISSUE_MIN_REFUSALS - 1) * wait < BUSY_ISSUE_MIN_SPAN_S


def test_the_library_reports_what_this_issue_reads():
    assert busy_issue.END_REASON == lib_health.END_BUSY
    assert busy_issue.END_REASON in lib_health.STREAM_END_REASONS
    states = (
        busy_issue._STREAMING,
        busy_issue._OFF,
        *busy_issue._OPENING_STATES,
        *busy_issue._REFUSED_STATES,
    )
    assert set(states) <= set(lib_health.STREAM_STATES)
    neutral = set(busy_issue._NEUTRAL_REASONS) - {None}
    assert neutral == {lib_health.END_STOPPED, lib_health.END_IDLE_RELEASE}


# ------------------------------------------------------------------- raising


async def test_a_camera_refused_for_minutes_gets_the_issue_once(hass, clock):
    cam = _Camera()
    watch = _watch(hass, cam)
    start = clock.now
    # Refused every 45 s: nothing until the span has passed.
    while clock.now - start < BUSY_ISSUE_MIN_SPAN_S:
        cam.refuse()
        assert _issue(hass) is None
        clock.now += DTLS_RETRY_S
    assert watch.refusals >= BUSY_ISSUE_MIN_REFUSALS
    cam.refuse()
    issue = _issue(hass)
    assert issue is not None
    assert watch.raised is True
    assert issue.translation_key == busy_issue.ISSUE_KEY
    assert issue.severity is ir.IssueSeverity.WARNING
    # Informational: there is nothing Home Assistant can fix from here.
    assert issue.is_fixable is False
    assert issue.is_persistent is False
    assert issue.translation_placeholders == {
        "name": "Porch",
        "count": str(BUSY_ISSUE_MIN_REFUSALS),
        "minutes": str(int(BUSY_ISSUE_MIN_SPAN_S // 60)),
        "hold": str(int(BUSY_ISSUE_SLOT_HOLD_S // 60)),
    }
    # Later refusals do not write the registry again.
    with patch("homeassistant.helpers.issue_registry.async_create_issue") as create:
        clock.now += DTLS_RETRY_S
        cam.refuse()
    create.assert_not_called()
    assert _issue(hass) is not None


async def test_one_refusal_does_not_raise_it(hass, clock):
    cam = _Camera()
    watch = _watch(hass, cam)
    cam.refuse()
    assert watch.refusals == 1
    assert _issue(hass) is None
    # ... however long ago it was: nothing has asked the camera since.
    clock.now += 10 * BUSY_ISSUE_MIN_SPAN_S
    cam.open()
    watch.changed()
    assert _issue(hass) is None


async def test_a_burst_of_refusals_inside_the_span_does_not_raise_it(hass, clock):
    cam = _Camera(battery=True)
    watch = _watch(hass, cam)
    # More than enough refusals, all inside the time a camera can hold the
    # place of a viewer that has just left.
    _refused_throughout(cam, clock, BUSY_ISSUE_SLOT_HOLD_S, every=SDES_RETRY_S)
    assert watch.refusals > BUSY_ISSUE_MIN_REFUSALS
    assert _issue(hass) is None
    # ... and it streams on the next try.
    clock.now += SDES_RETRY_S
    cam.stream()
    assert watch.refusals == 0
    assert _issue(hass) is None


async def test_too_few_refusals_over_a_long_time_do_not_raise_it(hass, clock):
    cam = _Camera()
    watch = _watch(hass, cam)
    for _ in range(BUSY_ISSUE_MIN_REFUSALS - 1):
        cam.refuse_and_let_go()
        clock.now += BUSY_ISSUE_MIN_SPAN_S
    assert watch.refusals == BUSY_ISSUE_MIN_REFUSALS - 1
    assert _issue(hass) is None


async def test_views_refused_minutes_apart_raise_it(hass, clock):
    """Nobody watching for long: each view is refused a few times and the
    library lets the camera go, which it reports as idle with no failure
    counted. The views add up."""
    cam = _Camera()
    _watch(hass, cam)
    cam.refuse()
    clock.now += DTLS_RETRY_S
    cam.refuse()
    clock.now += DTLS_RETRY_S
    cam.refuse_and_let_go()
    assert cam.stream_health.failures == 2
    assert _issue(hass) is None
    clock.now += BUSY_ISSUE_MIN_SPAN_S
    cam.refuse()
    assert _issue(hass) is not None


async def test_the_same_refusal_read_again_is_one_refusal(hass, clock):
    """The coordinator's poll calls ``changed`` with nothing new to read."""
    cam = _Camera()
    watch = _watch(hass, cam)
    cam.refuse()
    for _ in range(3 * BUSY_ISSUE_MIN_REFUSALS):
        clock.now += BUSY_ISSUE_MIN_SPAN_S
        watch.changed()
    assert watch.refusals == 1
    cam.refuse_and_let_go()
    for _ in range(3 * BUSY_ISSUE_MIN_REFUSALS):
        clock.now += BUSY_ISSUE_MIN_SPAN_S
        watch.changed()
    assert watch.refusals == 2
    assert _issue(hass) is None


async def test_a_watch_started_on_a_refused_camera_does_not_count_it_again(hass, clock):
    cam = _Camera()
    cam.refuse()
    watch = _watch(hass, cam)
    watch.changed()
    assert watch.refusals == 0
    clock.now += DTLS_RETRY_S
    cam.refuse()
    assert watch.refusals == 1


# ------------------------------------------------- what is not a busy camera


@pytest.mark.parametrize(
    "reason", ["open_failed", "not_ready", "no_media", "no_video", "ice_lost", "error"]
)
async def test_another_kind_of_end_breaks_the_run(hass, clock, reason):
    cam = _Camera()
    watch = _watch(hass, cam)
    _refused_throughout(cam, clock, BUSY_ISSUE_MIN_SPAN_S - DTLS_RETRY_S)
    assert watch.refusals >= BUSY_ISSUE_MIN_REFUSALS
    clock.now += DTLS_RETRY_S
    cam.open()
    cam.fail(reason)
    assert watch.refusals == 0
    # The refusals after it start a new run, with its own span to last.
    clock.now += DTLS_RETRY_S
    cam.refuse()
    clock.now += DTLS_RETRY_S
    cam.refuse()
    assert watch.refusals == 2
    assert _issue(hass) is None


async def test_a_stream_the_integration_stopped_neither_counts_nor_breaks(hass, clock):
    cam = _Camera(battery=True)
    watch = _watch(hass, cam)
    for _ in range(BUSY_ISSUE_MIN_REFUSALS - 1):
        # One view of a battery camera: refused, then stopped with the view.
        cam.refuse(SDES_RETRY_S)
        cam.report("idle", "stopped")
        assert cam.stream_health.last_end_reason == "stopped"
        assert _issue(hass) is None
        clock.now += BUSY_ISSUE_MIN_SPAN_S / 2
    assert watch.refusals == BUSY_ISSUE_MIN_REFUSALS - 1
    cam.refuse(SDES_RETRY_S)
    assert _issue(hass) is not None


async def test_a_battery_camera_asleep_or_waking_never_gets_it(hass, clock):
    cam = _Camera(battery=True)
    watch = _watch(hass, cam)
    start = clock.now
    # Asleep and slow to wake for an hour: every open fails, none as busy.
    while clock.now - start < 3600:
        for reason in ("not_ready", "no_media", "open_failed"):
            cam.open()
            assert cam.stream_health.state == "waking"
            cam.fail(reason, SDES_RETRY_S)
            clock.now += SDES_RETRY_S
    cam.report("dormant")
    cam.report("idle", "stopped")
    assert watch.refusals == 0
    assert _issue(hass) is None


async def test_a_battery_camera_that_is_refused_does_get_it(hass, clock):
    """Waking is the state of the open, not the reason the open ended."""
    cam = _Camera(battery=True)
    _watch(hass, cam)
    _refused_throughout(
        cam, clock, BUSY_ISSUE_MIN_SPAN_S + SDES_RETRY_S, every=SDES_RETRY_S
    )
    assert _issue(hass) is not None


async def test_a_camera_that_is_switched_off_does_not_get_it(hass, clock):
    cam = _Camera()
    watch = _watch(hass, cam)
    _refused_throughout(cam, clock, BUSY_ISSUE_MIN_SPAN_S - DTLS_RETRY_S)
    assert watch.refusals >= BUSY_ISSUE_MIN_REFUSALS
    # Its switch goes off: the library lays "off" over whatever the loop says.
    cam.report("off")
    assert watch.refusals == 0
    # A refusal the loop still records while it is off is not counted.
    for _ in range(2 * BUSY_ISSUE_MIN_REFUSALS):
        clock.now += BUSY_ISSUE_MIN_SPAN_S
        cam.report("off", busy_issue.END_REASON, failures=cam._failures + 1)
    assert watch.refusals == 0
    assert _issue(hass) is None
    # Switched on again with nothing new from the loop: the refusal it
    # shows is one from while it was off, not a new one.
    cam.report("retrying")
    assert watch.refusals == 0
    assert _issue(hass) is None


async def test_a_camera_the_cloud_reports_offline_does_not_get_it(hass, clock):
    cam = _Camera()
    watch = _watch(hass, cam)
    cam.cloud_reports_offline = True
    _refused_throughout(cam, clock, 2 * BUSY_ISSUE_MIN_SPAN_S)
    assert watch.refusals == 0
    assert _issue(hass) is None
    # Back online, the refusal it already showed is not counted either.
    cam.cloud_reports_offline = False
    watch.changed()
    assert watch.refusals == 0
    assert _issue(hass) is None


# ------------------------------------------------------------------ clearing


async def test_streaming_again_clears_it_and_a_new_run_raises_it_again(hass, clock):
    cam, watch = _raised(hass, clock)
    clock.now += DTLS_RETRY_S
    # Streaming still carries the old end reason; it clears regardless.
    cam.stream()
    assert cam.stream_health.last_end_reason == busy_issue.END_REASON
    assert _issue(hass) is None
    assert watch.raised is False
    assert watch.refusals == 0
    # One refusal after that is one refusal.
    cam.refuse()
    assert _issue(hass) is None
    # A whole new run raises it again.
    clock.now += DTLS_RETRY_S
    _refused_throughout(cam, clock, BUSY_ISSUE_MIN_SPAN_S + DTLS_RETRY_S)
    assert _issue(hass) is not None


async def test_it_stays_while_the_camera_is_let_go_or_fails_another_way(hass, clock):
    """Nothing but a stream says the camera is free again."""
    cam, watch = _raised(hass, clock)
    cam.refuse_and_let_go()
    clock.now += 10 * BUSY_ISSUE_MIN_SPAN_S
    watch.changed()
    assert _issue(hass) is not None
    cam.open()
    cam.fail("open_failed")
    cam.report("idle", "stopped")
    assert _issue(hass) is not None
    assert watch.raised is True
    cam.stream()
    assert _issue(hass) is None


async def test_switching_the_camera_off_clears_it(hass, clock):
    cam, watch = _raised(hass, clock)
    cam.report("off")
    assert _issue(hass) is None
    assert watch.raised is False


async def test_an_offline_report_clears_it_on_the_next_poll(hass, clock):
    """The cloud's report arrives in a status update, which stream health
    listeners are not told of; the coordinator's poll is what sees it."""
    cam, watch = _raised(hass, clock)
    cam.cloud_reports_offline = True
    assert _issue(hass) is not None
    watch.changed()
    assert _issue(hass) is None
    assert watch.raised is False


# ------------------------------------------------------------------- cleanup


async def test_clear_for_deletes_the_issue(hass, clock):
    _raised(hass, clock)
    busy_issue.clear_for(hass, ["cam1"])
    assert _issue(hass) is None


async def test_an_issue_another_entry_deleted_comes_back(hass, clock):
    """Two accounts share the camera; the other one's entry unloads."""
    cam, _tracker = _raised(hass, clock)
    busy_issue.clear_for(hass, ["cam1"])
    assert _issue(hass) is None
    _refused_throughout(cam, clock, 60)
    assert _issue(hass) is not None


def test_clear_for_deletes_each_cameras_issue():
    hass = MagicMock()
    with patch("homeassistant.helpers.issue_registry.async_delete_issue") as delete:
        busy_issue.clear_for(hass, ["a", "b"])
    assert [c.args for c in delete.call_args_list] == [
        (hass, DOMAIN, "camera_busy_a"),
        (hass, DOMAIN, "camera_busy_b"),
    ]


def test_a_registry_failure_never_propagates():
    with patch(
        "homeassistant.helpers.issue_registry.async_create_issue",
        side_effect=RuntimeError("registry not loaded"),
    ):
        busy_issue.note_busy(MagicMock(), "d", name="n", raise_it=True)
    with patch(
        "homeassistant.helpers.issue_registry.async_delete_issue",
        side_effect=RuntimeError("registry not loaded"),
    ):
        busy_issue.note_busy(MagicMock(), "d", name="n", raise_it=False)
        busy_issue.clear_for(MagicMock(), ["d"])


async def test_stopping_the_watch_stops_listening(hass, clock):
    cam = _Camera()
    watch = _watch(hass, cam)
    assert len(cam.listeners) == 1
    watch.stop()
    assert cam.listeners == []
    watch.stop()  # a second stop is nothing
    _refused_throughout(cam, clock, 2 * BUSY_ISSUE_MIN_SPAN_S)
    assert _issue(hass) is None


async def test_unloading_an_entry_clears_its_cameras_issues(monkeypatch):
    from aidot_cameras.camera import hls_ts

    from custom_components.aidot import async_unload_entry

    from .test_hls_in_sync_source import _unloading

    monkeypatch.setattr(hls_ts, "shutdown", lambda: None)
    cleared = []
    monkeypatch.setattr(
        busy_issue, "clear_for", lambda hass, ids: cleared.append(list(ids))
    )
    hass = MagicMock()
    entry = _unloading(hass, 1)
    entry.runtime_data.camera_coordinators = {"camA": object(), "camB": object()}
    assert await async_unload_entry(hass, entry) is True
    assert cleared == [["camA", "camB"]]


async def test_stopping_a_camera_stops_its_watch():
    stopped = []
    coord = SimpleNamespace(
        cancel_camera_extras=MagicMock(),
        stop_busy_issue_watch=lambda: stopped.append(True),
        device_client=SimpleNamespace(),
    )
    await coord_mod._async_stop_camera("cam1", coord)
    assert stopped == [True]


def test_a_removed_camera_loses_its_issue_and_its_watch():
    mgr = coord_mod.AidotDeviceManagerCoordinator.__new__(
        coord_mod.AidotDeviceManagerCoordinator
    )
    mgr.hass = MagicMock()
    mgr.config_entry = MagicMock()
    mgr._purge_deleted_entries = MagicMock()
    gone = MagicMock()
    coords = {"cam1": gone}
    with patch("homeassistant.helpers.issue_registry.async_delete_issue") as delete:
        mgr._sync_coordinators(coords, {}, is_camera=True)
    assert coords == {}
    assert (mgr.hass, DOMAIN, "camera_busy_cam1") in [
        c.args for c in delete.call_args_list
    ]
    gone.stop_busy_issue_watch.assert_called_once_with()
    # The watch it already had stopped the same way, and still is.
    gone.stop_pin_issue_watch.assert_called_once_with()


# ------------------------------------------------- the coordinator's part


def _setup_coordinator(hass, cam):
    cam.async_start_motion_polling = AsyncMock()
    cam.async_watch_unbind = AsyncMock()
    cam.async_watch_events = AsyncMock()
    cam.async_watch_attributes = AsyncMock()
    cam.poke_motion_poll = MagicMock()
    cam.forget_dtls_pin = MagicMock()
    cam.info = SimpleNamespace(name="Porch")
    coord = coord_mod.AidotCameraUpdateCoordinator.__new__(
        coord_mod.AidotCameraUpdateCoordinator
    )
    coord.hass = hass
    coord.device_client = cam
    coord.config_entry = SimpleNamespace(entry_id="e1")
    return coord


async def test_camera_setup_starts_the_watch_and_a_second_setup_replaces_it(
    hass, clock
):
    cam = _Camera()
    coord = _setup_coordinator(hass, cam)
    await coord._async_setup()
    first = coord._busy_issue_watch
    assert first is not None
    listening = len(cam.listeners)
    await coord._async_setup()
    assert coord._busy_issue_watch is not first
    assert len(cam.listeners) == listening
    assert first.changed not in cam.listeners
    _refused_throughout(cam, clock, BUSY_ISSUE_MIN_SPAN_S + DTLS_RETRY_S)
    assert _issue(hass).translation_placeholders["name"] == "Porch"
    coord.stop_busy_issue_watch()
    assert coord._busy_issue_watch is None
    coord.stop_pin_issue_watch()
    assert cam.listeners == []


async def test_a_poll_lets_the_watch_see_the_cameras_status(hass, clock):
    cam, watch = _raised(hass, clock)
    coord = _setup_coordinator(hass, cam)
    coord._busy_issue_watch = watch
    cam.cloud_reports_offline = True
    coord._note_busy_issue()
    assert _issue(hass) is None


async def test_a_refresh_calls_the_poll_hook():
    from .test_weak_wifi_issue import _coordinator

    c = _coordinator()
    c._busy_issue_watch = SimpleNamespace(changed=MagicMock())
    assert await c._async_update_data() is c.device_client.status
    c._busy_issue_watch.changed.assert_called_once_with()


async def test_setup_goes_on_without_the_watch(hass, caplog):
    caplog.set_level(logging.DEBUG, logger="custom_components.aidot")
    cam = _Camera()
    coord = _setup_coordinator(hass, cam)
    with patch.object(
        coord_mod.busy_issue, "watch", side_effect=RuntimeError("no health")
    ):
        await coord._async_setup()
    assert coord._busy_issue_watch is None
    cam.async_watch_unbind.assert_awaited_once()
    assert "busy camera issue watch unavailable" in caplog.text


def test_a_poll_never_fails_on_the_watch(caplog):
    caplog.set_level(logging.DEBUG, logger="custom_components.aidot")
    coord = coord_mod.AidotCameraUpdateCoordinator.__new__(
        coord_mod.AidotCameraUpdateCoordinator
    )
    coord._note_busy_issue()  # no watch: nothing to do
    coord._busy_issue_watch = SimpleNamespace(
        changed=MagicMock(side_effect=RuntimeError("closed"))
    )
    coord._note_busy_issue()  # does not raise
    assert "could not update the busy camera state" in caplog.text


# ------------------------------------------------------------- edge cases


def test_an_older_library_is_not_watched(hass):
    cam = SimpleNamespace(stream_health=None)
    assert busy_issue.watch(hass, cam, dev_id="x", name="x") is None


def test_a_client_that_cannot_take_a_listener_is_not_watched(hass):
    cam = _Camera()

    def _refuse(_cb):
        raise RuntimeError("no listeners on this client")

    cam.add_stream_health_listener = _refuse
    assert busy_issue.watch(hass, cam, dev_id="cam1", name="P") is None


def test_a_listener_with_no_remover_is_not_watched(hass):
    cam = _Camera()
    cam.add_stream_health_listener = lambda cb: None
    assert busy_issue.watch(hass, cam, dev_id="cam1", name="P") is None


async def test_a_client_mid_teardown_changes_nothing(hass, clock):
    _raised(hass, clock)

    class _Gone:
        @property
        def stream_health(self):
            raise RuntimeError("closed")

    watch = busy_issue.BusyIssueWatch(hass, _Gone(), dev_id="cam1", name="Porch")
    watch.changed()  # does not raise
    assert _issue(hass) is not None
    assert watch.raised is False


async def test_a_health_without_a_failure_count_still_counts_refusals(hass, clock):
    """A stand-in for stream health that carries only a state and a reason."""
    cam = _Camera()
    cam.stream_health = SimpleNamespace(state="idle", last_end_reason=None)
    watch = _watch(hass, cam)

    def _report(state, reason):
        cam.stream_health = SimpleNamespace(state=state, last_end_reason=reason)
        for cb in list(cam.listeners):
            cb()

    for _ in range(BUSY_ISSUE_MIN_REFUSALS + 1):
        _report("connecting", busy_issue.END_REASON)
        _report("retrying", busy_issue.END_REASON)
        clock.now += BUSY_ISSUE_MIN_SPAN_S / BUSY_ISSUE_MIN_REFUSALS
    assert watch.refusals == BUSY_ISSUE_MIN_REFUSALS + 1
    assert _issue(hass) is not None


# ---------------------------------------------------------------- the text


_COMPONENT = pathlib.Path(busy_issue.__file__).parent
_TEXT_FILES = (
    "strings.json",
    *sorted(
        f"translations/{p.name}" for p in (_COMPONENT / "translations").glob("*.json")
    ),
)


@pytest.mark.parametrize("rel", _TEXT_FILES)
def test_every_placeholder_the_text_uses_is_supplied(rel):
    with patch("homeassistant.helpers.issue_registry.async_create_issue") as create:
        busy_issue.note_busy(MagicMock(), "d", name="n", raise_it=True)
    supplied = create.call_args.kwargs["translation_placeholders"]
    assert all(isinstance(v, str) for v in supplied.values())
    text = json.loads((_COMPONENT / rel).read_text())["issues"][busy_issue.ISSUE_KEY]
    assert set(text) == {"title", "description"}
    assert set(re.findall(r"\{(\w+)\}", text["title"])) == {"name"}
    used = set(re.findall(r"\{(\w+)\}", text["description"]))
    # Every figure the text gives comes from the constants, in any language.
    assert used == set(supplied) == {"name", "count", "minutes", "hold"}


async def test_the_issue_has_no_fix_flow_of_its_own(hass):
    from homeassistant.components.repairs import ConfirmRepairFlow

    flow = await repairs.async_create_fix_flow(hass, busy_issue.issue_id("cam1"), None)
    assert isinstance(flow, ConfirmRepairFlow)
