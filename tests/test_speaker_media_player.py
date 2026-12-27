"""Each camera's speaker as a media player (media_player.py, talk.py).

tts.speak, announcements and the media browser play through a camera by the
same path as the aidot.talk action: resolve, transcode to 8 kHz mono, stream
over the session's audio channel.
"""

import asyncio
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
from pytest_homeassistant_custom_component.common import MockEntityPlatform

from custom_components.aidot import PLATFORMS, media_player, talk
from custom_components.aidot.const import DOMAIN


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
    sp._play_lock = asyncio.Lock()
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


@pytest.mark.parametrize(
    ("step", "asked"), [("async_volume_up", 75), ("async_volume_down", 25)]
)
async def test_volume_up_and_down_reach_the_cameras_next_step(step, asked):
    """By 10 they were rounded back to the step the camera was on."""
    sp = _speaker(volume=50)
    sp.coordinator.device_client.async_set_speaker_volume = AsyncMock(return_value=True)
    await getattr(sp, step)()
    sp.coordinator.device_client.async_set_speaker_volume.assert_awaited_once_with(
        asked
    )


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


# -- one camera speaking does not hold up another ------------------------------ #


class _Camera:
    """What a speaker reads off a camera coordinator."""

    last_update_success = True
    config_entry = None

    def __init__(self, dev_id):
        self.data = CameraStatusData()
        self.data.speaker_volume = 60
        self.device_client = SimpleNamespace(
            info=SimpleNamespace(
                dev_id=dev_id, model_id="A000088.x", mac="", name=dev_id, hw_version=""
            ),
            async_set_speaker_volume=AsyncMock(return_value=True),
        )

    def async_add_listener(self, update, context=None):
        return lambda: None


class _Playback:
    """talk.speak, held open until the test lets each clip end."""

    def __init__(self, monkeypatch):
        self.playing: list[str] = []
        self.ended: list[str] = []
        self._end: dict[str, asyncio.Event] = {}
        monkeypatch.setattr(talk, "speak", self._speak)

    async def _speak(self, hass, dc, media, *, max_seconds, entity_id):
        self.playing.append(media)
        await self._end.setdefault(media, asyncio.Event()).wait()
        self.ended.append(media)

    def end(self, media):
        self._end.setdefault(media, asyncio.Event()).set()


async def _speakers(hass, *dev_ids):
    """Speakers added through the platform, so each call goes through the
    limit Home Assistant takes from the platform's PARALLEL_UPDATES."""
    speakers = [media_player.AidotCameraSpeaker(_Camera(d)) for d in dev_ids]
    for dev_id, sp in zip(dev_ids, speakers, strict=True):
        sp.entity_id = f"media_player.{dev_id}_speaker"
    platform = MockEntityPlatform(
        hass, domain="media_player", platform_name=DOMAIN, platform=media_player
    )
    await platform.async_add_entities(speakers)
    return speakers


def _play(hass, speaker, media):
    """A play_media action on ``speaker``, as Home Assistant runs one."""
    return hass.async_create_task(
        speaker.async_request_call(speaker.async_play_media("music", media))
    )


async def _settle():
    for _ in range(5):
        await asyncio.sleep(0)


async def test_two_cameras_speak_at_the_same_time(hass, monkeypatch):
    playback = _Playback(monkeypatch)
    front, back = await _speakers(hass, "cam1", "cam2")
    first = _play(hass, front, "http://x/front.mp3")
    second = _play(hass, back, "http://x/back.mp3")
    await _settle()
    assert playback.playing == ["http://x/front.mp3", "http://x/back.mp3"]
    assert (front.state, back.state) == (MediaPlayerState.PLAYING,) * 2
    playback.end("http://x/front.mp3")
    playback.end("http://x/back.mp3")
    await asyncio.gather(first, second)


async def test_the_volume_can_be_set_while_a_camera_speaks(hass, monkeypatch):
    playback = _Playback(monkeypatch)
    front, back = await _speakers(hass, "cam1", "cam2")
    clip = _play(hass, front, "http://x/long.mp3")
    await _settle()
    async with asyncio.timeout(5):
        await front.async_request_call(front.async_set_volume_level(0.3))
        await back.async_request_call(back.async_set_volume_level(0.4))
    front.device_client.async_set_speaker_volume.assert_awaited_once_with(30)
    back.device_client.async_set_speaker_volume.assert_awaited_once_with(40)
    assert playback.ended == []
    playback.end("http://x/long.mp3")
    await clip


async def test_a_second_clip_on_the_same_camera_waits_for_the_first(hass, monkeypatch):
    # One camera has one audio channel: two clips sent down it at once would
    # be two talk sessions feeding the same speaker.
    playback = _Playback(monkeypatch)
    (speaker,) = await _speakers(hass, "cam1")
    first = _play(hass, speaker, "http://x/one.mp3")
    second = _play(hass, speaker, "http://x/two.mp3")
    await _settle()
    assert playback.playing == ["http://x/one.mp3"]
    playback.end("http://x/one.mp3")
    await _settle()
    assert playback.playing == ["http://x/one.mp3", "http://x/two.mp3"]
    assert speaker.state is MediaPlayerState.PLAYING
    playback.end("http://x/two.mp3")
    await asyncio.gather(first, second)
    assert speaker.state is MediaPlayerState.IDLE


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
