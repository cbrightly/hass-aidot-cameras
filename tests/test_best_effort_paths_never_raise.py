"""Best-effort steps that must not take their caller down when they fail.

Setup goes on without the camera's unbind watch or its certificate-issue
watch, a card listing without its thumbnails, diagnostics without a version
or a stream's stats, the shutdown stop and the codec probe without raising.
Each failure is noted in the log and the step reports "nothing" instead.
"""

from __future__ import annotations

import logging
import sys
import types
from unittest.mock import AsyncMock, MagicMock, patch

from aidot_cameras.camera.sd_events import SdEvent
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.aidot import _async_stop_cameras_at_shutdown
from custom_components.aidot import coordinator as coord_mod
from custom_components.aidot import diagnostics
from custom_components.aidot.const import DOMAIN

from .test_account_refresh import _camera_client


@pytest.fixture
async def camera(hass):
    entry = MockConfigEntry(domain=DOMAIN, data={"id": "u"})
    entry.add_to_hass(hass)
    dc = _camera_client()
    dc.async_start_motion_polling = AsyncMock()
    dc.async_watch_unbind = AsyncMock()
    dc.async_watch_events = AsyncMock()
    dc.async_watch_attributes = AsyncMock()
    return coord_mod.AidotCameraUpdateCoordinator(hass, entry, dc, MagicMock())


async def test_setup_goes_on_without_the_unbind_watch(camera, caplog):
    caplog.set_level(logging.DEBUG, logger="custom_components.aidot")
    dc = camera.device_client
    dc.async_watch_unbind.side_effect = RuntimeError("no MQTT")
    await camera._async_setup()
    dc.async_start_motion_polling.assert_awaited_once()
    # The event watch after it is still started.
    dc.async_watch_events.assert_awaited_once_with(dc.poke_motion_poll)
    assert "unbind watch unavailable" in caplog.text


async def test_what_the_camera_reports_reaches_its_entities(camera):
    await camera._async_setup()
    watch = camera.device_client.async_watch_attributes
    watch.assert_awaited_once_with(camera.async_update_listeners)


async def test_setup_goes_on_without_the_attribute_watch(camera, caplog):
    caplog.set_level(logging.DEBUG, logger="custom_components.aidot")
    camera.device_client.async_watch_attributes.side_effect = RuntimeError("no MQTT")
    await camera._async_setup()
    assert "attribute watch unavailable" in caplog.text


async def test_setup_goes_on_without_the_event_watch(camera, caplog):
    caplog.set_level(logging.DEBUG, logger="custom_components.aidot")
    camera.device_client.async_watch_events.side_effect = RuntimeError("no MQTT")
    await camera._async_setup()
    camera.device_client.async_watch_unbind.assert_awaited_once()
    assert "event watch unavailable" in caplog.text


async def test_setup_goes_on_without_the_certificate_issue_watch(camera, caplog):
    caplog.set_level(logging.DEBUG, logger="custom_components.aidot")
    with patch.object(
        coord_mod.pin_issue, "watch", side_effect=RuntimeError("no health")
    ):
        await camera._async_setup()
    assert camera._pin_issue_unsub is None
    camera.device_client.async_watch_unbind.assert_awaited_once()
    assert "DTLS certificate issue watch unavailable" in caplog.text


async def test_a_listing_keeps_its_records_when_the_thumbnails_fail(camera, caplog):
    caplog.set_level(logging.DEBUG, logger="custom_components.aidot")
    camera.device_client.async_get_sd_thumbnails = AsyncMock(
        side_effect=TimeoutError("camera went quiet")
    )
    record = SdEvent(2026, 12, 1, 8, 30, 0, 0, 1, 0)
    assert await camera._async_sd_thumbnails(camera.device_client, [record]) == {}
    assert "card thumbnails unavailable" in caplog.text


def test_a_version_that_cannot_be_read_is_reported_as_none(monkeypatch):
    def _broken(name):
        raise ValueError("bad metadata")

    monkeypatch.setattr("importlib.metadata.version", _broken)
    versions = diagnostics._package_versions(("python-aidot-cameras",))
    assert versions["python-aidot-cameras"] is None


def test_an_unreadable_upstream_shape_is_reported_as_none(monkeypatch):
    # A library without the attribute: the import itself fails.
    monkeypatch.setitem(
        sys.modules, "aidot_cameras._upstream", types.ModuleType("stand_in")
    )
    assert diagnostics._package_versions(())["upstream_shape"] is None


async def test_stream_stats_that_fail_are_reported_as_none():
    session = MagicMock()
    session.get_stats = AsyncMock(side_effect=ConnectionError("closed"))
    device_client = MagicMock(_stream_session=session)
    assert await diagnostics._stream_health(device_client) is None


async def test_a_shutdown_stop_that_fails_is_logged_not_raised(caplog):
    with patch(
        "custom_components.aidot.async_stop_cameras",
        AsyncMock(side_effect=RuntimeError("boom")),
    ):
        await _async_stop_cameras_at_shutdown(MagicMock(camera_coordinators={}))
    assert "could not stop the cameras at shutdown" in caplog.text


async def test_setup_goes_on_when_the_codec_probe_fails(hass, caplog):
    from custom_components.aidot import async_setup_entry

    caplog.set_level(logging.DEBUG, logger="custom_components.aidot")
    entry = MockConfigEntry(domain=DOMAIN, data={"id": "u"}, options={})
    entry.add_to_hass(hass)
    manager = MagicMock()
    manager.async_config_entry_first_refresh = AsyncMock()
    with (
        patch(
            "custom_components.aidot.AidotDeviceManagerCoordinator",
            return_value=manager,
        ),
        patch("custom_components.aidot.AidotMotionNotifier"),
        patch.object(hass.config_entries, "async_forward_entry_setups", AsyncMock()),
        patch(
            "aidot_cameras.camera.hwaccel.probe_decoder",
            side_effect=OSError("no ffmpeg"),
        ),
    ):
        assert await async_setup_entry(hass, entry) is True
        await hass.async_block_till_done()
    assert "codec detection unavailable" in caplog.text
