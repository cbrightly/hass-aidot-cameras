"""What the card-recording view makes of a capture, and what it answers.

test_sd_playback.py covers the capture itself (the media slot, the timers)
and the cache's locks. Here: the capture's streams are read off a real
MPEG-TS, an SDES recording's G.711 is rebuilt on the video's clock, the MP4
is made with the real ffmpeg, and every outcome of a fetch - a camera that
refuses, sends nothing, sends part of the clip, or a player that leaves -
reaches the client as the answer the view promises.
"""

import asyncio
import fractions
import itertools
import os
import pathlib
import shutil
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qsl, urlsplit

import pytest
from aiohttp import web
from aidot_cameras.camera.sd_events import SdEvent

from custom_components.aidot import sd_proxy
from custom_components.aidot.proxy import CACHE_DIRNAME
from custom_components.aidot.sd_proxy import (
    _ALAW_SILENCE,
    _PARTIAL_MARK,
    AidotSdPlaybackView,
    AidotSdThumbnailView,
    _sd_cache_paths,
    _streams,
    drop_cached_recording,
    g711_aligned,
    place_alaw,
    sign_sd_playback_url,
    sign_sd_thumbnail_url,
)
from custom_components.aidot.sd_recordings import SdCache, sd_record_key

DEV = "c0ffee11c0ffee22c0ffee33c0ffee44"
REC = SdEvent(2026, 10, 27, 21, 47, 20, 0, 0, 0)
KEY = sd_record_key(REC)
_CHROME_UA = "Mozilla/5.0 (X11) Chrome/120"
_SAFARI_UA = "Mozilla/5.0 (iPhone) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1"

#: A-law bytes a test packet carries: anything but the silence byte.
_SOUND = 0x55


# --------------------------------------------------------------------------- #
# Captures written the way the cameras' recordings arrive
# --------------------------------------------------------------------------- #
def _write_ts(path, audio=None, g711_at=(0.0, 0.1, 0.5)):
    """An MPEG-TS of one second of video and, optionally, sound.

    ``audio``: None, ``"g711"`` (A-law in an unlabelled data stream, as an
    SDES recording carries it, one 0.1 s packet at each of ``g711_at``), or
    an encoder name (``"aac"`` as a DTLS recording carries it, ``"mp2"`` as
    any other decodable audio).
    """
    av = pytest.importorskip("av")
    out = av.open(str(path), "w", format="mpegts")
    video = out.add_stream("mpeg4", rate=10)
    video.width, video.height, video.pix_fmt = 64, 48, "yuv420p"
    sound = None
    if audio == "g711":
        sound = out.add_data_stream()
    elif audio:
        sound = out.add_stream(audio, rate=16000)
    for i in range(10):
        frame = av.VideoFrame(64, 48, "yuv420p")
        for plane in frame.planes:
            plane.update(bytes(plane.buffer_size))
        frame.pts = i
        for packet in video.encode(frame):
            out.mux(packet)
    if audio == "g711":
        for at in g711_at:
            packet = av.Packet(bytes([_SOUND]) * 800)
            packet.stream = sound
            packet.time_base = fractions.Fraction(1, 90000)
            packet.pts = packet.dts = int(at * 90000)
            out.mux(packet)
    elif audio:
        frame = av.AudioFrame(format="s16", layout="mono", samples=1024)
        frame.sample_rate = sound.rate
        for plane in frame.planes:
            plane.update(bytes(plane.buffer_size))
        frame.pts = 0
        for packet in [*sound.encode(frame), *sound.encode()]:
            out.mux(packet)
    for packet in video.encode():
        out.mux(packet)
    out.close()
    return str(path)


def _runs(data: bytes) -> list[tuple[int, int]]:
    return [(byte, len(list(run))) for byte, run in itertools.groupby(data)]


@pytest.mark.parametrize(
    ("audio", "carried"),
    [(None, None), ("g711", "g711"), ("aac", "aac"), ("mp2", "audio")],
)
def test_the_capture_says_its_video_codec_and_what_carries_its_sound(
    tmp_path, audio, carried
):
    path = _write_ts(tmp_path / "rec.ts", audio)
    assert _streams(path) == ("mpeg4", carried)


def test_sdes_sound_is_rebuilt_on_the_video_s_clock_with_its_holes_kept(tmp_path):
    # Three 0.1 s packets at 0, 0.1 and 0.5 s: the first two run on, and the
    # hole up to 0.5 s is silence, so the last one plays when it was heard.
    ts = _write_ts(tmp_path / "rec.ts", "g711")
    alaw = tmp_path / "rec.ts.alaw"
    assert g711_aligned(ts, str(alaw)) is True
    assert _runs(alaw.read_bytes()) == [
        (_SOUND, 1600),
        (_ALAW_SILENCE, 2400),
        (_SOUND, 800),
    ]


@pytest.mark.parametrize(
    ("audio", "g711_at"), [("aac", ()), ("g711", ())], ids=["dtls", "silent-sdes"]
)
def test_a_capture_without_sdes_sound_has_nothing_to_rebuild(tmp_path, audio, g711_at):
    ts = _write_ts(tmp_path / "rec.ts", audio, g711_at)
    alaw = tmp_path / "rec.ts.alaw"
    assert g711_aligned(ts, str(alaw)) is False
    assert not alaw.exists()


def test_without_a_start_time_the_sound_starts_at_its_first_packet():
    assert _runs(place_alaw([(5.0, b"\x55" * 8), (5.001, b"\x55" * 8)], None)) == [
        (_SOUND, 16),
    ]
    assert place_alaw([], None) == b""


def test_dropping_a_recording_from_a_cache_that_is_not_there_is_a_no_op(tmp_path):
    drop_cached_recording(str(tmp_path / "never-made"), DEV, KEY)
    assert list(tmp_path.iterdir()) == []


# --------------------------------------------------------------------------- #
# The view, end to end
# --------------------------------------------------------------------------- #
def _hass(tmp_path):
    """Enough of hass for the view: file work run in place, background tasks
    kept so a test can wait for them."""

    async def _job(func, *args):
        return func(*args)

    tasks: list[asyncio.Task] = []

    def _background(coro, name):
        tasks.append(asyncio.ensure_future(coro))
        return tasks[-1]

    return SimpleNamespace(
        config=SimpleNamespace(path=lambda name: str(tmp_path / name)),
        async_add_executor_job=_job,
        async_create_background_task=_background,
        tasks=tasks,
    )


def _camera(capture, *, online=True, records=(REC,)):
    return SimpleNamespace(
        device_client=SimpleNamespace(
            info=SimpleNamespace(name="Cam", model_id="LK.IPC.A001064"),
            device_id=DEV,
            is_battery_camera=False,
            status=SimpleNamespace(online=online, battery_remaining=None),
        ),
        sd_cache=SdCache(records=list(records), answered=True, fetched_at=time.time()),
        async_capture_sd_recording=capture,
    )


@pytest.fixture
def cameras(monkeypatch):
    found: dict = {}
    monkeypatch.setattr(sd_proxy, "get_camera_coordinators", lambda _hass: found)
    return found


def _request(query=None, ua=_CHROME_UA):
    if query is None:
        query = dict(parse_qsl(urlsplit(sign_sd_playback_url(DEV, KEY)).query))
    return SimpleNamespace(query=query, headers={"User-Agent": ua})


def _paths(hass):
    cache_dir = hass.config.path(CACHE_DIRNAME)
    return cache_dir, _sd_cache_paths(cache_dir, DEV, KEY)


async def test_an_sdes_recording_plays_as_an_mp4_with_its_sound_and_only_once(
    tmp_path, cameras
):
    # The real capture shape and the real ffmpeg: the first play fetches the
    # recording off the card into the cache and makes the MP4 from it, with
    # the G.711 rebuilt as AAC; the second is served the file, no camera.
    if not shutil.which("ffmpeg"):
        pytest.skip("no ffmpeg")
    av = pytest.importorskip("av")
    fetched = []

    async def _capture(record, part):
        fetched.append(record)
        _write_ts(part, "g711")
        return "ok"

    cameras[DEV] = _camera(_capture)
    hass = _hass(tmp_path)
    view = AidotSdPlaybackView(hass)
    resp = await view.get(_request())
    assert isinstance(resp, web.FileResponse)
    assert resp.headers["Content-Disposition"].startswith("inline;")
    cache_dir, (raw, out_any, out_webkit) = _paths(hass)
    assert fetched == [REC]
    with av.open(out_any) as mp4:
        kinds = {s.type: s.codec_context.name for s in mp4.streams}
    assert kinds == {"video": "mpeg4", "audio": "aac"}
    assert os.path.exists(f"{raw}.alaw")  # rebuilt once, for every variant
    assert not [n for n in os.listdir(cache_dir) if ".part" in n]

    # Safari gets its own variant, made from the cached capture.
    assert isinstance(await view.get(_request(ua=_SAFARI_UA)), web.FileResponse)
    assert os.path.exists(out_webkit)
    assert isinstance(await view.get(_request()), web.FileResponse)
    assert fetched == [REC]


async def test_a_capture_with_no_sound_track_is_served_without_rebuilding_one(
    tmp_path, cameras
):
    if not shutil.which("ffmpeg"):
        pytest.skip("no ffmpeg")
    av = pytest.importorskip("av")

    async def _capture(record, part):
        _write_ts(part, "aac")
        return "ok"

    cameras[DEV] = _camera(_capture)
    hass = _hass(tmp_path)
    assert isinstance(await AidotSdPlaybackView(hass).get(_request()), web.FileResponse)
    _cache_dir, (raw, out_any, _webkit) = _paths(hass)
    assert not os.path.exists(f"{raw}.alaw")
    with av.open(out_any) as mp4:
        assert {s.type: s.codec_context.name for s in mp4.streams} == {
            "video": "mpeg4",
            "audio": "aac",
        }


async def test_a_bad_signature_is_refused_before_any_work(tmp_path, cameras):
    cameras[DEV] = _camera(None)
    view = AidotSdPlaybackView(_hass(tmp_path))
    forged = dict(_request().query, sig="0" * 64)
    assert (await view.get(_request(forged))).status == 403


@pytest.mark.parametrize(
    ("outcome", "status", "retry"),
    [("refused", 502, False), ("failed", 503, True), ("mystery", 502, False)],
)
async def test_what_the_camera_did_reaches_the_player_and_leaves_no_temp(
    tmp_path, cameras, outcome, status, retry
):
    parts = []

    async def _capture(record, part):
        parts.append(part)
        pathlib.Path(part).write_bytes(b"half")
        return outcome

    cameras[DEV] = _camera(_capture)
    hass = _hass(tmp_path)
    resp = await AidotSdPlaybackView(hass).get(_request())
    assert resp.status == status
    assert ("Retry-After" in resp.headers) is retry
    if outcome == "mystery":
        assert resp.text == "mystery"
    assert parts and not os.path.exists(parts[0])
    _cache_dir, (raw, _any, _webkit) = _paths(hass)
    assert not os.path.exists(raw)


async def test_a_camera_that_sends_nothing_is_no_media(tmp_path, cameras):
    async def _capture(record, part):
        pathlib.Path(part).write_bytes(b"")
        return "ok"

    cameras[DEV] = _camera(_capture)
    resp = await AidotSdPlaybackView(_hass(tmp_path)).get(_request())
    assert resp.status == 502 and "sent nothing" in resp.text


async def test_an_offline_camera_is_not_asked_and_is_worth_a_retry(tmp_path, cameras):
    async def _capture(record, part):
        raise AssertionError("an offline camera is never asked")

    cameras[DEV] = _camera(_capture, online=False)
    resp = await AidotSdPlaybackView(_hass(tmp_path)).get(_request())
    assert resp.status == 503 and resp.headers["Retry-After"] == "10"
    assert "offline" in resp.text


async def test_a_partial_capture_is_served_then_dropped_after_its_window(
    tmp_path, cameras, monkeypatch
):
    async def _capture(record, part):
        pathlib.Path(part).write_bytes(b"ts")
        return "partial"

    async def _to_mp4(raw_path, out_path, webkit):
        pathlib.Path(out_path).write_bytes(b"mp4")
        return "ok"

    cameras[DEV] = _camera(_capture)
    hass = _hass(tmp_path)
    view = AidotSdPlaybackView(hass)
    monkeypatch.setattr(view, "_to_mp4", _to_mp4)
    monkeypatch.setattr(view, "_rebuild_g711", AsyncMock())
    monkeypatch.setattr(sd_proxy, "_PARTIAL_KEEP_S", 0.01)
    resp = await view.get(_request())
    assert isinstance(resp, web.FileResponse)
    cache_dir, (raw, out_any, _webkit) = _paths(hass)
    assert os.path.exists(f"{raw[: -len('.ts')]}{_PARTIAL_MARK}")
    assert os.path.exists(raw) and os.path.exists(out_any)
    (drop,) = hass.tasks[1:]  # [0] is the fetch itself
    assert not drop.done()
    await drop
    assert os.listdir(cache_dir) == []


async def test_a_player_that_leaves_does_not_stop_the_fetch(tmp_path, cameras, caplog):
    # The browser gives up on a long first play; the capture goes on into the
    # cache, and a failure after it has gone is still logged.
    started, finish = asyncio.Event(), asyncio.Event()

    async def _capture(record, part):
        started.set()
        await finish.wait()
        raise OSError("card went away")

    cameras[DEV] = _camera(_capture)
    hass = _hass(tmp_path)
    play = asyncio.ensure_future(AidotSdPlaybackView(hass).get(_request()))
    await started.wait()
    play.cancel()
    with pytest.raises(asyncio.CancelledError):
        await play
    (fetch,) = hass.tasks
    assert not fetch.done()
    finish.set()
    with pytest.raises(OSError):
        await fetch
    await asyncio.sleep(0)
    assert "after the player left" in caplog.text and "card went away" in caplog.text


async def test_a_play_that_waited_is_served_what_the_first_one_made(
    tmp_path, cameras, monkeypatch
):
    made = []
    gate = asyncio.Event()

    async def _capture(record, part):
        pathlib.Path(part).write_bytes(b"ts")
        return "ok"

    async def _to_mp4(raw_path, out_path, webkit):
        made.append(out_path)
        await gate.wait()
        pathlib.Path(out_path).write_bytes(b"mp4")
        return "ok"

    cameras[DEV] = _camera(_capture)
    view = AidotSdPlaybackView(_hass(tmp_path))
    monkeypatch.setattr(view, "_to_mp4", _to_mp4)
    monkeypatch.setattr(view, "_rebuild_g711", AsyncMock())
    first = asyncio.ensure_future(view.get(_request()))
    while not made:
        await asyncio.sleep(0)
    second = asyncio.ensure_future(view.get(_request()))
    for _ in range(5):
        await asyncio.sleep(0)
    gate.set()
    assert isinstance(await first, web.FileResponse)
    assert isinstance(await second, web.FileResponse)
    assert len(made) == 1


# --------------------------------------------------------------------------- #
# Making the MP4: every way it can go
# --------------------------------------------------------------------------- #
def _view_with_ffmpeg(tmp_path, monkeypatch, results, streams):
    """A view whose ffmpeg answers ``results`` in turn (writing the output on
    rc 0) and whose capture reads as ``streams``; returns it and the argvs."""
    hass = _hass(tmp_path)
    view = AidotSdPlaybackView(hass)
    os.makedirs(view._cache_dir, exist_ok=True)
    runs: list[list[str]] = []
    answers = iter(results)

    async def _run(argv):
        runs.append(argv)
        rc = next(answers)
        if rc == 0:
            pathlib.Path(argv[-1]).write_bytes(b"mp4")
        return rc, b"boom" if rc else b""

    def _read(path):
        if isinstance(streams, Exception):
            raise streams
        return streams

    monkeypatch.setattr(view, "_run_ffmpeg", _run)
    monkeypatch.setattr(sd_proxy, "_streams", _read)
    return view, runs


async def test_hevc_for_another_browser_falls_through_the_encoder_plans(
    tmp_path, monkeypatch
):
    view, runs = _view_with_ffmpeg(tmp_path, monkeypatch, [1, 0], ("hevc", "aac"))

    async def _plans():
        return [
            ("h264_vaapi", ["-vaapi_device", "x"], ["-c:v", "h264_vaapi"]),
            (
                "libx264",
                [],
                ["-c:v", "libx264"],
            ),
        ]

    monkeypatch.setattr(view, "_encoder_plans", _plans)
    raw, out_any, _webkit = _sd_cache_paths(view._cache_dir, DEV, KEY)
    assert await view._to_mp4(raw, out_any, False) == "ok"
    assert [argv[argv.index("-c:v") + 1] for argv in runs] == [
        "h264_vaapi",
        "libx264",
    ]
    assert runs[0].index("-vaapi_device") < runs[0].index("-i")
    assert pathlib.Path(out_any).read_bytes() == b"mp4"
    assert not os.path.exists(f"{out_any}.part")


async def test_when_every_plan_fails_the_answer_is_encode_and_no_temp_is_left(
    tmp_path, monkeypatch
):
    view, runs = _view_with_ffmpeg(tmp_path, monkeypatch, [1], ("h264", None))
    raw, out_any, _webkit = _sd_cache_paths(view._cache_dir, DEV, KEY)
    assert await view._to_mp4(raw, out_any, False) == "encode"
    assert len(runs) == 1 and "copy" in runs[0]
    assert os.listdir(view._cache_dir) == []


async def test_sdes_sound_that_could_not_be_rebuilt_is_left_out(tmp_path, monkeypatch):
    view, runs = _view_with_ffmpeg(tmp_path, monkeypatch, [0], ("h264", "g711"))
    raw, out_any, _webkit = _sd_cache_paths(view._cache_dir, DEV, KEY)
    assert await view._to_mp4(raw, out_any, True) == "ok"
    (argv,) = runs
    assert "alaw" not in argv and "-c:a" not in argv


@pytest.mark.parametrize("streams", [OSError("not a TS"), (None, "aac")])
async def test_a_capture_with_no_readable_video_is_no_media(
    tmp_path, monkeypatch, caplog, streams
):
    view, runs = _view_with_ffmpeg(tmp_path, monkeypatch, [], streams)
    raw, out_any, _webkit = _sd_cache_paths(view._cache_dir, DEV, KEY)
    assert await view._to_mp4(raw, out_any, True) == "no_media"
    assert runs == []
    assert ("unreadable" in caplog.text) is isinstance(streams, Exception)


async def test_sound_that_cannot_be_rebuilt_leaves_the_clip_silent(
    tmp_path, monkeypatch, caplog
):
    view, _runs = _view_with_ffmpeg(
        tmp_path, monkeypatch, [], OSError("capture vanished")
    )
    raw, _any, _webkit = _sd_cache_paths(view._cache_dir, DEV, KEY)
    with caplog.at_level("DEBUG", logger=sd_proxy.__name__):
        await view._rebuild_g711(raw)
    assert "audio not rebuilt" in caplog.text
    assert os.listdir(view._cache_dir) == []


async def test_a_data_stream_with_no_sound_in_it_leaves_no_audio_file(
    tmp_path, monkeypatch
):
    view, _runs = _view_with_ffmpeg(tmp_path, monkeypatch, [], ("h264", "g711"))

    def _nothing(ts_path, alaw_path):
        pathlib.Path(alaw_path).write_bytes(b"")
        return False

    monkeypatch.setattr(sd_proxy, "g711_aligned", _nothing)
    raw, _any, _webkit = _sd_cache_paths(view._cache_dir, DEV, KEY)
    await view._rebuild_g711(raw)
    assert os.listdir(view._cache_dir) == []


async def test_the_thumbnail_view_is_registered_unauthenticated_on_its_own_path(
    tmp_path, cameras
):
    # The <img> sends no auth either: the signature is the gate.
    view = AidotSdThumbnailView(_hass(tmp_path))
    assert view.requires_auth is False and view.url == sd_proxy.SD_THUMB_PATH
    cameras[DEV] = SimpleNamespace(sd_cache=SimpleNamespace(thumbnails={KEY: b"jpg"}))
    query = dict(parse_qsl(urlsplit(sign_sd_thumbnail_url(DEV, KEY)).query))
    assert (await view.get(SimpleNamespace(query=query))).body == b"jpg"
