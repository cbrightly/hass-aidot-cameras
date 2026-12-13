"""Each camera's speaker as a media player (media_player.py, talk.py).

tts.speak, announcements and the media browser play through a camera by the
same path as the aidot.talk action: resolve, transcode to 8 kHz mono, stream
over the session's audio channel.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from aidot_cameras.camera.constants import TALK_PCM_FRAME_BYTES
from aidot_cameras.camera.models import CameraStatusData
from homeassistant.components.media_player import (
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.exceptions import ServiceValidationError

from custom_components.aidot import PLATFORMS, media_player, talk


def _speaker(volume=None, powered=None):
    status = CameraStatusData()
    status.speaker_volume = volume
    status.powered = powered
    coordinator = MagicMock()
    coordinator.data = status
    coordinator.device_client.info = SimpleNamespace(
        dev_id="cam1", model_id="A000088.x", mac="", name="Cam", hw_version=""
    )
    sp = media_player.AidotCameraSpeaker.__new__(media_player.AidotCameraSpeaker)
    sp.coordinator = coordinator
    sp._speaking = False
    sp.hass = MagicMock()
    sp.entity_id = "media_player.cam_speaker"
    sp.async_write_ha_state = MagicMock()
    sp._attr_name = "Cam Speaker"  # no platform here to resolve the name from
    return sp


def test_the_platform_is_set_up():
    assert "media_player" in [str(p) for p in PLATFORMS]


def test_idle_off_and_playing():
    assert _speaker().state is MediaPlayerState.IDLE
    assert _speaker(powered=False).state is MediaPlayerState.OFF
    sp = _speaker()
    sp._speaking = True
    assert sp.state is MediaPlayerState.PLAYING


def test_volume_only_where_the_camera_reports_one():
    assert not _speaker().supported_features & MediaPlayerEntityFeature.VOLUME_SET
    sp = _speaker(volume=60)
    assert sp.supported_features & MediaPlayerEntityFeature.VOLUME_SET
    assert sp.volume_level == 0.6
    for flag in ("PLAY_MEDIA", "BROWSE_MEDIA", "MEDIA_ANNOUNCE"):
        assert sp.supported_features & getattr(MediaPlayerEntityFeature, flag)


async def test_setting_the_volume_sets_the_cameras_speaker_volume():
    sp = _speaker(volume=60)
    sp.coordinator.device_client.async_set_speaker_volume = AsyncMock(return_value=True)
    await sp.async_set_volume_level(0.35)
    sp.coordinator.device_client.async_set_speaker_volume.assert_awaited_once_with(35)


async def test_playing_goes_through_talk_and_says_it_is_playing(monkeypatch):
    sp = _speaker()
    seen = []

    async def fake_speak(hass, dc, media, *, max_seconds, entity_id):
        seen.append((media, max_seconds, entity_id, sp.state))

    monkeypatch.setattr(talk, "speak", fake_speak)
    await sp.async_play_media("music", "media-source://tts/x?message=hi")
    assert seen == [
        (
            "media-source://tts/x?message=hi",
            media_player.MAX_SECONDS,
            "media_player.cam_speaker",
            MediaPlayerState.PLAYING,
        )
    ]
    assert sp.state is MediaPlayerState.IDLE


async def test_a_failed_play_still_ends_idle(monkeypatch):
    sp = _speaker()

    async def boom(*a, **k):
        raise ServiceValidationError("no")

    monkeypatch.setattr(talk, "speak", boom)
    with pytest.raises(ServiceValidationError):
        await sp.async_play_media("music", "http://x/a.mp3")
    assert sp.state is MediaPlayerState.IDLE


async def test_the_browser_shows_audio_only(monkeypatch):
    sp = _speaker()
    got = {}

    async def fake_browse(hass, content_id, content_filter=None):
        got["filter"] = content_filter
        return "tree"

    monkeypatch.setattr(media_player.media_source, "async_browse_media", fake_browse)
    assert await sp.async_browse_media() == "tree"
    keep = got["filter"]
    assert keep(SimpleNamespace(media_content_type="audio/mpeg"))
    assert not keep(SimpleNamespace(media_content_type="video/mp4"))


# -- talk.speak ---------------------------------------------------------------- #


async def test_speak_streams_frames_padded_to_the_frame_size(monkeypatch):
    monkeypatch.setattr(talk, "resolve_media", AsyncMock(return_value="http://x/a"))
    monkeypatch.setattr(
        talk,
        "decode_pcm_8k",
        AsyncMock(return_value=b"\x01" * (TALK_PCM_FRAME_BYTES + 3)),
    )
    frames = []

    async def fake_speak(provider, max_seconds):
        while (f := provider()) is not None:
            frames.append(f)
        return True

    dc = SimpleNamespace(async_speak=fake_speak)
    await talk.speak(None, dc, "http://x/a", max_seconds=30, entity_id=None)
    assert [len(f) for f in frames] == [TALK_PCM_FRAME_BYTES, TALK_PCM_FRAME_BYTES]
    assert frames[1].endswith(b"\x00")


async def test_speak_says_why_it_could_not(monkeypatch):
    monkeypatch.setattr(talk, "resolve_media", AsyncMock(return_value="http://x/a"))
    monkeypatch.setattr(talk, "decode_pcm_8k", AsyncMock(return_value=b""))
    with pytest.raises(ServiceValidationError) as err:
        await talk.speak(None, SimpleNamespace(), "x", max_seconds=5, entity_id=None)
    assert err.value.translation_key == "talk_no_audio"

    monkeypatch.setattr(talk, "decode_pcm_8k", AsyncMock(return_value=b"\x01" * 10))
    dc = SimpleNamespace(async_speak=AsyncMock(return_value=False))
    with pytest.raises(ServiceValidationError) as err:
        await talk.speak(None, dc, "x", max_seconds=5, entity_id=None)
    assert err.value.translation_key == "talk_session_failed"


def test_a_new_speaker_is_the_cameras_and_starts_idle():
    coordinator = MagicMock()
    coordinator.config_entry = None
    coordinator.data = CameraStatusData()
    coordinator.device_client.info = SimpleNamespace(
        dev_id="cam1", model_id="A000088.x", mac="", name="Cam", hw_version=""
    )
    sp = media_player.AidotCameraSpeaker(coordinator)
    assert sp.unique_id == "cam1_speaker"
    assert sp.device_class == "speaker"
    assert sp.media_content_type == "music"
    assert sp.state is MediaPlayerState.IDLE


def test_no_volume_without_a_reading_and_a_reading_is_clamped():
    assert _speaker().volume_level is None
    assert _speaker(volume=130).volume_level == 1.0
    assert _speaker(volume=-5).volume_level == 0.0


def test_before_a_camera_status_the_speaker_is_idle_with_no_volume():
    sp = _speaker(volume=60)
    sp.coordinator.data = None
    assert sp.state is MediaPlayerState.IDLE
    assert sp.volume_level is None
    assert not sp.supported_features & MediaPlayerEntityFeature.VOLUME_SET
