"""Home Assistant's "Preload camera stream" on our cameras.

Home Assistant's go2rtc provider applies the option when it is given the camera
and when the option is changed. At a start nothing publishes yet, go2rtc
refuses the preload's reader (HTTP 500, seen with go2rtc 1.9.14 on loopback),
and nothing asks again: an error in the log and no preload. The integration has
the option applied once the camera can be read instead.

A preload is a viewer that never leaves, so a battery camera gets none: the
option is switched back off.
"""

import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components.camera.const import DATA_CAMERA_PREFS
from homeassistant.components.camera.prefs import CameraPreferences
from homeassistant.components.camera.webrtc import DATA_WEBRTC_PROVIDERS
from homeassistant.core import CoreState
from homeassistant.exceptions import HomeAssistantError

from custom_components.aidot import camera as camera_mod

from .test_camera import _make_camera

ENTITY = "camera.test_cam"
RTSP = "rtsp://127.0.0.1:18554/aidot_x"


class _Refused(Exception):
    """go2rtc's answer to a preload of a stream nobody publishes."""


class _Provider:
    """Home Assistant's go2rtc provider as far as preload goes
    (go2rtc/__init__.py ``_update_preload_stream``)."""

    def __init__(self, hass, *, accepts=True) -> None:
        self.hass = hass
        self.accepts = accepts
        self.preloaded = False
        self.asked = 0

    def async_is_supported(self, source) -> bool:
        return source.startswith("rtsp")

    async def _update(self, camera) -> None:
        prefs = await self.hass.data[DATA_CAMERA_PREFS].get_dynamic_stream_settings(
            camera.entity_id
        )
        if prefs.preload_stream == self.preloaded:
            return
        if not prefs.preload_stream:
            self.preloaded = False
            return
        self.asked += 1
        await camera.stream_source()
        accepts = self.accepts() if callable(self.accepts) else self.accepts
        if not accepts:
            raise _Refused
        self.preloaded = True

    async def async_register_camera(self, camera) -> None:
        await self._update(camera)

    async def async_unregister_camera(self, camera) -> None:
        self.preloaded = False

    async_on_camera_prefs_update = async_register_camera


class _OldProvider(_Provider):
    """A provider of the oldest supported Home Assistant: not told of it."""

    async_on_camera_prefs_update = property()  # hasattr is False

    async def async_register_camera(self, camera) -> None:
        pass


async def _camera(hass, *, preload=True, provider=_Provider, accepts=True, **kwargs):
    """A camera of a running Home Assistant, with its real preferences."""
    prefs = CameraPreferences(hass)
    prefs._store = MagicMock(async_save=AsyncMock())
    prefs._preload_prefs = {}
    await prefs.async_update(ENTITY, preload_stream=preload)
    hass.data[DATA_CAMERA_PREFS] = prefs

    cam = _make_camera(stream_rtsp_url=None, **kwargs)
    cam.hass = hass
    cam.entity_id = ENTITY
    cam.coordinator.data = None
    cam.coordinator.device_client.cloud_reports_offline = False
    cam.coordinator.media_slot_owner = None
    cam.async_write_ha_state = MagicMock()
    cam._setup_complete = True
    cam._resolve_stream_source = AsyncMock(return_value=RTSP)
    cam.coordinator.spawn_entry_task = lambda coro, name: hass.async_create_task(coro)
    made = provider(hass, accepts=accepts)
    hass.data[DATA_WEBRTC_PROVIDERS] = {made}
    return cam, made, prefs


async def _preload_pref(prefs) -> bool:
    return (await prefs.get_dynamic_stream_settings(ENTITY)).preload_stream


@pytest.fixture
def no_wait():
    with patch.object(camera_mod.asyncio, "sleep", AsyncMock()) as sleep:
        yield sleep


# --------------------------------------------------------------------------- #
# mains                                                                        #
# --------------------------------------------------------------------------- #


async def test_a_start_asks_for_no_preload_before_there_is_a_stream(hass, caplog):
    cam, provider, prefs = await _camera(hass, accepts=False)
    cam._setup_complete = False
    await cam.async_refresh_providers(write_state=False)
    assert cam._webrtc_provider is provider
    assert provider.asked == 0
    assert await _preload_pref(prefs) is True, "the option itself is left alone"
    assert cam._preload_task is None, "the start-up warm-up is what applies it"
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


async def test_the_start_up_warm_up_has_it_applied_afterwards(hass, no_wait):
    cam, provider, _ = await _camera(hass)
    cam._webrtc_provider = provider
    warmed = []
    provider.accepts = lambda: bool(warmed)
    cam._prewarm_stream = AsyncMock(side_effect=lambda: warmed.append(True))
    await cam._startup_prewarm()
    cam._prewarm_stream.assert_awaited_once()
    assert provider.preloaded
    assert provider.asked == 1


async def test_it_is_applied_with_the_start_up_warm_up_switched_off(hass, no_wait):
    """One camera's own option, against one for all of them."""
    cam, provider, _ = await _camera(hass, options={"startup_prewarm": False})
    cam._webrtc_provider = provider
    cam._prewarm_stream = AsyncMock()
    await cam._startup_prewarm()
    cam._prewarm_stream.assert_not_awaited()
    assert provider.preloaded


async def test_with_the_option_off_the_provider_is_not_asked(hass, no_wait):
    cam, provider, _ = await _camera(hass, preload=False)
    cam._webrtc_provider = provider
    provider.async_on_camera_prefs_update = AsyncMock()
    cam._prewarm_stream = AsyncMock()
    await cam._startup_prewarm()
    provider.async_on_camera_prefs_update.assert_not_awaited()


async def test_an_open_that_brought_no_picture_is_tried_again(hass, no_wait, caplog):
    answers = iter([False, True])
    cam, provider, _ = await _camera(hass, accepts=lambda: next(answers))
    cam._webrtc_provider = provider
    await cam._apply_preload()
    assert provider.preloaded
    no_wait.assert_awaited_once_with(camera_mod._PRELOAD_RETRY_S)
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


async def test_it_gives_up_and_says_so_once(hass, no_wait, caplog):
    cam, provider, _ = await _camera(hass, accepts=False)
    cam._webrtc_provider = provider
    await cam._apply_preload()
    assert provider.asked == camera_mod._PRELOAD_TRIES
    said = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(said) == 1 and "preload" in said[0].getMessage()


async def test_switched_off_while_it_waits_ends_it(hass, caplog):
    cam, provider, prefs = await _camera(hass, accepts=False)
    cam._webrtc_provider = provider

    async def _off(_delay):
        await prefs.async_update(ENTITY, preload_stream=False)

    with patch.object(camera_mod.asyncio, "sleep", _off):
        await cam._apply_preload()
    assert provider.asked == 1
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


async def test_an_offline_or_switched_off_camera_is_not_opened(hass, no_wait):
    cam, provider, _ = await _camera(hass)
    cam._webrtc_provider = provider
    cam.coordinator.device_client.cloud_reports_offline = True
    await cam._apply_preload()
    cam.coordinator.device_client.cloud_reports_offline = False
    cam.coordinator.data = SimpleNamespace(powered=False)
    await cam._apply_preload()
    assert provider.asked == 0


async def test_a_card_recording_keeps_the_slot(hass, no_wait):
    cam, provider, _ = await _camera(hass)
    cam._webrtc_provider = provider
    cam.coordinator.media_slot_owner = camera_mod.SLOT_SD
    await cam._apply_preload()
    assert provider.asked == 0


async def test_a_home_assistant_whose_provider_is_not_told_is_left_alone(
    hass, no_wait, caplog
):
    cam, provider, _ = await _camera(hass, provider=_OldProvider)
    cam._webrtc_provider = provider
    await cam._apply_preload()
    cam._webrtc_provider = None
    await cam._apply_preload()
    no_wait.assert_not_awaited()
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


async def test_a_go2rtc_reload_has_it_applied_to_the_new_provider(hass):
    hass.set_state(CoreState.running)
    cam, provider, _ = await _camera(hass)
    cam._webrtc_provider = _Provider(hass)
    await cam.async_refresh_providers(write_state=False)
    assert cam._preload_task is not None
    await cam._preload_task
    assert provider.preloaded


async def test_the_refresh_gives_the_option_back_when_it_fails(hass):
    cam, provider, prefs = await _camera(hass)
    provider.async_is_supported = MagicMock(side_effect=RuntimeError)
    with pytest.raises(RuntimeError):
        await cam.async_refresh_providers(write_state=False)
    assert await _preload_pref(prefs) is True


# --------------------------------------------------------------------------- #
# battery                                                                      #
# --------------------------------------------------------------------------- #


async def test_a_battery_camera_s_option_is_off_again_before_anything_starts(
    hass, caplog
):
    """Home Assistant opens an HLS stream that never idles for every camera
    with the option on, right after a start: it must find it off."""
    cam, provider, prefs = await _camera(hass, is_battery=True)
    cam._setup_complete = False
    await cam.async_refresh_providers(write_state=False)
    assert await _preload_pref(prefs) is False
    assert prefs._preload_prefs[ENTITY] == {"preload_stream": False}
    assert provider.asked == 0
    assert "battery" in caplog.text


async def test_switching_it_on_for_a_battery_camera_is_refused(hass):
    """The provider asks for the source to preload, and is told why not."""
    cam, provider, prefs = await _camera(hass, is_battery=True, preload=False)
    cam._webrtc_provider = provider
    await prefs.async_update(ENTITY, preload_stream=True)
    with pytest.raises(HomeAssistantError, match="battery"):
        await provider.async_on_camera_prefs_update(cam)
    assert not provider.preloaded
    assert await _preload_pref(prefs) is False
    cam._resolve_stream_source.assert_not_awaited()
    # And the next to ask is a viewer.
    assert await cam.stream_source() == RTSP


async def test_a_viewer_is_served_where_the_provider_is_not_told(hass):
    cam, provider, prefs = await _camera(hass, is_battery=True, provider=_OldProvider)
    cam._webrtc_provider = provider
    assert await cam.stream_source() == RTSP
    assert await _preload_pref(prefs) is False


async def test_the_hls_view_is_served_with_the_option_off(hass):
    cam, provider, prefs = await _camera(hass, is_battery=True)
    cam._webrtc_provider = provider
    token = camera_mod._STREAM_SOURCE_HLS.set(True)
    try:
        assert (await cam.stream_source()).startswith(("rtsp", "http"))
    finally:
        camera_mod._STREAM_SOURCE_HLS.reset(token)
    assert await _preload_pref(prefs) is False


async def test_the_watchdog_catches_one_switched_on_during_an_hls_view(hass):
    cam, _, prefs = await _camera(hass, is_battery=True, provider=_OldProvider)
    await cam._evict_stale_stream()
    assert await _preload_pref(prefs) is False


async def test_the_start_up_preload_never_reaches_a_battery_camera(hass, no_wait):
    cam, provider, _ = await _camera(hass, is_battery=True)
    cam._webrtc_provider = provider
    await cam._startup_prewarm()
    await cam._apply_preload()
    assert provider.asked == 0


async def test_a_mains_camera_s_option_is_never_touched(hass):
    cam, provider, prefs = await _camera(hass)
    cam._webrtc_provider = provider
    assert await cam.stream_source() == RTSP
    await cam._evict_stale_stream()
    assert await _preload_pref(prefs) is True
