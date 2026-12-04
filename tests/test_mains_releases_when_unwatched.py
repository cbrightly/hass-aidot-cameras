"""An unwatched mains camera is let go instead of held for good.

The warm-hold default used to be 0 (never release), and the start-up warm-up
opened every mains camera after each restart, so every mains camera was held
around the clock with nobody watching. A camera serves a limited number of
viewers at once, across every app and device, so that session could keep the
AiDot app or an Alexa screen from connecting. The default is now a short
positive window, and 0 still means never release for an owner who chose it.
"""

import logging
from unittest.mock import AsyncMock

from custom_components.aidot.camera import (
    _log_warm_hold_setting,
    _release_note,
    warm_hold_holds_cameras,
)
from custom_components.aidot.const import (
    CONF_MAINS_IDLE_S,
    CONF_STARTUP_PREWARM,
    DEFAULT_MAINS_IDLE_S,
)

from .test_camera import _make_camera


def test_the_default_releases_an_unwatched_mains_camera():
    assert DEFAULT_MAINS_IDLE_S > 0
    # Short, so another client gets the camera soon after a view closes.
    assert DEFAULT_MAINS_IDLE_S <= 60


async def test_a_mains_view_passes_the_default_window():
    cam = _make_camera(is_battery=False, is_sdes=False, stream_rtsp_url=None)
    cam._setup_complete = True
    cam._publish_to_go2rtc = AsyncMock(return_value="rtsp://go2rtc/x")
    await cam.stream_source()
    dc = cam.coordinator.device_client
    dc.start_keepalive.assert_awaited_once()
    assert dc.start_keepalive.await_args.kwargs["stream_idle_s"] == float(
        DEFAULT_MAINS_IDLE_S
    )


async def test_the_startup_warm_up_passes_the_default_window():
    """A warm-up has no viewer, so the window (after the library's start-up
    grace) is what lets the camera go again."""
    cam = _make_camera(is_battery=False, stream_rtsp_url=None)
    cam._publish_to_go2rtc = AsyncMock(return_value="rtsp://go2rtc/x")
    await cam._prewarm_stream()
    dc = cam.coordinator.device_client
    dc.start_keepalive.assert_awaited_once()
    assert dc.start_keepalive.await_args.kwargs["stream_idle_s"] == float(
        DEFAULT_MAINS_IDLE_S
    )


async def test_an_owner_who_chose_never_release_keeps_it():
    cam = _make_camera(
        is_battery=False,
        is_sdes=False,
        stream_rtsp_url=None,
        options={CONF_MAINS_IDLE_S: 0},
    )
    cam._setup_complete = True
    cam._publish_to_go2rtc = AsyncMock(return_value="rtsp://go2rtc/x")
    await cam.stream_source()
    dc = cam.coordinator.device_client
    assert dc.start_keepalive.await_args.kwargs["stream_idle_s"] == 0.0


# --------------------------------------------------------------------------- #
# The release itself: the library's policy, with this integration's window.
#
# The integration only chooses the window; the library's serve loops ask
# go2rtc who is watching and decide. These pin that decision for the window
# the integration now passes, so a library change that stops releasing an
# unwatched mains camera fails here, not on a Fire TV.
# --------------------------------------------------------------------------- #
def _release_due(present, last_viewer, now, *, viewer_seen):
    from aidot_cameras.camera.protocol import (
        _idle_release_due,
        _stream_startup_grace_s,
    )

    return _idle_release_due(
        present,
        last_viewer,
        now,
        float(DEFAULT_MAINS_IDLE_S),
        battery=False,
        viewer_seen=viewer_seen,
        startup_grace_s=_stream_startup_grace_s(),
    )


def _grace() -> float:
    from aidot_cameras.camera.protocol import _stream_startup_grace_s

    return _stream_startup_grace_s()


def test_a_warm_up_nobody_opens_is_released_after_the_start_up_grace():
    # Opened at t=0 with no viewer ever: held through the grace, then let go.
    grace = max(_grace(), float(DEFAULT_MAINS_IDLE_S))
    assert not _release_due(False, 0.0, grace - 1, viewer_seen=False)
    assert _release_due(False, 0.0, grace + 1, viewer_seen=False)


def test_a_camera_someone_is_watching_is_never_released():
    # go2rtc reports a consumer: held however long it has been open.
    assert not _release_due(True, 0.0, 24 * 3600.0, viewer_seen=True)


def test_a_camera_is_released_soon_after_its_last_viewer_leaves():
    left = 1000.0
    window = float(DEFAULT_MAINS_IDLE_S)
    assert not _release_due(False, left, left + window - 1, viewer_seen=True)
    assert _release_due(False, left, left + window + 1, viewer_seen=True)


def test_an_unreachable_go2rtc_never_releases_a_mains_camera():
    """The limit of the fix: with no answer from go2rtc the viewer state is
    unknown, and an unknown viewer never releases a mains camera (so a live
    view is never cut on a guess). The open's log line says how to read it."""
    assert not _release_due(None, 0.0, 24 * 3600.0, viewer_seen=False)


async def test_go2rtc_with_no_consumers_counts_as_unwatched(monkeypatch):
    from aidot_cameras.camera.go2rtc import Go2rtcClient

    client = Go2rtcClient(object(), "http://go2rtc.invalid:1984")

    async def _streams(answer):
        return answer

    # go2rtc reports null rather than [] when a stream has no consumers.
    monkeypatch.setattr(
        client, "list_streams", lambda: _streams({"cam": {"consumers": None}})
    )
    assert await client.viewer_count("cam") == 0
    monkeypatch.setattr(
        client, "list_streams", lambda: _streams({"cam": {"consumers": [{}]}})
    )
    assert await client.viewer_count("cam") == 1
    # Unreachable (the client answers an empty dict) or no such stream: unknown.
    monkeypatch.setattr(client, "list_streams", lambda: _streams({}))
    assert await client.viewer_count("cam") is None


# --------------------------------------------------------------------------- #
# What the log says, so a release can be confirmed on real cameras.
# --------------------------------------------------------------------------- #
async def test_a_view_logs_when_its_session_will_be_released(caplog):
    caplog.set_level(logging.INFO, logger="custom_components.aidot.camera")
    cam = _make_camera(is_battery=False, is_sdes=False, stream_rtsp_url=None)
    cam._setup_complete = True
    cam._publish_to_go2rtc = AsyncMock(return_value="rtsp://go2rtc/x")
    await cam.stream_source()
    assert (
        f"opening a live session for a view; released {DEFAULT_MAINS_IDLE_S} s"
        " after go2rtc reports no viewer"
    ) in caplog.text


async def test_a_warm_up_logs_that_nobody_is_watching_yet(caplog):
    caplog.set_level(logging.INFO, logger="custom_components.aidot.camera")
    cam = _make_camera(is_battery=False, stream_rtsp_url=None)
    cam._publish_to_go2rtc = AsyncMock(return_value="rtsp://go2rtc/x")
    await cam._prewarm_stream()
    assert "opening a live session for a warm-up with no viewer yet" in caplog.text


def test_the_release_note_for_each_window():
    assert _release_note(30.0) == "released 30 s after go2rtc reports no viewer"
    assert _release_note(0.0) == "never released (mains camera warm-hold is 0)"
    assert "AIDOT_STREAM_IDLE_S" in _release_note(None)


def test_a_stored_zero_is_reported_once_at_setup(caplog):
    caplog.set_level(logging.INFO, logger="custom_components.aidot.camera")
    _log_warm_hold_setting({CONF_MAINS_IDLE_S: 0})
    assert "Mains camera warm-hold is 0" in caplog.text
    assert "including every mains camera at start-up" in caplog.text


def test_a_stored_zero_without_the_warm_up_says_so(caplog):
    caplog.set_level(logging.INFO, logger="custom_components.aidot.camera")
    _log_warm_hold_setting({CONF_MAINS_IDLE_S: 0, CONF_STARTUP_PREWARM: False})
    assert "Mains camera warm-hold is 0" in caplog.text
    assert "start-up" not in caplog.text


def test_the_default_and_a_positive_window_log_nothing(caplog):
    caplog.set_level(logging.INFO, logger="custom_components.aidot.camera")
    _log_warm_hold_setting({})
    _log_warm_hold_setting({CONF_MAINS_IDLE_S: 120})
    assert "warm-hold is 0" not in caplog.text
    assert not warm_hold_holds_cameras({})
    assert warm_hold_holds_cameras({CONF_MAINS_IDLE_S: 0})
    assert not warm_hold_holds_cameras({CONF_MAINS_IDLE_S: "bad"})


async def test_setup_reports_a_stored_zero(monkeypatch, caplog):
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from custom_components.aidot import camera

    caplog.set_level(logging.INFO, logger="custom_components.aidot.camera")
    monkeypatch.setattr(camera, "async_add_when_discovered", lambda _e, _a: None)
    monkeypatch.setattr(camera.entity_platform, "async_get_current_platform", MagicMock)
    entry = SimpleNamespace(
        runtime_data=SimpleNamespace(camera_coordinators={}),
        options={CONF_MAINS_IDLE_S: 0},
    )
    await camera.async_setup_entry(MagicMock(), entry, lambda _new: None)
    assert "Mains camera warm-hold is 0" in caplog.text
