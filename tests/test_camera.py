"""Tests for the AiDot camera entity: serve-port math, connection options, the
stream_source() state machine, the stale-stream eviction watchdog, and the
status-overlay TTL.

These exercise the entity in isolation with a mocked coordinator/device_client
(no live camera, no hass lifecycle), so the intricate stream_source / evict
logic - the code most likely to regress and the hardest to validate on the box -
gets unit coverage.
"""

import asyncio
import types
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, call, patch

from custom_components.aidot import camera as camera_mod

import pytest

from custom_components.aidot.camera import AidotCamera, _serve_port
from custom_components.aidot.coordinator import AidotCameraUpdateCoordinator
from custom_components.aidot.const import (
    CONF_CONNECTION_MODE,
    CONF_MAINS_IDLE_S,
    CONF_MOTION_PREWARM,
    CONF_CAMERA_AUDIO_DEFAULT,
    CONNECTION_MODE_LAN_DIRECT,
    DEFAULT_MAINS_IDLE_S,
    DEFAULT_SERVE_PORT_BASE,
)


def _make_camera(
    *,
    is_sdes: bool = False,
    is_battery: bool = False,
    stream_rtsp_url: str | None = None,
    options: dict | None = None,
    sdes_audio_override: bool | None = None,
) -> AidotCamera:
    """Build an AidotCamera backed by a mocked coordinator/device_client."""
    info = SimpleNamespace(
        dev_id="eeee4444ffff5555",
        model_id="A000088.x",
        mac="aa:bb:cc:dd:ee:ff",
        name="Test Cam",
        hw_version="1.0",
    )
    device_client = MagicMock()
    device_client.cloud_reports_offline = False
    device_client.info = info
    device_client.device_id = info.dev_id
    device_client.is_sdes_camera = is_sdes
    device_client.is_battery_camera = is_battery
    device_client.stream_rtsp_url = stream_rtsp_url
    device_client.start_keepalive = AsyncMock()
    device_client.async_wait_serve_ready = AsyncMock()

    coordinator = MagicMock()
    coordinator.async_let_go_of_sd_session = AsyncMock()
    coordinator.device_client = device_client
    coordinator.config_entry = SimpleNamespace(entry_id="entry1", options=options or {})
    coordinator.sdes_audio_override = sdes_audio_override

    cam = AidotCamera(coordinator)
    cam.hass = MagicMock()
    cam.hass.async_add_executor_job = AsyncMock()
    return cam


# --------------------------------------------------------------------------- #
# _serve_port
# --------------------------------------------------------------------------- #
def test_serve_port_is_deterministic_and_in_range():
    p1 = _serve_port("Test Cam")
    p2 = _serve_port("Test Cam")
    assert p1 == p2
    assert DEFAULT_SERVE_PORT_BASE <= p1 < DEFAULT_SERVE_PORT_BASE + 400


def test_serve_port_honors_env_base(monkeypatch):
    monkeypatch.setenv("AIDOT_SERVE_PORT_BASE", "30000")
    assert 30000 <= _serve_port("x") < 30400


# --------------------------------------------------------------------------- #
# _stream_idle_s
# --------------------------------------------------------------------------- #
def test_stream_idle_mains_uses_configured_option():
    cam = _make_camera(is_battery=False, options={CONF_MAINS_IDLE_S: 200})
    assert cam._stream_idle_s() == 200.0


def test_stream_idle_mains_defaults():
    cam = _make_camera(is_battery=False, options={})
    # A short window: an unwatched mains camera is let go so it does not hold
    # one of the camera's viewers (see test_mains_releases_when_unwatched).
    assert cam._stream_idle_s() == float(DEFAULT_MAINS_IDLE_S)
    assert DEFAULT_MAINS_IDLE_S == 30


def test_stream_idle_battery_is_short():
    # Battery cameras release about 15 s after the last viewer leaves.
    cam = _make_camera(is_battery=True)
    assert cam._stream_idle_s() == 15.0


# --------------------------------------------------------------------------- #
# _connect_options
# --------------------------------------------------------------------------- #
def test_connect_options_relay_default_keeps_turn():
    cam = _make_camera(options={})
    opts = cam._connect_options()
    assert opts["fast_connect"] is False
    assert "sdes_skip_turn" not in opts  # gone in library 1.0.0rc44; the mode decides


def test_connect_options_lan_direct_skips_turn():
    cam = _make_camera(options={CONF_CONNECTION_MODE: CONNECTION_MODE_LAN_DIRECT})
    opts = cam._connect_options()
    assert opts["fast_connect"] is True
    assert "sdes_skip_turn" not in opts


def test_connect_options_carry_the_library_connection_mode():
    """Every mode maps onto the library's sdes_connection_mode knob.

    The stored option values keep their historical names (relay/lan_direct)
    for entry compatibility; the library speaks auto/lan/relay. relay_only is
    the one new value - it forces the cloud relay, which needs the
    pre-allocation kept, so it must not also set the skip levers.
    """
    cam = _make_camera(options={})
    assert cam._connect_options()["sdes_connection_mode"] == "auto"

    cam = _make_camera(options={CONF_CONNECTION_MODE: CONNECTION_MODE_LAN_DIRECT})
    assert cam._connect_options()["sdes_connection_mode"] == "lan"


def test_there_is_no_relay_only_option():
    """Measured 2026-08-24: even with c=/m= at the relay allocation and the
    WAN permission pre-installed, both camera families dialed our host
    address directly (they learn it from our own ICE probes). An option that
    says relay-only while sessions run direct is a control that lies - the
    same standard that removed the resolution select in 2.11.9."""
    from custom_components.aidot.const import CONNECTION_MODES

    assert "relay_only" not in CONNECTION_MODES


def test_connect_options_audio_override_beats_the_seed():
    # The per-camera "Camera audio" switch overrides the default it started from.
    cam = _make_camera(
        options={CONF_CAMERA_AUDIO_DEFAULT: False}, sdes_audio_override=True
    )
    assert cam._connect_options()["sdes_audio"] is True


def test_connect_options_audio_before_the_switch_restores_follows_the_seed():
    cam = _make_camera(options={CONF_CAMERA_AUDIO_DEFAULT: False})
    assert cam._connect_options()["sdes_audio"] is False
    assert _make_camera(options={})._connect_options()["sdes_audio"] is True


# --------------------------------------------------------------------------- #
# stream_source state machine
# --------------------------------------------------------------------------- #
async def test_stream_source_setup_incomplete_only_publishes_go2rtc():
    # During entity setup (before async_added_to_hass) stream_source must return
    # fast: register go2rtc and return its RTSP URL, never start a keepalive.
    cam = _make_camera()
    assert cam._setup_complete is False
    cam._publish_to_go2rtc = AsyncMock(return_value="rtsp://go2rtc/x")
    assert await cam.stream_source() == "rtsp://go2rtc/x"
    cam.coordinator.device_client.start_keepalive.assert_not_called()


async def test_stream_source_sdes_push_publishes_and_returns_go2rtc_url():
    # Default (sdes_push on): keepalive publishes to go2rtc's RTSP ingest and
    # stream_source hands HA that same URL; no pull registration, no local
    # -listen port probe.
    cam = _make_camera(is_sdes=True, stream_rtsp_url=None)
    cam._setup_complete = True
    cam._publish_to_go2rtc = AsyncMock(return_value="rtsp://go2rtc/x")
    cam._await_serve_listening = AsyncMock(return_value=True)
    url = await cam.stream_source()
    assert url is not None and url.startswith("rtsp://") and cam._go2rtc_name in url
    dc = cam.coordinator.device_client
    dc.start_keepalive.assert_awaited_once()
    assert dc.start_keepalive.await_args.kwargs["rtsp_push_url"] == url
    # go2rtc needs a source to create the stream, so the legacy serve URL is
    # registered as an inert placeholder even in push mode.
    cam._publish_to_go2rtc.assert_awaited_once_with()
    cam._await_serve_listening.assert_not_awaited()  # no local port in push mode


async def test_stream_source_sdes_push_returns_url_even_without_go2rtc():
    # This used to assert None, on the reasoning that a down go2rtc should
    # soft-fail to a still image rather than hand out a dead URL. That reasoning
    # was wrong and the None was actively harmful: HA's go2rtc provider calls
    # teardown() on a falsy stream_source, which closes EVERY camera's session,
    # so one camera failing to open blanked the whole dashboard. A URL that may
    # 404 keeps the failure local to this camera.
    cam = _make_camera(is_sdes=True, stream_rtsp_url=None)
    cam._setup_complete = True
    cam._publish_to_go2rtc = AsyncMock(return_value=None)
    cam._await_serve_listening = AsyncMock(return_value=True)
    url = await cam.stream_source()
    assert url is not None
    assert url.startswith("rtsp://")  # a scheme go2rtc supports


async def test_stored_sdes_push_off_is_ignored_not_honoured():
    # 2.19.0 took the toggle off the options page but kept reading the key, so
    # an entry that turned it off in 2.18.x was pinned to the pull serve - the
    # mode that jams under HA - with no UI left to undo it. The stored value is
    # now ignored and every SDES camera gets the mode that works.
    cam = _make_camera(is_sdes=True, stream_rtsp_url=None, options={"sdes_push": False})
    cam._setup_complete = True
    cam._publish_to_go2rtc = AsyncMock(return_value="rtsp://go2rtc/x")
    cam._await_serve_listening = AsyncMock(return_value=True)
    assert cam._sdes_push_enabled() is True
    # Push mode hands back the go2rtc publish URL, not the local serve, and does
    # not wait on the local -listen socket (nothing binds it in push mode).
    assert await cam.stream_source() == await cam._push_serve_url()
    cam._await_serve_listening.assert_not_awaited()


async def test_stream_source_dtls_returns_url():
    cam = _make_camera(is_sdes=False, stream_rtsp_url=None)
    cam._setup_complete = True
    cam._publish_to_go2rtc = AsyncMock(return_value="rtsp://go2rtc/x")
    assert await cam.stream_source() == "rtsp://go2rtc/x"
    cam.coordinator.device_client.start_keepalive.assert_awaited_once()


async def test_stream_source_warm_session_reuses_without_restart():
    # A warm session (stream_rtsp_url set) must not re-start the keepalive.
    # A pulled session's URL is its local http serve.
    cam = _make_camera(
        is_sdes=False, stream_rtsp_url="http://127.0.0.1:18736/existing.ts"
    )
    cam._setup_complete = True
    cam._publish_to_go2rtc = AsyncMock(return_value="rtsp://go2rtc/x")
    assert await cam.stream_source() == "rtsp://go2rtc/x"
    cam.coordinator.device_client.start_keepalive.assert_not_called()


async def test_stream_source_falls_back_to_serve_url_when_go2rtc_down():
    cam = _make_camera(
        is_sdes=False, stream_rtsp_url="http://127.0.0.1:18736/existing.ts"
    )
    cam._setup_complete = True
    cam._publish_to_go2rtc = AsyncMock(return_value=None)  # go2rtc unavailable
    assert await cam.stream_source() == cam._serve_url


async def test_stream_source_keepalive_failure_flags_error_but_keeps_a_url():
    # A failed keepalive still must not answer None - that tears down every
    # other camera's session (see stream_source). The error is surfaced through
    # the status overlay instead, which is local to this entity.
    cam = _make_camera(is_sdes=False, stream_rtsp_url=None)
    cam._setup_complete = True
    cam.coordinator.device_client.start_keepalive = AsyncMock(
        side_effect=RuntimeError("boom")
    )
    cam._publish_to_go2rtc = AsyncMock(return_value="rtsp://x")
    assert await cam.stream_source() == cam._serve_url
    assert cam._stream_status is not None
    assert cam._stream_status[1] is True  # is_error


async def test_stream_source_cancelled_propagates():
    # The SDES pull branch is now reached only with go2rtc disabled - the
    # sdes_push option can no longer put an SDES camera there.
    cam = _make_camera(is_sdes=True, stream_rtsp_url=None)
    cam._setup_complete = True
    cam._publish_to_go2rtc = AsyncMock(return_value="rtsp://x")
    cam._await_serve_listening = AsyncMock(side_effect=asyncio.CancelledError)
    with (
        patch.object(camera_mod, "_GO2RTC_ENABLED", False),
        pytest.raises(asyncio.CancelledError),
    ):
        await cam.stream_source()
    # A clean close clears the status overlay rather than flagging an error.
    assert cam._stream_status is None


# --------------------------------------------------------------------------- #
# _evict_stale_stream watchdog
# --------------------------------------------------------------------------- #
async def test_evict_noop_without_stream():
    cam = _make_camera()
    cam.stream = None
    await cam._evict_stale_stream()  # must not raise


async def test_evict_keeps_stream_while_keepalive_active():
    cam = _make_camera(stream_rtsp_url="rtsp://active")
    stream = MagicMock()
    stream.stop = AsyncMock()
    cam.stream = stream
    await cam._evict_stale_stream()
    stream.stop.assert_not_called()
    assert cam.stream is stream


async def test_evict_drops_stale_stream_when_keepalive_ended():
    cam = _make_camera(stream_rtsp_url=None)
    stream = MagicMock()
    stream.stop = AsyncMock()
    cam.stream = stream
    cam.hass.async_add_executor_job = AsyncMock(return_value=False)  # port free
    await cam._evict_stale_stream()
    stream.stop.assert_awaited_once()
    assert cam.stream is None


def test_a_stream_is_past_its_session_only_once_the_keepalive_has_ended():
    # The one test the watchdog and the reuse path share.
    cam = _make_camera(stream_rtsp_url=None)
    cam.stream = None
    assert cam._stream_past_its_session() is None
    stream = MagicMock()
    cam.stream = stream
    assert cam._stream_past_its_session() is stream
    cam.coordinator.device_client.stream_rtsp_url = "rtsp://active"
    assert cam._stream_past_its_session() is None


async def test_the_reuse_path_clears_the_reference_before_the_stop_and_the_watchdog_after():
    # Same test, different aftermath: a view reusing the Stream must not let a
    # concurrent caller pick it up while the stop is awaited, so it clears the
    # reference first; the watchdog clears it only if it is still the same one.
    seen: list = []

    def _record_during_stop(cam):
        async def _stop():
            seen.append(cam.stream)

        return _stop

    cam = _make_camera(stream_rtsp_url=None)
    stream = MagicMock()
    stream.stop = _record_during_stop(cam)
    cam.stream = stream
    await cam._drop_stream_if_session_ended()
    assert seen == [None]
    assert cam.stream is None

    cam = _make_camera(stream_rtsp_url=None)
    cam.hass.async_add_executor_job = AsyncMock(return_value=False)
    stream = MagicMock()
    stream.stop = _record_during_stop(cam)
    cam.stream = stream
    await cam._evict_stale_stream()
    assert seen == [None, stream]
    assert cam.stream is None


async def test_a_failing_stop_is_only_noted_on_both_paths(caplog):
    cam = _make_camera(stream_rtsp_url=None)
    cam.hass.async_add_executor_job = AsyncMock(return_value=False)
    stream = MagicMock()
    stream.stop = AsyncMock(side_effect=RuntimeError("boom"))
    cam.stream = stream
    await cam._evict_stale_stream()  # must not raise
    cam.stream = stream
    await cam._drop_stream_if_session_ended()  # must not raise
    assert cam.stream is None


async def test_removing_the_entity_stops_its_cached_stream():
    # HA's Camera does not stop self.stream on removal, and the watchdog goes
    # with the entity: an entry reload left the old entity's Stream retrying
    # a TS address the reload had closed until Home Assistant restarted.
    cam = _make_camera(stream_rtsp_url="rtsp://active")
    stream = MagicMock()
    stream.stop = AsyncMock()
    cam.stream = stream
    await cam.async_will_remove_from_hass()
    stream.stop.assert_awaited_once()
    assert cam.stream is None


async def test_removing_the_entity_without_a_stream_is_a_noop():
    cam = _make_camera()
    cam.stream = None
    await cam.async_will_remove_from_hass()  # must not raise
    assert cam.stream is None


async def test_removing_the_entity_survives_a_failing_stop():
    cam = _make_camera()
    stream = MagicMock()
    stream.stop = AsyncMock(side_effect=RuntimeError("boom"))
    cam.stream = stream
    await cam.async_will_remove_from_hass()  # must not raise
    assert cam.stream is None


async def test_a_preload_stream_is_stopped_with_preload_off_for_it_alone():
    # Stream.stop() keeps a preload Stream's worker running; the stop is made
    # with preload off on a copy, so the camera's shared preference (and the
    # next Stream made from it) keeps preload on.
    from homeassistant.components.camera.prefs import DynamicStreamSettings

    shared = DynamicStreamSettings(preload_stream=True)
    seen: list = []
    stream = SimpleNamespace(dynamic_stream_settings=shared)

    async def _stop():
        seen.append(stream.dynamic_stream_settings.preload_stream)

    stream.stop = _stop
    cam = _make_camera()
    await cam._stop_stale_stream(stream)
    assert seen == [False]
    assert shared.preload_stream is True
    assert stream.dynamic_stream_settings is not shared


async def test_a_real_preload_stream_worker_is_stopped(hass):
    # Against Home Assistant's own Stream: a plain stop() leaves a preload
    # Stream's worker thread running (what kept the dead TS address retried),
    # while the entity's stop ends it.
    import threading

    from homeassistant.components.camera.prefs import DynamicStreamSettings
    from homeassistant.components.stream import Stream
    from homeassistant.components.stream.core import STREAM_SETTINGS_NON_LL_HLS

    stream = Stream(
        hass,
        "http://192.0.2.1:1/aidot_cam.ts",
        {},
        STREAM_SETTINGS_NON_LL_HLS,
        DynamicStreamSettings(preload_stream=True),
        stream_label="camera.test",
    )
    worker = threading.Thread(target=stream._thread_quit.wait, daemon=True)
    worker.start()
    stream._thread = worker
    try:
        await stream.stop()
        assert worker.is_alive()

        cam = _make_camera()
        cam.hass = hass
        cam.stream = stream
        await cam.async_will_remove_from_hass()
        assert not worker.is_alive()
        assert cam.stream is None
    finally:
        stream._thread_quit.set()
        worker.join(timeout=5)


# --------------------------------------------------------------------------- #
# status overlay TTL
# --------------------------------------------------------------------------- #
def test_active_status_expires_error_text_after_ttl():
    cam = _make_camera()
    with patch("custom_components.aidot.camera.time.monotonic", return_value=1000.0):
        cam._set_stream_status("oops", error=True)
    later = 1000.0 + cam._STATUS_ERROR_TTL + 1
    with patch("custom_components.aidot.camera.time.monotonic", return_value=later):
        assert cam._active_status() is None


def test_active_status_keeps_fresh_text():
    cam = _make_camera()
    with patch("custom_components.aidot.camera.time.monotonic", return_value=500.0):
        cam._set_stream_status("Connecting...")
        assert cam._active_status() == "Connecting..."


# --------------------------------------------------------------------------- #
# _startup_prewarm
# --------------------------------------------------------------------------- #
async def test_startup_prewarm_is_on_by_default_for_mains():
    # Mains cameras are kept warm: a cold wake measures 16-22s, which reads as a
    # broken live view, and a mains camera has no battery to protect. Battery
    # cameras are still excluded (see the test below).
    cam = _make_camera(is_battery=False)
    cam._prewarm_stream = AsyncMock()
    with patch("custom_components.aidot.camera.asyncio.sleep", new=AsyncMock()):
        await cam._startup_prewarm()
    cam._prewarm_stream.assert_awaited_once()


async def test_startup_prewarm_can_be_turned_off():
    cam = _make_camera(is_battery=False, options={"startup_prewarm": False})
    cam._prewarm_stream = AsyncMock()
    with patch("custom_components.aidot.camera.asyncio.sleep", new=AsyncMock()):
        await cam._startup_prewarm()
    cam._prewarm_stream.assert_not_awaited()


async def test_startup_prewarm_warms_mains_camera_when_enabled():
    # Explicitly enabled behaves the same as the default.
    cam = _make_camera(is_battery=False, options={"startup_prewarm": True})
    cam._prewarm_stream = AsyncMock()
    with patch("custom_components.aidot.camera.asyncio.sleep", new=AsyncMock()):
        await cam._startup_prewarm()
    cam._prewarm_stream.assert_awaited_once()


async def test_startup_prewarm_skips_an_offline_camera_even_when_enabled():
    # Opening a session against an offline camera cannot succeed; the keepalive
    # parks in its retry pause with streaming latched on, which keeps a renew
    # POST and a wake probe going at a camera nobody can view.
    cam = _make_camera(is_battery=False, options={"startup_prewarm": True})
    cam.coordinator.device_client.cloud_reports_offline = True
    cam._prewarm_stream = AsyncMock()
    with patch("custom_components.aidot.camera.asyncio.sleep", new=AsyncMock()):
        await cam._startup_prewarm()
    cam._prewarm_stream.assert_not_awaited()


async def test_startup_prewarm_skips_battery_camera():
    # Battery cameras must never be warm-held at startup (drains the battery).
    cam = _make_camera(is_battery=True, options={"startup_prewarm": True})
    cam._prewarm_stream = AsyncMock()
    with patch("custom_components.aidot.camera.asyncio.sleep", new=AsyncMock()):
        await cam._startup_prewarm()
    cam._prewarm_stream.assert_not_awaited()


async def test_async_added_to_hass_schedules_and_cancels_startup_prewarm():
    """Setup schedules a startup-prewarm task and registers its cancel-on-remove."""
    cam = _make_camera(is_battery=False)
    cam._prefetch_thumbnail = AsyncMock()
    cam.coordinator.add_motion_listener = MagicMock(return_value=lambda: None)

    removed: list = []
    cam.async_on_remove = MagicMock(side_effect=lambda cb: removed.append(cb))

    created: list = []

    def _create_task(coro, *args, **kwargs):
        if hasattr(coro, "close"):
            coro.close()  # avoid "coroutine was never awaited" warnings
        task = MagicMock(name="task")
        created.append(task)
        return task

    cam.hass.async_create_task = MagicMock(side_effect=_create_task)
    cam.hass.async_create_background_task = MagicMock(side_effect=_create_task)
    # The startup warm-up is entry-bound, spawned by the coordinator.
    cam.coordinator.spawn_entry_task = MagicMock(
        side_effect=lambda coro, name: _create_task(coro)
    )

    with (
        patch(
            "custom_components.aidot.camera.CoordinatorEntity.async_added_to_hass",
            new=AsyncMock(),
        ),
        patch(
            "custom_components.aidot.camera.async_track_time_interval",
            return_value=lambda: None,
        ),
    ):
        await cam.async_added_to_hass()

    # The startup-prewarm task is the last one scheduled during setup.
    assert created, "expected async_create_task to be called during setup"
    startup_task = created[-1]
    startup_task.cancel.assert_not_called()
    # A registered remove callback must cancel it on teardown.
    for cb in removed:
        cb()
    startup_task.cancel.assert_called_once()
    assert cam._setup_complete is True


async def test_the_startup_prewarm_is_bound_to_the_entry():
    """Spawned through the coordinator's entry-bound spawner, so an unload
    cancels a warm-up still waiting out its stagger."""
    from homeassistant.core import CoreState

    cam = _make_camera(is_battery=False)
    cam.hass.state = CoreState.running
    spawned = []

    def _spawn(coro, name):
        coro.close()
        task = MagicMock(name="task")
        spawned.append((name, task))
        return task

    cam.coordinator.spawn_entry_task = MagicMock(side_effect=_spawn)
    removed: list = []
    cam.async_on_remove = MagicMock(side_effect=lambda cb: removed.append(cb))
    cam._schedule_startup_prewarm()
    assert [name for name, _ in spawned] == ["aidot startup pre-warm"]
    cam.hass.async_create_task.assert_not_called()
    for cb in removed:
        cb()
    spawned[0][1].cancel.assert_called_once()


# --------------------------------------------------------------------------- #
# On-device listing piggybacks a session opened for something else
# --------------------------------------------------------------------------- #
def _listens(cam):
    """Make backgrounded work actually run, and record the piggybacks."""
    called = []

    async def _piggyback():
        called.append(1)

    cam.coordinator.async_piggyback_sd_refresh = _piggyback
    cam.hass.async_create_task = lambda coro: asyncio.ensure_future(coro)
    # The listing is entry-bound now, so it is cancelled on unload.
    cam.coordinator.spawn_entry_task = lambda coro, name=None: asyncio.ensure_future(
        coro
    )
    return called


async def test_a_successful_prewarm_lists_the_card_in_the_background():
    cam = _make_camera()
    called = _listens(cam)
    await cam._prewarm_stream()
    await asyncio.sleep(0)
    assert called == [1]


async def test_the_listing_does_not_hold_up_the_stream():
    # Backgrounded, not awaited: a listing must never be able to delay or fail
    # a stream a viewer is waiting on.
    cam = _make_camera()
    started = []

    async def _slow():
        started.append("begin")
        await asyncio.sleep(10)

    cam.coordinator.async_piggyback_sd_refresh = _slow
    tasks = []
    cam.coordinator.spawn_entry_task = lambda coro, name=None: tasks.append(
        asyncio.ensure_future(coro)
    )
    await cam._prewarm_stream()
    assert started == [], "_prewarm_stream returned before the listing ran"
    for task in tasks:
        task.cancel()


async def test_a_failed_prewarm_does_not_list():
    # There is no session to list through, and asking anyway would spend the
    # coordinator's silence budget on a failure that says nothing about the
    # camera's card.
    cam = _make_camera()
    called = _listens(cam)
    cam.coordinator.device_client.start_keepalive = AsyncMock(
        side_effect=RuntimeError("no")
    )
    await cam._prewarm_stream()
    await asyncio.sleep(0)
    assert called == []


async def test_an_offline_camera_does_not_list():
    cam = _make_camera()
    called = _listens(cam)
    cam.coordinator.device_client.cloud_reports_offline = True
    await cam._prewarm_stream()
    await asyncio.sleep(0)
    assert called == []


# --------------------------------------------------------------------------- #
# prewarm creates the stream definition the publish needs
# --------------------------------------------------------------------------- #
async def test_push_prewarm_creates_the_stream_definition():
    # go2rtc will not hold a source-less stream and rejects an RTSP publish to a
    # name it does not know, so the definition has to exist before the keepalive
    # publishes. Setup used to create it for every camera; a push camera no
    # longer registers there (that left an unviewed camera holding a producer
    # nothing could dial), so the prewarm path creates it itself.
    cam = _make_camera(is_sdes=True, stream_rtsp_url=None)
    cam._publish_to_go2rtc = AsyncMock(return_value="rtsp://go2rtc/x")

    await cam._prewarm_stream()

    cam._publish_to_go2rtc.assert_awaited_once_with()
    cam.coordinator.device_client.start_keepalive.assert_awaited_once()


async def test_push_prewarm_stops_when_go2rtc_will_not_take_the_stream():
    # _publish_to_go2rtc returns None rather than raising when go2rtc is disabled
    # or the PUT fails (restarting, or reachable only over a unix socket). Pushing
    # anyway aims RTSP at a name go2rtc does not know: the publish is refused and
    # the ffmpeg plus the keepalive retry loop churn against a camera nobody is
    # watching. The existing prewarm tests mock this as always succeeding, so the
    # failure path had no coverage at all.
    cam = _make_camera(is_sdes=True, stream_rtsp_url=None)
    cam._publish_to_go2rtc = AsyncMock(return_value=None)

    await cam._prewarm_stream()

    cam._publish_to_go2rtc.assert_awaited_once_with()
    cam.coordinator.device_client.start_keepalive.assert_not_awaited()


async def test_push_prewarm_does_not_re_register_over_a_session():
    # PUT /api/streams replaces the definition wholesale and would drop a live
    # publisher, so a camera that already has a session is left alone.
    cam = _make_camera(is_sdes=True, stream_rtsp_url="rtsp://127.0.0.1:8554/live")
    cam._publish_to_go2rtc = AsyncMock(return_value="rtsp://go2rtc/x")

    await cam._prewarm_stream()

    cam._publish_to_go2rtc.assert_not_awaited()


async def test_pull_prewarm_registers_nothing():
    # The pull path registered its serve at setup and that registration is
    # correct there (the port really does listen), so prewarm has nothing to do.
    cam = _make_camera(is_sdes=False, stream_rtsp_url=None)
    cam._publish_to_go2rtc = AsyncMock(return_value="rtsp://go2rtc/x")

    await cam._prewarm_stream()

    cam._publish_to_go2rtc.assert_not_awaited()
    cam.coordinator.device_client.start_keepalive.assert_awaited_once()


async def test_an_offline_camera_prewarm_never_asks_about_go2rtc():
    # The offline check comes before the go2rtc questions, so a camera the cloud
    # calls offline costs no go2rtc probe at all.
    cam = _make_camera(is_sdes=True)
    cam.coordinator.device_client.cloud_reports_offline = True
    cam._sdes_has_no_go2rtc = AsyncMock(return_value=False)
    cam._push_mode = AsyncMock(return_value=True)
    cam._publish_to_go2rtc = AsyncMock(return_value="rtsp://go2rtc/x")

    assert await cam._prewarm_stream() is False

    cam._sdes_has_no_go2rtc.assert_not_awaited()
    cam._push_mode.assert_not_awaited()
    cam._publish_to_go2rtc.assert_not_awaited()
    cam.coordinator.device_client.start_keepalive.assert_not_awaited()


# --------------------------------------------------------------------------- #
# The camera's own power switch
# --------------------------------------------------------------------------- #
def test_the_camera_offers_on_off():
    from homeassistant.components.camera import CameraEntityFeature

    cam = _make_camera()
    assert cam.supported_features & CameraEntityFeature.ON_OFF


def test_a_model_that_ignores_its_power_switch_offers_none(monkeypatch):
    from homeassistant.components.camera import CameraEntityFeature

    coordinator = _make_camera().coordinator
    coordinator.device_client.has_power_switch = False
    cam = camera_mod.AidotCamera(coordinator)
    assert cam.supported_features == CameraEntityFeature.STREAM


def test_is_on_follows_the_reported_power_switch():
    cam = _make_camera()
    cam.coordinator.data = SimpleNamespace(online=True, powered=False)
    assert cam.is_on is False
    assert cam.available is True, "off is a state, not unavailability"
    cam.coordinator.data = SimpleNamespace(online=True, powered=True)
    assert cam.is_on is True
    cam.coordinator.data = SimpleNamespace(online=True)  # not reported yet
    assert cam.is_on is True


async def test_turn_off_and_on_write_the_power_switch():
    cam = _make_camera()
    cam.coordinator.device_client.async_set_power = AsyncMock(return_value=True)
    cam.async_write_ha_state = MagicMock()
    await cam.async_turn_off()
    await cam.async_turn_on()
    assert cam.coordinator.device_client.async_set_power.await_args_list == [
        call(False),
        call(True),
    ]
    assert cam.async_write_ha_state.call_count == 2


async def test_a_refused_power_write_raises():
    from homeassistant.exceptions import HomeAssistantError

    cam = _make_camera()
    cam.coordinator.device_client.async_set_power = AsyncMock(return_value=False)
    with pytest.raises(HomeAssistantError):
        await cam.async_turn_off()


# --------------------------------------------------------------------------- #
# Wake and sleep services
# --------------------------------------------------------------------------- #
def _battery_cam():
    cam = _make_camera(is_battery=True)
    cam.coordinator.device_client.is_battery_camera = True
    cam.coordinator.device_client._streaming_active = False
    cam.coordinator.device_client.async_wake_camera = AsyncMock(return_value=True)
    cam.coordinator.device_client.async_sleep_camera = AsyncMock(return_value=True)
    cam.coordinator.device_client.async_keep_awake = AsyncMock(return_value=None)
    cam.coordinator.config_entry = MagicMock()
    # The background task is not run here; close the coroutine it was handed
    # so nothing is left un-awaited.
    cam.coordinator.config_entry.async_create_background_task = MagicMock(
        side_effect=lambda hass, coro, name: coro.close()
    )
    cam._sd_playback_holds_slot = lambda: False
    return cam


async def test_wake_wakes_then_holds_the_camera_awake_in_the_background():
    cam = _battery_cam()
    await cam.async_wake(hold=45)
    cam.coordinator.device_client.async_wake_camera.assert_awaited_once()
    cam.coordinator.device_client.async_keep_awake.assert_called_once_with(45.0)
    assert cam.coordinator.config_entry.async_create_background_task.called


async def test_wake_with_hold_zero_sends_the_wake_alone():
    cam = _battery_cam()
    await cam.async_wake(hold=0)
    cam.coordinator.device_client.async_keep_awake.assert_not_called()


async def test_sleep_calls_the_library_when_the_camera_is_idle():
    cam = _battery_cam()
    await cam.async_sleep()
    cam.coordinator.device_client.async_sleep_camera.assert_awaited_once()


async def test_sleep_is_refused_while_the_camera_streams():
    from homeassistant.exceptions import ServiceValidationError

    cam = _battery_cam()
    cam.coordinator.device_client._streaming_active = True
    with pytest.raises(ServiceValidationError):
        await cam.async_sleep()
    cam.coordinator.device_client.async_sleep_camera.assert_not_awaited()


async def test_wake_and_sleep_are_refused_on_a_mains_camera():
    from homeassistant.exceptions import ServiceValidationError

    cam = _battery_cam()
    cam.coordinator.device_client.is_battery_camera = False
    with pytest.raises(ServiceValidationError):
        await cam.async_wake()
    with pytest.raises(ServiceValidationError):
        await cam.async_sleep()


async def test_a_refused_wake_or_sleep_raises():
    from homeassistant.exceptions import ServiceValidationError

    cam = _battery_cam()
    cam.coordinator.device_client.async_wake_camera = AsyncMock(return_value=False)
    cam.coordinator.device_client.async_sleep_camera = AsyncMock(return_value=False)
    with pytest.raises(ServiceValidationError):
        await cam.async_wake()
    with pytest.raises(ServiceValidationError):
        await cam.async_sleep()


def _battery_cam_with_running_holds():
    """A battery camera whose keep-awake loops really run, each until it is
    cancelled, and the list of them: (seconds asked for, how it stands)."""
    cam = _battery_cam()
    holds: list[list] = []

    async def keep_awake(seconds):
        hold = [seconds, "running"]
        holds.append(hold)
        try:
            await asyncio.Event().wait()
        finally:
            hold[1] = "ended"

    cam.coordinator.device_client.async_keep_awake = keep_awake
    cam.coordinator.config_entry.async_create_background_task = (
        lambda hass, coro, name: asyncio.get_running_loop().create_task(coro, name=name)
    )
    return cam, holds


async def _let_the_holds_move():
    for _ in range(3):
        await asyncio.sleep(0)


async def _end_the_holds(holds):
    for task in asyncio.all_tasks():
        if task.get_name().startswith("aidot-keep-awake-"):
            task.cancel()
    await _let_the_holds_move()
    assert all(state == "ended" for _s, state in holds)


async def test_a_second_wake_replaces_the_hold_of_the_first():
    # Each wake used to add a renewal loop of its own, so a shorter hold
    # changed nothing and a retried wake renewed the camera several times over.
    cam, holds = _battery_cam_with_running_holds()
    await cam.async_wake(hold=300)
    await _let_the_holds_move()
    await cam.async_wake(hold=30)
    await _let_the_holds_move()
    assert holds == [[300.0, "ended"], [30.0, "running"]]
    await _end_the_holds(holds)


async def test_a_wake_without_a_hold_ends_an_earlier_hold():
    cam, holds = _battery_cam_with_running_holds()
    await cam.async_wake(hold=300)
    await _let_the_holds_move()
    await cam.async_wake(hold=0)
    await _let_the_holds_move()
    assert holds == [[300.0, "ended"]]


async def test_a_refused_wake_leaves_the_hold_that_is_running():
    from homeassistant.exceptions import ServiceValidationError

    cam, holds = _battery_cam_with_running_holds()
    await cam.async_wake(hold=300)
    await _let_the_holds_move()
    cam.coordinator.device_client.async_wake_camera = AsyncMock(return_value=False)
    with pytest.raises(ServiceValidationError):
        await cam.async_wake(hold=30)
    await _let_the_holds_move()
    assert holds == [[300.0, "running"]]
    await _end_the_holds(holds)


async def test_sleep_ends_the_hold_a_wake_started():
    # The renewals would otherwise keep the camera awake for the rest of the
    # hold, whatever the sleep request asked.
    cam, holds = _battery_cam_with_running_holds()
    await cam.async_wake(hold=300)
    await _let_the_holds_move()
    await cam.async_sleep()
    await _let_the_holds_move()
    assert holds == [[300.0, "ended"]]
    cam.coordinator.device_client.async_sleep_camera.assert_awaited_once()


async def test_a_sleep_refused_for_a_camera_in_use_leaves_the_hold():
    from homeassistant.exceptions import ServiceValidationError

    cam, holds = _battery_cam_with_running_holds()
    await cam.async_wake(hold=300)
    await _let_the_holds_move()
    cam._sd_playback_holds_slot = lambda: True
    with pytest.raises(ServiceValidationError):
        await cam.async_sleep()
    await _let_the_holds_move()
    assert holds == [[300.0, "running"]]
    await _end_the_holds(holds)


async def test_removing_the_camera_ends_its_hold():
    cam, holds = _battery_cam_with_running_holds()
    await cam.async_wake(hold=300)
    await _let_the_holds_move()
    await cam.async_will_remove_from_hass()
    await _let_the_holds_move()
    assert holds == [[300.0, "ended"]]


# --------------------------------------------------------------------------- #
# Deleting a card recording
# --------------------------------------------------------------------------- #
def _cam_with_card(records):
    from custom_components.aidot.sd_recordings import SdCache, sd_record_key

    cam = _make_camera()
    cam.coordinator.sd_cache = SdCache(
        records=list(records), thumbnails={sd_record_key(r): b"x" for r in records}
    )
    cam.coordinator.device_client.async_delete_sd_recordings = AsyncMock(
        return_value=True
    )
    cam.hass.config.path = lambda name: f"/config/{name}"
    # The coordinator's own delete, on the mock: it is the half that forgets
    # the recording.
    cam.coordinator._sd_lock = asyncio.Lock()
    cam.coordinator.async_delete_sd_recording = types.MethodType(
        AidotCameraUpdateCoordinator.async_delete_sd_recording, cam.coordinator
    )
    return cam


def _record(hour):
    from aidot_cameras.camera.sd_events import SdEvent

    return SdEvent(2026, 11, 9, hour, 5, 7, channel=0, event=2, status=0)


async def test_delete_by_key_asks_the_library_and_forgets_the_record():
    from custom_components.aidot.sd_recordings import sd_record_key

    r1, r2 = _record(14), _record(20)
    cam = _cam_with_card([r1, r2])
    await cam.async_delete_sd_recording(key=sd_record_key(r1))
    cam.coordinator.device_client.async_delete_sd_recordings.assert_awaited_once_with(
        [r1]
    )
    assert cam.coordinator.sd_cache.records == [r2]
    assert sd_record_key(r1) not in cam.coordinator.sd_cache.thumbnails


async def test_delete_forgets_the_record_in_the_list_held_when_the_camera_answers():
    """A listing that lands while the camera is deleting replaces the list.
    The recording has to go from that one, not from the one read before."""
    from custom_components.aidot.sd_recordings import SdCache, sd_record_key

    r1, r2, r3 = _record(14), _record(20), _record(22)
    cam = _cam_with_card([r1, r2])
    before = cam.coordinator.sd_cache
    fresh = SdCache(records=[r1, r2, r3], thumbnails={sd_record_key(r1): b"y"})

    async def _delete(records):
        cam.coordinator.sd_cache = fresh
        return True

    cam.coordinator.device_client.async_delete_sd_recordings = _delete
    await cam.async_delete_sd_recording(key=sd_record_key(r1))
    assert cam.coordinator.sd_cache is fresh
    assert fresh.records == [r2, r3]
    assert fresh.thumbnails == {}
    assert before.records == [r1, r2], "the replaced list is nobody's to edit"


async def test_delete_waits_for_a_listing_in_flight():
    from custom_components.aidot.sd_recordings import sd_record_key

    r1 = _record(14)
    cam = _cam_with_card([r1])
    delete = cam.coordinator.device_client.async_delete_sd_recordings
    await cam.coordinator._sd_lock.acquire()
    task = asyncio.ensure_future(cam.async_delete_sd_recording(key=sd_record_key(r1)))
    for _ in range(5):
        await asyncio.sleep(0)
    delete.assert_not_awaited()
    cam.coordinator._sd_lock.release()
    await task
    delete.assert_awaited_once_with([r1])
    assert cam.coordinator.sd_cache.records == []


async def test_delete_with_no_list_held_any_more_still_deletes():
    from custom_components.aidot.sd_recordings import sd_record_key

    r1 = _record(14)
    cam = _cam_with_card([r1])

    async def _delete(records):
        cam.coordinator.sd_cache = None
        return True

    cam.coordinator.device_client.async_delete_sd_recordings = _delete
    await cam.async_delete_sd_recording(key=sd_record_key(r1))
    assert cam.coordinator.sd_cache is None


async def test_delete_drops_the_fetched_copy_and_a_failed_delete_keeps_it():
    from homeassistant.exceptions import ServiceValidationError

    from custom_components.aidot.sd_proxy import drop_cached_recording
    from custom_components.aidot.sd_recordings import sd_record_key

    r1, r2 = _record(14), _record(20)
    cam = _cam_with_card([r1, r2])
    cam.hass.config.path = lambda name: f"/config/{name}"
    await cam.async_delete_sd_recording(key=sd_record_key(r1))
    cam.hass.async_add_executor_job.assert_awaited_once_with(
        drop_cached_recording,
        "/config/.cache/aidot/clips",
        "eeee4444ffff5555",
        sd_record_key(r1),
    )

    cam.hass.async_add_executor_job.reset_mock()
    cam.coordinator.device_client.async_delete_sd_recordings = AsyncMock(
        return_value=False
    )
    with pytest.raises(ServiceValidationError):
        await cam.async_delete_sd_recording(key=sd_record_key(r2))
    cam.hass.async_add_executor_job.assert_not_awaited()


async def test_delete_by_start_time_matches_to_the_second():
    from datetime import UTC, datetime

    r1 = _record(14)
    cam = _cam_with_card([r1])
    await cam.async_delete_sd_recording(
        started_at=datetime(2026, 11, 9, 14, 5, 7, tzinfo=UTC)
    )
    cam.coordinator.device_client.async_delete_sd_recordings.assert_awaited_once_with(
        [r1]
    )


async def test_delete_refusals_are_explained():
    from homeassistant.exceptions import ServiceValidationError

    r1 = _record(14)
    cam = _cam_with_card([r1])
    with pytest.raises(ServiceValidationError):
        await cam.async_delete_sd_recording(key="sd-nope")
    cam.coordinator.device_client.async_delete_sd_recordings = AsyncMock(
        return_value=None
    )
    with pytest.raises(ServiceValidationError):
        await cam.async_delete_sd_recording(
            started_at=__import__("datetime").datetime(
                2026, 11, 9, 14, 5, 7, tzinfo=__import__("datetime").UTC
            )
        )
    cam.coordinator.device_client.async_delete_sd_recordings = AsyncMock(
        return_value=False
    )
    with pytest.raises(ServiceValidationError):
        await cam.async_delete_sd_recording(
            started_at=__import__("datetime").datetime(
                2026, 11, 9, 14, 5, 7, tzinfo=__import__("datetime").UTC
            )
        )
    assert cam.coordinator.sd_cache.records == [r1], "a failed delete forgets nothing"


async def test_delete_is_refused_while_a_playback_holds_the_slot():
    from homeassistant.exceptions import ServiceValidationError

    r1 = _record(14)
    cam = _cam_with_card([r1])
    cam._sd_playback_holds_slot = lambda: True
    with pytest.raises(ServiceValidationError):
        await cam.async_delete_sd_recording(
            started_at=__import__("datetime").datetime(
                2026, 11, 9, 14, 5, 7, tzinfo=__import__("datetime").UTC
            )
        )
    cam.coordinator.device_client.async_delete_sd_recordings.assert_not_awaited()


async def test_delete_by_start_time_refuses_an_ambiguous_second():
    from datetime import UTC, datetime

    from aidot_cameras.camera.sd_events import SdEvent
    from homeassistant.exceptions import ServiceValidationError

    motion = SdEvent(2026, 11, 9, 14, 5, 7, channel=0, event=1, status=0)
    person = SdEvent(2026, 11, 9, 14, 5, 7, channel=0, event=4, status=0)
    cam = _cam_with_card([motion, person])
    with pytest.raises(ServiceValidationError):
        await cam.async_delete_sd_recording(
            started_at=datetime(2026, 11, 9, 14, 5, 7, tzinfo=UTC)
        )
    cam.coordinator.device_client.async_delete_sd_recordings.assert_not_awaited()


# --------------------------------------------------------------------------- #
# Availability and the camera's own controls
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("last_update_success", "data", "available"),
    [
        (True, SimpleNamespace(online=True), True),
        (True, SimpleNamespace(), True),  # no online flag: assume reachable
        (True, SimpleNamespace(online=False), False),
        (True, None, False),  # no poll has landed yet
        (False, SimpleNamespace(online=True), False),  # the cloud poll fails
    ],
)
def test_availability_follows_the_poll_and_the_camera(
    last_update_success, data, available
):
    cam = _make_camera()
    cam.coordinator.last_update_success = last_update_success
    cam.coordinator.data = data
    assert cam.available is available


async def test_a_home_assistant_error_from_the_library_passes_through_unchanged():
    from homeassistant.exceptions import HomeAssistantError

    cam = _make_camera()
    original = HomeAssistantError("already translated by the library caller")
    cam.coordinator.device_client.async_set_motion_detection = AsyncMock(
        side_effect=original
    )
    with pytest.raises(HomeAssistantError) as err:
        await cam.async_enable_motion_detection()
    assert err.value is original
    cam.coordinator.async_update_listeners.assert_not_called()


# --------------------------------------------------------------------------- #
# A card recording holds the media slot
# --------------------------------------------------------------------------- #
def _cam_with_slot_held(components):
    from custom_components.aidot.coordinator import SLOT_SD

    cam = _make_camera(stream_rtsp_url=None)
    cam._setup_complete = True
    cam.coordinator.media_slot_owner = SLOT_SD
    cam._sdes_has_no_go2rtc = AsyncMock(return_value=False)
    cam._push_serve_url = AsyncMock(return_value="rtsp://go2rtc/x")
    cam.hass.config.components = components
    return cam


async def test_a_playing_card_recording_keeps_the_view_from_opening_a_session():
    # With go2rtc's provider loaded, a URL that fails locally keeps the
    # provider from tearing down every camera's session (see stream_source).
    cam = _cam_with_slot_held({"go2rtc"})
    assert await cam._resolve_stream_source() == "rtsp://go2rtc/x"
    cam.coordinator.device_client.start_keepalive.assert_not_called()


async def test_a_playing_card_recording_without_go2rtc_answers_no_stream():
    cam = _cam_with_slot_held(set())
    assert await cam._resolve_stream_source() is None
    cam.coordinator.device_client.start_keepalive.assert_not_called()
    cam._push_serve_url.assert_not_awaited()


async def test_yielding_the_slot_stops_the_live_session_and_says_why():
    cam = _make_camera()
    cam.async_write_ha_state = MagicMock()
    cam.coordinator.device_client.async_stop_streaming = AsyncMock()
    await cam._yield_slot_to_sd_playback()
    cam.coordinator.device_client.async_stop_streaming.assert_awaited_once()
    assert cam.extra_state_attributes == {
        "stream_status": "Playing a recording from the SD card"
    }


def test_a_motion_event_while_a_pre_connect_is_opening_starts_no_second_one():
    cam = _make_camera(
        is_battery=False, stream_rtsp_url=None, options={CONF_MOTION_PREWARM: True}
    )
    running = MagicMock()
    running.done.return_value = False
    cam._prewarm_task = running
    cam._on_motion_prewarm({"id": "evt"})
    cam.coordinator.spawn_entry_task.assert_not_called()
    assert cam._prewarm_task is running


# --------------------------------------------------------------------------- #
# Waiting for the local serve
# --------------------------------------------------------------------------- #
def test_the_serve_probe_tells_a_listening_port_from_a_free_one(socket_enabled):
    import socket

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        assert AidotCamera._serve_port_listening(port) is True
    finally:
        listener.close()
    # Closed, the port binds cleanly again: nothing is listening.
    assert AidotCamera._serve_port_listening(port) is False


async def test_waiting_for_the_serve_returns_as_soon_as_it_listens():
    cam = _make_camera()
    answers = [False, False, True]
    cam.hass.async_add_executor_job = AsyncMock(side_effect=answers)
    with patch.object(camera_mod.asyncio, "sleep", AsyncMock()) as sleep:
        assert await cam._await_serve_listening(18736, timeout=60.0) is True
    assert cam.hass.async_add_executor_job.await_count == 3
    assert sleep.await_count == 2
    probe, port = cam.hass.async_add_executor_job.await_args.args
    assert probe == cam._serve_port_listening and port == 18736


async def test_waiting_for_the_serve_gives_up_at_the_timeout():
    cam = _make_camera()
    cam.hass.async_add_executor_job = AsyncMock(return_value=False)
    assert await cam._await_serve_listening(18736, timeout=0.0) is False
    cam.hass.async_add_executor_job.assert_awaited_once()


async def test_a_pulled_view_hands_over_the_url_when_the_ready_wait_fails():
    # The library's readiness wait is a courtesy: an error in it must not cost
    # the view its URL (HA's stream worker retries a refusal).
    cam = _make_camera(is_sdes=False, stream_rtsp_url=None)
    cam._setup_complete = True
    cam._publish_to_go2rtc = AsyncMock(return_value="rtsp://go2rtc/x")
    cam.coordinator.device_client.async_wait_serve_ready = AsyncMock(
        side_effect=RuntimeError("serve died")
    )
    with patch.object(camera_mod, "_GO2RTC_ENABLED", False):
        assert await cam.stream_source() == "rtsp://go2rtc/x"
    cam.coordinator.device_client.async_wait_serve_ready.assert_awaited_once()


def test_a_go2rtc_issue_that_cannot_be_written_does_not_fail_registration(caplog):
    import logging

    caplog.set_level(logging.DEBUG, logger=camera_mod.__name__)
    with patch(
        "homeassistant.helpers.issue_registry.async_create_issue",
        side_effect=KeyError("issue registry not loaded"),
    ):
        camera_mod._note_go2rtc_rejection(MagicMock(), "aidot_x", rejected=True)
    assert "could not update the go2rtc repair issue" in caplog.text


async def test_setup_lends_a_card_playback_the_live_session_controls():
    """A card playback holds the camera's one media slot: setup hands the
    coordinator the calls that stop the live view, tell whether it was warm,
    and warm it again afterwards; removal takes back what setup started."""
    cam = _make_camera(is_battery=False)
    cam._prefetch_thumbnail = AsyncMock()
    removed: list = []
    cam.async_on_remove = MagicMock(side_effect=removed.append)

    def _create_task(coro, *args, **kwargs):
        coro.close()
        return MagicMock(name="task")

    cam.hass.async_create_task = MagicMock(side_effect=_create_task)
    cam.hass.async_create_background_task = MagicMock(side_effect=_create_task)
    cam.coordinator.spawn_entry_task = MagicMock(
        side_effect=lambda coro, name: _create_task(coro)
    )
    with (
        patch(
            "custom_components.aidot.camera.CoordinatorEntity.async_added_to_hass",
            new=AsyncMock(),
        ),
        patch(
            "custom_components.aidot.camera.async_track_time_interval",
            return_value=lambda: None,
        ),
    ):
        await cam.async_added_to_hass()

    lent = cam.coordinator.register_live_controls.call_args.kwargs
    assert lent["stop"] == cam._yield_slot_to_sd_playback
    assert lent["rewarm"] == cam._rewarm_after_sd_playback
    assert lent["end"] == cam._stop_publishing_session
    dc = cam.coordinator.device_client
    dc.stream_rtsp_url = None
    assert lent["is_warm"]() is False
    dc.stream_rtsp_url = "rtsp://go2rtc/x"
    assert lent["is_warm"]() is True

    # Removal also cancels a motion pre-connect still opening.
    cam._prewarm_task = MagicMock(name="pre-connect")
    for cb in removed:
        cb()
    cam._prewarm_task.cancel.assert_called_once()


@pytest.mark.parametrize("warm", [True, False])
async def test_after_a_card_playback_the_view_is_warmed_only_if_it_was(warm):
    cam = _make_camera()
    cam.async_write_ha_state = MagicMock()
    cam._prewarm_stream = AsyncMock(return_value=True)
    cam._set_stream_status("Playing a recording from the SD card")
    await cam._rewarm_after_sd_playback(warm)
    assert cam.extra_state_attributes is None  # the playback status is cleared
    assert cam._prewarm_stream.await_count == (1 if warm else 0)
