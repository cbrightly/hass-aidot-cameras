"""The camera's speaker and motor services: aidot.talk, aidot.ptz and
aidot.stop_sd_playback.

aidot.talk (through talk.py, which the speaker media player shares) resolves
what it was given, has ffmpeg turn it into 8 kHz mono PCM, and hands the
camera fixed-size frames over the live session; every way
that can come to nothing is reported to the caller rather than passing
silently. The ffmpeg process is never left running behind a timeout or a
cancelled call.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from aidot_cameras.camera.constants import TALK_PCM_FRAME_BYTES, TALK_PCM_RATE
from homeassistant.exceptions import ServiceValidationError

from custom_components.aidot import talk as talk_mod

from .test_camera import _make_camera

MEDIA = "https://media.example.invalid/chime.mp3"


def _talking_cam(monkeypatch, pcm: bytes = b"", spoken: bool = True):
    cam = _make_camera()
    cam.entity_id = "camera.test_cam"
    decode = AsyncMock(return_value=pcm)
    monkeypatch.setattr(talk_mod, "decode_pcm_8k", decode)
    frames: list[bytes] = []

    async def _speak(provider, max_seconds):
        while (frame := provider()) is not None:
            frames.append(frame)
        return spoken

    cam.coordinator.device_client.async_speak = AsyncMock(side_effect=_speak)
    return cam, frames, decode


async def test_talk_sends_the_audio_as_padded_fixed_size_frames(monkeypatch):
    n = TALK_PCM_FRAME_BYTES
    pcm = b"\x01" * n + b"\x02" * (n // 2)
    cam, frames, decode = _talking_cam(monkeypatch, pcm)
    await cam.async_talk(MEDIA, max_seconds=12)

    decode.assert_awaited_once_with(cam.hass, MEDIA, max_seconds=12)
    speak = cam.coordinator.device_client.async_speak
    assert speak.await_args.kwargs == {"max_seconds": 12}
    # The last frame is padded with silence to the frame size the camera
    # expects, and the provider ends the stream with None.
    assert frames == [b"\x01" * n, b"\x02" * (n // 2) + b"\x00" * (n - n // 2)]


async def test_talk_with_no_decodable_audio_is_refused_before_the_camera(
    monkeypatch,
):
    cam, _, _ = _talking_cam(monkeypatch, b"")
    with pytest.raises(ServiceValidationError) as err:
        await cam.async_talk(MEDIA)
    assert err.value.translation_key == "talk_no_audio"
    assert err.value.translation_placeholders == {"media": MEDIA}
    cam.coordinator.device_client.async_speak.assert_not_awaited()


async def test_talk_reports_a_session_that_would_not_carry_the_audio(monkeypatch):
    cam, _, _ = _talking_cam(monkeypatch, b"\x01" * 10, spoken=False)
    with pytest.raises(ServiceValidationError) as err:
        await cam.async_talk(MEDIA)
    assert err.value.translation_key == "talk_session_failed"


async def test_a_plain_url_is_played_as_given():
    cam = _make_camera()
    assert await talk_mod.resolve_media(cam.hass, MEDIA, None) == MEDIA


async def test_a_media_source_id_is_resolved_to_a_playable_url():
    cam = _make_camera()
    cam.entity_id = "camera.test_cam"
    item = SimpleNamespace(url="/media/local/chime.mp3")
    resolve = AsyncMock(return_value=item)
    with (
        patch("homeassistant.components.media_source.async_resolve_media", resolve),
        patch(
            "homeassistant.components.media_player.browse_media."
            "async_process_play_media_url",
            return_value="https://ha.example.invalid/media/local/chime.mp3?sig=x",
        ) as process,
    ):
        url = await talk_mod.resolve_media(
            cam.hass, "media-source://media_source/local/chime.mp3", cam.entity_id
        )
    assert url == "https://ha.example.invalid/media/local/chime.mp3?sig=x"
    resolve.assert_awaited_once_with(
        cam.hass, "media-source://media_source/local/chime.mp3", "camera.test_cam"
    )
    process.assert_called_once_with(cam.hass, "/media/local/chime.mp3")


# --------------------------------------------------------------------------- #
# The ffmpeg transcode
# --------------------------------------------------------------------------- #


def _proc(stdout: bytes = b"pcm"):
    proc = MagicMock()
    proc.communicate = AsyncMock(return_value=(stdout, None))
    proc.wait = AsyncMock(return_value=0)
    proc.kill = MagicMock()
    return proc


def _ffmpeg(proc):
    return (
        patch(
            "custom_components.aidot.proxy.get_ffmpeg_binary",
            return_value="/usr/bin/ffmpeg",
        ),
        patch.object(
            talk_mod.asyncio,
            "create_subprocess_exec",
            AsyncMock(return_value=proc),
        ),
    )


async def test_decode_runs_ffmpeg_to_8k_mono_pcm_and_returns_its_output():
    proc = _proc(b"\x00\x01" * 8)
    binary, spawn = _ffmpeg(proc)
    with binary, spawn as exec_:
        pcm = await talk_mod.decode_pcm_8k(_make_camera().hass, MEDIA, max_seconds=7)
    assert pcm == b"\x00\x01" * 8
    args = exec_.await_args.args
    assert args[0] == "/usr/bin/ffmpeg"
    assert args[args.index("-i") + 1] == MEDIA
    assert args[args.index("-t") + 1] == "7"
    assert args[args.index("-ar") + 1] == str(TALK_PCM_RATE)
    assert args[args.index("-ac") + 1] == "1"
    assert args[args.index("-f") + 1] == "s16le"
    # Only network protocols: a media URL may not read local files.
    assert args[args.index("-protocol_whitelist") + 1] == "http,https,tcp,tls"


@pytest.mark.parametrize(
    "source", ["file:///config/secrets.yaml", "/config/secrets.yaml", "ftp://x/y"]
)
async def test_decode_refuses_anything_but_http(source, caplog):
    proc = _proc()
    binary, spawn = _ffmpeg(proc)
    with binary, spawn as exec_:
        assert await talk_mod.decode_pcm_8k(_make_camera().hass, source) == b""
    exec_.assert_not_awaited()
    assert "rejecting media source" in caplog.text


async def test_a_transcode_that_overruns_is_killed_and_yields_nothing():
    proc = _proc(b"late")

    async def _overrun(coro, timeout):
        coro.close()
        raise TimeoutError

    binary, spawn = _ffmpeg(proc)
    with binary, spawn, patch.object(talk_mod.asyncio, "wait_for", _overrun):
        assert (
            await talk_mod.decode_pcm_8k(_make_camera().hass, MEDIA, max_seconds=3)
            == b""
        )
    proc.kill.assert_called_once()
    # Reaped after the kill, so no zombie is left behind.
    proc.communicate.assert_awaited_once()


@pytest.mark.parametrize("wait_error", [None, ProcessLookupError()])
async def test_a_cancelled_transcode_kills_ffmpeg_and_stays_cancelled(wait_error):
    proc = _proc()
    if wait_error is not None:
        proc.wait = AsyncMock(side_effect=wait_error)

    async def _cancelled(coro, timeout):
        coro.close()
        raise asyncio.CancelledError

    binary, spawn = _ffmpeg(proc)
    with (
        binary,
        spawn,
        patch.object(talk_mod.asyncio, "wait_for", _cancelled),
        pytest.raises(asyncio.CancelledError),
    ):
        await talk_mod.decode_pcm_8k(_make_camera().hass, MEDIA)
    proc.kill.assert_called_once()
    proc.wait.assert_awaited_once()


# --------------------------------------------------------------------------- #
# aidot.ptz and aidot.stop_sd_playback
# --------------------------------------------------------------------------- #


async def test_ptz_moves_the_camera_in_the_asked_direction_and_speed():
    cam = _make_camera()
    cam.coordinator.device_client.async_ptz_move = AsyncMock(return_value=True)
    await cam.async_ptz("left", speed=6)
    cam.coordinator.device_client.async_ptz_move.assert_awaited_once_with("left", 6)


async def test_ptz_with_a_duration_holds_the_direction():
    cam = _make_camera()
    client = cam.coordinator.device_client
    client.async_ptz_hold = AsyncMock(return_value=True)
    client.async_ptz_move = AsyncMock()
    await cam.async_ptz("right", duration=2.5)
    client.async_ptz_hold.assert_awaited_once_with("right", 2.5)
    client.async_ptz_move.assert_not_awaited()
    with pytest.raises(ServiceValidationError) as err:
        await cam.async_ptz("up", duration=2.5)
    assert err.value.translation_key == "ptz_duration_direction"


async def test_a_ptz_move_the_camera_did_not_take_is_reported():
    cam = _make_camera()
    cam.coordinator.device_client.async_ptz_move = AsyncMock(return_value=False)
    with pytest.raises(ServiceValidationError) as err:
        await cam.async_ptz("up")
    assert err.value.translation_key == "ptz_failed"
    assert err.value.translation_placeholders == {"direction": "up"}


async def test_stop_sd_playback_asks_the_coordinator_to_stop():
    cam = _make_camera()
    cam.coordinator.request_sd_playback_stop = MagicMock(return_value=True)
    await cam.async_stop_sd_playback()
    cam.coordinator.request_sd_playback_stop.assert_called_once_with()


async def test_stop_sd_playback_with_nothing_playing_is_reported():
    cam = _make_camera()
    cam.coordinator.request_sd_playback_stop = MagicMock(return_value=False)
    with pytest.raises(ServiceValidationError) as err:
        await cam.async_stop_sd_playback()
    assert err.value.translation_key == "sd_playback_not_running"
