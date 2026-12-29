"""A card recording plays while it is still being fetched.

Real ffmpeg, and a camera that writes a made-up recording slice by slice the
way the library does with ``growing=True``: an MPEG-TS that only ever grows,
HEVC with a keyframe every 4 s and AAC. The clock runs faster than a camera's.
"""

import asyncio
import logging
import os
import pathlib
import re
import shutil
import subprocess
import time
from types import SimpleNamespace
from urllib.parse import parse_qsl, urlsplit

import pytest
from aidot_cameras.camera.sd_events import SdEvent
from aiohttp import web

from custom_components.aidot import media_source, proxy, sd_hls, sd_proxy
from custom_components.aidot.media_source import AidotMediaSource
from custom_components.aidot.proxy import CACHE_DIRNAME
from custom_components.aidot.sd_hls import Segment, playlist_text
from custom_components.aidot.sd_proxy import (
    SD_PLAYLIST_PATH,
    SD_PROXY_PATH,
    AidotSdPlaybackView,
    AidotSdPlaylistView,
    AidotSdSegmentView,
    _sd_cache_paths,
    async_drop_cached_recording,
    sign_sd_playback_url,
    sign_sd_playlist_url,
    sign_sd_thumbnail_url,
)
from custom_components.aidot.sd_recordings import SdCache, sd_record_key

av = pytest.importorskip("av")

DEV = "c0ffee11c0ffee22c0ffee33c0ffee44"
REC = SdEvent(2026, 10, 27, 21, 47, 20, 0, 0, 0)
KEY = sd_record_key(REC)
CHROME = "Mozilla/5.0 (X11) Chrome/120"
SAFARI = "Mozilla/5.0 (iPhone) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1"
#: Length of the recordings made here, a whole number of keyframe intervals.
SECONDS = 24
SOFTWARE = (
    "libx264",
    [],
    ["-vf", "scale=192:-2", "-c:v", "libx264", "-preset", "ultrafast", "-g", "30"],
)
#: The sound's stream in the recordings made here: ffmpeg's second.
SOUND_PID = 0x101
#: Pictures lost on the way, as in a night clip of an A001064: from soon after
#: a keyframe up to the next.
GAPS = [
    *["-vf", "select=not(between(t\\,0.3\\,3.9)+between(t\\,5.7\\,7.9))"],
    *["-fps_mode", "vfr", "-force_key_frames", "expr:gte(t,n_forced*4)"],
]


# --------------------------------------------------------------------------- #
# The recordings and the camera
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def recordings(tmp_path_factory):
    """``make(name)``: the path of a recording, made once."""
    if not shutil.which("ffmpeg"):
        pytest.skip("no ffmpeg")
    folder = tmp_path_factory.mktemp("card")
    x265 = "keyint={k}:min-keyint={k}:scenecut=0:bframes=0:log-level=error"

    def make(name):
        path = folder / f"{name}.ts"
        if path.exists():
            return path
        rate = 4 if name in ("night", "gaps", "hushed", "late") else 20
        sound = SECONDS - 0.25 if name == "hushed" else SECONDS
        codec = (
            ["-c:v", "libx264", "-preset", "ultrafast", "-g", str(rate * 4)]
            if name == "h264"
            else ["-c:v", "libx265", "-preset", "ultrafast"]
            + ["-x265-params", x265.format(k=rate * 4)]
        )
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i"]
            + [f"testsrc2=size=192x108:rate={rate}:duration={SECONDS}"]
            + ["-f", "lavfi", "-i", f"sine=440:sample_rate=16000:duration={sound}"]
            + (GAPS if name == "gaps" else [])
            + [*codec, "-pix_fmt", "yuv420p", "-c:a", "aac", "-ac", "1"]
            + ["-muxdelay", "0", "-muxpreload", "0", "-f", "mpegts", str(path)],
            check=True,
        )
        if name == "hushed":
            _hush(path, 8, 12)
        if name == "late":
            _hush(path, 0, 2)
        return path

    return make


def _hush(path, begin, end):
    """Take the sound from ``begin`` to ``end`` (seconds) out of the MPEG-TS at
    ``path``. Out of the finished file: asked to leave it out, the ffmpeg 8.0 of
    GitHub's runners closed the hole again as it encoded."""
    data = path.read_bytes()
    out, count, first, drop = bytearray(), 0, None, False
    for i in range(0, len(data), 188):
        packet = bytearray(data[i : i + 188])
        if int.from_bytes(packet[1:3], "big") & 0x1FFF == SOUND_PID:
            if packet[1] & 0x40:  # a PES packet begins, with its time
                p = 4 + (packet[4] + 1 if packet[3] & 0x20 else 0) + 9
                high, mid, low = packet[p], packet[p + 1 : p + 3], packet[p + 3 : p + 5]
                pts = (high >> 1 & 7) << 30 | int.from_bytes(mid, "big") >> 1 << 15
                pts |= int.from_bytes(low, "big") >> 1
                first = pts if first is None else first
                drop = begin <= (pts - first) / 90000 < end
            if drop:
                continue
            # Numbered on, so that no reader takes it for damage.
            count = (count + 1) % 16
            packet[3] = packet[3] & 0xF0 | count
        out += packet
    assert len(out) < len(data)
    path.write_bytes(out)


def _mute(path, out):
    """``path`` without a packet of the sound stream its header names."""
    data = path.read_bytes()
    packets = [data[i : i + 188] for i in range(0, len(data), 188)]
    kept = [p for p in packets if int.from_bytes(p[1:3], "big") & 0x1FFF != SOUND_PID]
    assert len(kept) < len(packets)
    out.write_bytes(b"".join(kept))


class Camera:
    """Plays a recording into the capture file, ``pace`` times as fast as it
    was made. ``stall`` is (at, for) and ``fail_at`` where it breaks off, in
    seconds of the recording and of the clock."""

    def __init__(self, path, *, pace=4.0, stall=None, fail_at=None, end="ok"):
        self.data = path.read_bytes()
        self.pace, self.stall, self.fail_at, self.end = pace, stall, fail_at, end
        self.asked = 0
        self.running = False
        self.stopping = asyncio.Event()
        self.device_client = SimpleNamespace(
            info=SimpleNamespace(name="Cam", model_id="LK.IPC.A001064"),
            device_id=DEV,
            is_battery_camera=False,
            status=SimpleNamespace(online=True, battery_remaining=None),
        )
        self.sd_cache = SdCache(records=[REC], answered=True, fetched_at=time.time())

    def request_sd_playback_stop(self, key=None):
        if not self.running or key != KEY:
            return False
        self.stopping.set()
        return True

    async def async_capture_sd_recording(self, record, part):
        assert record is REC and not os.path.exists(part)
        self.asked += 1
        self.running = True
        per_second = len(self.data) / SECONDS
        at = 0.0
        try:
            with open(part, "wb") as out:
                while at < SECONDS:
                    if self.stopping.is_set():
                        return "partial"
                    if self.fail_at is not None and at >= self.fail_at:
                        raise ConnectionError("camera went away")
                    if self.stall and at >= self.stall[0]:
                        await asyncio.sleep(self.stall[1])
                        self.stall = None
                    begin, at = at, at + 0.5
                    # Not cut at a packet: a write need not end at one.
                    out.write(self.data[int(begin * per_second) : int(at * per_second)])
                    out.flush()
                    await asyncio.sleep(0.5 / self.pace)
                out.write(self.data[int(at * per_second) :])
            return self.end
        finally:
            self.running = False


@pytest.fixture
async def ha(tmp_path, monkeypatch, caplog):
    """Enough of hass for the views, with cameras to put in it."""
    # Why an encoder broke off is said at this level; pytest shows it on a failure.
    caplog.set_level(logging.DEBUG, logger="custom_components.aidot")
    tasks = []

    async def _job(func, *args):
        return await asyncio.to_thread(func, *args)

    def _background(coro, name):
        tasks.append(asyncio.ensure_future(coro))
        return tasks[-1]

    cameras = {}
    hass = SimpleNamespace(
        config=SimpleNamespace(path=lambda name: str(tmp_path / name)),
        async_add_executor_job=_job,
        async_create_background_task=_background,
        cameras=cameras,
    )
    for module in (sd_proxy, media_source, proxy):
        monkeypatch.setattr(module, "get_camera_coordinators", lambda _hass: cameras)
    monkeypatch.setattr(sd_proxy, "camera_label", lambda _hass, _dev: "Cam")

    async def _plans(self):
        return [SOFTWARE]

    monkeypatch.setattr(proxy.AidotVideoProxyView, "_encoder_plans", _plans)
    yield hass
    for camera in cameras.values():
        camera.stopping.set()
    await sd_hls.async_end_plays(device_ids=[DEV])
    for task in tasks:
        task.cancel()  # a fragment's removal, 10 minutes from now
    await asyncio.gather(*tasks, return_exceptions=True)
    assert not sd_hls._plays and not sd_hls._current and not sd_hls.growing


def _request(url, agent=CHROME, **extra):
    query = dict(parse_qsl(urlsplit(url).query), **extra)
    return SimpleNamespace(query=query, headers={"User-Agent": agent})


def _paths(hass):
    return _sd_cache_paths(hass.config.path(CACHE_DIRNAME), DEV, KEY)


async def _until(check, within=20.0):
    async with asyncio.timeout(within):
        while not check():
            await asyncio.sleep(0.02)


class Viewer:
    """Reads the playlist as a player does, and checks each against the last:
    lines are only ever added."""

    def __init__(self, hass, agent=CHROME, url=None):
        self.view = AidotSdPlaylistView(hass)
        self.segment_view = AidotSdSegmentView(hass)
        self.url = url or sign_sd_playlist_url(DEV, KEY)
        self.agent = agent
        self.text = ""

    async def get(self):
        response = await self.view.get(_request(self.url, self.agent))
        if response.status == 200:
            assert response.content_type == "application/vnd.apple.mpegurl"
            assert response.text.startswith(self.text)
            self.text = response.text
        return response

    async def to_the_end(self):
        async with asyncio.timeout(40):
            while "#EXT-X-ENDLIST" not in self.text:
                await self.get()
                await asyncio.sleep(0.2)
        return self

    @property
    def durations(self):
        return [float(d) for d in re.findall(r"#EXTINF:([\d.]+),", self.text)]

    @property
    def uris(self):
        return re.findall(r"^[^#\n].*$", self.text, re.MULTILINE)

    async def file(self, uri):
        token, name = uri.split("/")
        return await self.segment_view.get(None, token, name)

    async def save_runs(self, folder):
        """What the playlist names, a file for each encoder's run."""
        begins = [m.start() for m in re.finditer("#EXT-X-MAP", self.text)]
        whole, paths, self.run_seconds = self.text, [], []
        for i, (begin, end) in enumerate(zip(begins, [*begins[1:], None])):
            self.text = whole[begin:end]
            self.run_seconds.append(sum(self.durations))
            paths.append(await self.save(folder / f"run{i}.mp4"))
        self.text = whole
        return paths

    async def save(self, path):
        """Everything the playlist names, in order, as one file."""
        data = b""
        for uri in re.findall(
            r'^(?:#EXT-X-MAP:URI="(.+)"|([^#\n].*))$', self.text, re.M
        ):
            response = await self.file(uri[0] or uri[1])
            assert isinstance(response, web.FileResponse)
            data += pathlib.Path(response._path).read_bytes()
        path.write_bytes(data)
        return path


def _decoded(path):
    """Each stream's codec, the times of its decoded frames and when the first
    sound is heard; every frame has to decode."""
    out = {}
    for kind in ("video", "audio"):
        with av.open(str(path)) as container:
            stream = getattr(container.streams, kind)[0]
            times, heard = [], None
            for frame in container.decode(stream):
                times.append(float(frame.time))
                if kind == "audio" and heard is None:
                    loud = abs(frame.to_ndarray()[0].astype(float)) > 0.02
                    if loud.any():
                        heard = times[-1] + int(loud.argmax()) / frame.sample_rate
            out[kind] = SimpleNamespace(
                heard=heard,
                codec=stream.codec_context.name,
                tag=stream.codec_context.codec_tag,
                times=times,
            )
    return out


async def _played(viewer, folder):
    """What a viewer sees and hears, as ``_decoded`` gives it, on one clock.

    Each run of an encoder has its own header and begins its own time, which a
    player is told by the playlist and a file of all of it does not say: read as
    one, the 8 pictures that open the second run were gone.
    """
    runs = [_decoded(path) for path in await viewer.save_runs(folder)]
    out, begin = runs[0], viewer.run_seconds[0]
    out["audio"].joins = []
    for run, seconds in zip(runs[1:], viewer.run_seconds[1:]):
        audio = out["audio"]
        out["video"].times += [begin + t for t in run["video"].times]
        audio.times = [t for t in audio.times if t < begin]
        audio.joins.append(len(audio.times) - 1)
        audio.times += [begin + t for t in run["audio"].times]
        begin += seconds
    return out


def _is_whole(got, rate, seconds=SECONDS):
    video, audio = got["video"].times, got["audio"].times
    assert len(video) == rate * seconds
    # The sound's encoder leads in with two silent frames, 64 ms each at this
    # rate, and the picture is put off by as much: they begin together.
    assert video[0] < 0.13 and got["audio"].heard - video[0] == pytest.approx(
        0, abs=0.03
    )
    steps = [b - a for a, b in zip(video, video[1:])]
    assert max(steps) < 1.1 / rate and min(steps) > 0.9 / rate
    joins = getattr(got["audio"], "joins", [])
    steps = [b - a for a, b in zip(audio, audio[1:])]
    assert all(0 <= steps[i] < 0.13 for i in joins)
    steps = [step for i, step in enumerate(steps) if i not in joins]
    assert max(steps) < 0.07 and min(steps) > 0.05  # 1024 samples at 16 kHz


# --------------------------------------------------------------------------- #
# The playlist
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("name", "agent", "seconds", "segment"),
    [
        ("day", CHROME, 6, 2),
        ("night", CHROME, 10, 2),
        ("day", SAFARI, 6, 4),
        ("night", SAFARI, 16, 4),
    ],
)
async def test_a_night_clip_begins_with_more_in_hand(
    ha, recordings, name, agent, seconds, segment
):
    """Its sound arrives slower than it plays towards the end."""
    ha.cameras[DEV] = Camera(recordings(name), pace=1.0)
    viewer = Viewer(ha, agent)
    await viewer.get()
    assert seconds <= sum(viewer.durations) < seconds + segment + 0.5


async def test_a_night_clip_is_known_for_one_though_its_second_picture_is_late(
    ha, recordings
):
    """Its first picture is alone in the file until the sound begins, 2 s on."""
    camera = ha.cameras[DEV] = Camera(recordings("night"), stall=(0.5, 3))
    viewer = Viewer(ha)
    await viewer.get()
    assert camera.stall is None and sum(viewer.durations) >= 10


async def test_apples_own_player_alone_is_not_told_to_stay_behind(ha, recordings):
    """hls.js plays up to twice too fast without it, in Safari as elsewhere, and
    Apple's player lets a viewer skip nowhere with it."""
    ha.cameras[DEV] = Camera(recordings("day"))
    url = sign_sd_playlist_url(DEV, KEY)
    session = {"X-Playback-Session-Id": "F1A2F7DD-64C7-4FDA-800A-5EC433FABED7"}
    for agent, headers, told in (
        (CHROME, {}, True),
        (SAFARI, {}, True),
        (SAFARI, session, False),
    ):
        request = _request(url, agent)
        request.headers.update(headers)
        response = await AidotSdPlaylistView(ha).get(request)
        assert response.status == 200
        assert ("HOLD-BACK" in response.text) is told, (agent, headers)


async def test_a_recording_without_any_sound_plays(
    ha, recordings, tmp_path, monkeypatch
):
    """An A000088's capture names a sound stream even when nothing ever comes
    on it, and ffmpeg made nothing of such a file."""
    monkeypatch.setattr(sd_proxy, "_MORE_LOOKS", 4)
    silent = tmp_path / "silent.ts"
    _mute(recordings("day"), silent)
    assert sd_proxy._streams(str(silent)) == ("hevc", "unheard")
    ha.cameras[DEV] = Camera(silent)
    viewer = Viewer(ha)
    await viewer.to_the_end()
    assert sum(viewer.durations) == pytest.approx(SECONDS, abs=0.3)
    _raw, out_any, _webkit = _paths(ha)
    await _until(lambda: os.path.exists(out_any))
    assert await asyncio.to_thread(sd_proxy._streams, out_any) == ("h264", None)


def test_the_playlist_is_what_rfc_8216_asks_for():
    segments = [Segment(0, "s0.m4s", 2.0), Segment(0, "s1.m4s", 2.25)]
    assert playlist_text("TOKEN", segments, ended=False) == (
        "#EXTM3U\n"
        "#EXT-X-VERSION:7\n"
        "#EXT-X-TARGETDURATION:4\n"
        "#EXT-X-MEDIA-SEQUENCE:0\n"
        "#EXT-X-PLAYLIST-TYPE:EVENT\n"
        "#EXT-X-INDEPENDENT-SEGMENTS\n"
        "#EXT-X-START:TIME-OFFSET=0,PRECISE=YES\n"
        "#EXT-X-SERVER-CONTROL:HOLD-BACK=600\n"
        '#EXT-X-MAP:URI="TOKEN/0-init.mp4"\n'
        "#EXTINF:2.000000,\n"
        "TOKEN/0-s0.m4s\n"
        "#EXTINF:2.250000,\n"
        "TOKEN/0-s1.m4s\n"
    )


def test_another_encoder_s_segments_are_marked_and_get_their_own_header():
    segments = [Segment(0, "s0.m4s", 2.0), Segment(2, "s0.m4s", 1.5)]
    text = playlist_text("T", segments, ended=True)
    assert text.endswith(
        "T/0-s0.m4s\n"
        "#EXT-X-DISCONTINUITY\n"
        '#EXT-X-MAP:URI="T/2-init.mp4"\n'
        "#EXTINF:1.500000,\n"
        "T/2-s0.m4s\n"
        "#EXT-X-ENDLIST\n"
    )


def test_no_segment_is_longer_than_the_playlist_says():
    # RFC 8216 4.3.3.1, rounded to the nearest second.
    for longest, said in ((4.4, 4), (4.5, 5), (8.0, 8)):
        text = playlist_text("T", [Segment(0, "s0.m4s", longest)], ended=False)
        assert f"#EXT-X-TARGETDURATION:{said}\n" in text


def test_an_encoder_is_told_what_it_needs_to_cut_where_it_is_asked_to():
    def argv(encoder, slow=False):
        return " ".join(
            sd_hls.segment_argv(
                "ffmpeg",
                encoder=encoder,
                input_args=[],
                video_args=["-c:v", encoder or "copy"],
                audio="aac",
                slow=slow,
                start_at=0,
                patient=False,
            )
        )

    assert "-forced-idr 1" in argv("h264_nvenc")
    assert "-forced_idr 1" in argv("h264_qsv")
    assert "-force_key_frames" not in argv(None)
    # A night clip's frames come 4 a second: libx264 does not hold them back.
    assert "zerolatency" in argv("libx264", slow=True)
    assert "zerolatency" not in argv("libx264") + argv("h264_vaapi", slow=True)


# --------------------------------------------------------------------------- #
# Playing
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(("clip", "rate"), [("day", 20), ("night", 4)])
async def test_a_recording_plays_long_before_it_is_fetched(
    ha, recordings, tmp_path, monkeypatch, clip, rate
):
    camera = ha.cameras[DEV] = Camera(recordings(clip))
    converted = []
    to_mp4 = AidotSdPlaybackView._to_mp4

    async def _to_mp4(self, *args):
        converted.append(args)
        return await to_mp4(self, *args)

    monkeypatch.setattr(AidotSdPlaybackView, "_to_mp4", _to_mp4)
    viewer = Viewer(ha)
    assert (await viewer.get()).status == 200
    assert camera.running and "#EXT-X-ENDLIST" not in viewer.text
    assert 6 <= sum(viewer.durations) <= SECONDS / 2
    await viewer.to_the_end()
    assert not camera.running and camera.asked == 1
    assert viewer.durations == pytest.approx([2.0] * (SECONDS // 2), abs=0.26)
    assert sum(viewer.durations) == pytest.approx(SECONDS, abs=0.1)

    got = await _played(viewer, tmp_path)
    assert (got["video"].codec, got["audio"].codec) == ("h264", "aac")
    _is_whole(got, rate)
    # Sound and picture are as far apart as in the recording, to its end.
    made = _decoded(recordings(clip))
    offsets = [
        a - b for a, b in zip(got["video"].times, made["video"].times, strict=True)
    ]
    sound = got["audio"].heard - made["audio"].heard
    assert max(abs(o - sound) for o in offsets) < 0.02

    # The file for replays and downloads, made of what was played.
    _raw, out_any, out_webkit = _paths(ha)
    await _until(lambda: os.path.exists(out_any))
    assert converted == [] and not os.path.exists(out_webkit)
    kept = _decoded(out_any)
    assert (kept["video"].codec, kept["audio"].codec) == ("h264", "aac")
    _is_whole(kept, rate)
    data = pathlib.Path(out_any).read_bytes()
    assert data.index(b"moov") < data.index(b"mdat") and b"moof" not in data


async def test_apple_gets_the_camera_s_own_picture(ha, recordings, tmp_path):
    camera = ha.cameras[DEV] = Camera(recordings("day"))
    viewer = Viewer(ha, SAFARI)
    await viewer.get()
    assert camera.running
    await viewer.to_the_end()
    assert viewer.durations == pytest.approx([4.0] * (SECONDS // 4), abs=0.01)
    path = await viewer.save(tmp_path / "played.mp4")
    assert b"hvc1" in path.read_bytes() and b"hev1" not in path.read_bytes()
    got = _decoded(path)
    assert got["video"].codec == "hevc"
    _is_whole(got, 20)
    _raw, out_any, out_webkit = _paths(ha)
    await _until(lambda: os.path.exists(out_webkit))
    assert _decoded(out_webkit)["video"].codec == "hevc"
    assert not os.path.exists(out_any)


async def test_an_h264_recording_is_not_converted_for_anyone(ha, recordings, tmp_path):
    ha.cameras[DEV] = Camera(recordings("h264"), pace=12)
    viewer = await Viewer(ha).to_the_end()
    assert viewer.durations == pytest.approx([4.0] * (SECONDS // 4), abs=0.01)
    got = await _played(viewer, tmp_path)
    assert got["video"].codec == "h264"
    _is_whole(got, 20)


@pytest.mark.parametrize("agent", [CHROME, SAFARI])
async def test_where_pictures_are_missing_the_next_is_at_its_own_time(
    ha, recordings, tmp_path, agent
):
    """ffmpeg put it straight after the last one, 3.8 s early, with an offset
    below zero that hls.js read as 2**32 more: Chrome stopped there."""
    ha.cameras[DEV] = Camera(recordings("gaps"), pace=8)
    viewer = await Viewer(ha, agent).to_the_end()
    got = (await _played(viewer, tmp_path))["video"].times
    made = _decoded(recordings("gaps"))["video"].times
    assert max(b - a for a, b in zip(made, made[1:])) == pytest.approx(3.75, abs=0.01)
    assert [t - got[0] for t in got] == pytest.approx(
        [t - made[0] for t in made], abs=0.02
    )


@pytest.mark.parametrize(
    ("agent", "breaks"), [(CHROME, 0), (SAFARI, 0), (CHROME, 6), (CHROME, 10)]
)
async def test_the_sound_lasts_as_long_as_the_picture(
    ha, recordings, tmp_path, monkeypatch, agent, breaks
):
    """hls.js cannot go on into a segment without sound: Chrome stood still 2 s
    before the end of a night clip. (The library ends the sound with the picture,
    to a frame or so.) Also where an encoder ``breaks`` off, before the sound
    does or in the middle of its hole, and the next goes on."""
    if breaks:
        binary = tmp_path / "ffmpeg-hw"
        binary.write_text('#!/bin/sh\nffmpeg "$@"\nexit 1\n')
        binary.chmod(0o755)
        monkeypatch.setattr(proxy, "library_ffmpeg_binary", lambda: str(binary))

        async def _plans(self):
            return [("h264_hw", [], [*SOFTWARE[2], "-t", str(breaks)]), SOFTWARE]

        monkeypatch.setattr(proxy.AidotVideoProxyView, "_encoder_plans", _plans)
    ha.cameras[DEV] = Camera(recordings("hushed"), pace=8)
    made = _decoded(recordings("hushed"))
    assert made["audio"].times[-1] < made["video"].times[-1]
    assert max(b - a for a, b in zip(made["audio"].times, made["audio"].times[1:])) > 3
    viewer = await Viewer(ha, agent).to_the_end()
    got = await _played(viewer, tmp_path)
    assert len(got["video"].times) == len(made["video"].times)
    _is_whole(got, 4)
    assert SECONDS - 0.1 < got["audio"].times[-1] < SECONDS + 0.4


@pytest.mark.parametrize("agent", [CHROME, SAFARI])
async def test_sound_that_begins_late_is_waited_for_in_silence(
    ha, recordings, tmp_path, agent
):
    """That of a night clip comes 2 s after its first picture. ffmpeg 9 never got
    past where it began: its AAC encoder went round in circles there."""
    ha.cameras[DEV] = Camera(recordings("late"), pace=8)
    viewer = await Viewer(ha, agent).to_the_end()
    got = await _played(viewer, tmp_path)
    assert len(got["video"].times) == 4 * SECONDS
    assert got["audio"].times[0] < 0.07
    assert got["audio"].heard - got["video"].times[0] == pytest.approx(2, abs=0.1)
    assert got["audio"].times[-1] > SECONDS - 0.1


def test_a_capture_that_cannot_be_looked_at_is_closed(tmp_path, monkeypatch):
    raw = tmp_path / "clip.ts"
    raw.write_bytes(b"x")
    opened = []

    def _gone(fd):
        opened.append(fd)
        raise OSError("stale file handle")

    monkeypatch.setattr(sd_hls.os, "fstat", _gone)
    assert sd_hls._open_capture(str(raw)) is None
    monkeypatch.undo()
    with pytest.raises(OSError):
        os.fstat(opened[0])


async def test_a_stall_is_waited_out(ha, recordings, tmp_path):
    ha.cameras[DEV] = Camera(recordings("day"), pace=8, stall=(10, 5))
    viewer = await Viewer(ha).to_the_end()
    _is_whole(await _played(viewer, tmp_path), 20)


async def test_two_viewers_share_the_segments_and_all_share_the_fetch(
    ha, recordings, monkeypatch
):
    camera = ha.cameras[DEV] = Camera(recordings("day"), pace=8)
    runs = []
    run = sd_hls.SdPlay.run

    async def _run(self, *args):
        runs.append(self.webkit)
        return await run(self, *args)

    monkeypatch.setattr(sd_hls.SdPlay, "run", _run)
    viewers = [Viewer(ha), Viewer(ha), Viewer(ha, SAFARI)]
    await asyncio.gather(*(v.to_the_end() for v in viewers))
    assert viewers[0].uris == viewers[1].uris != viewers[2].uris
    assert camera.asked == 1 and sorted(runs) == [False, True]


async def test_a_play_joins_the_fetch_a_file_was_asked_of(ha, recordings):
    camera = ha.cameras[DEV] = Camera(recordings("day"), pace=8)
    file = asyncio.ensure_future(
        AidotSdPlaybackView(ha).get(_request(sign_sd_playback_url(DEV, KEY)))
    )
    await _until(lambda: camera.running)
    viewer = Viewer(ha)
    await viewer.get()
    assert camera.running and not file.done()
    assert isinstance(await file, web.FileResponse)
    await viewer.to_the_end()
    assert camera.asked == 1


async def test_a_viewer_who_leaves_does_not_stop_the_fetch(ha, recordings):
    camera = ha.cameras[DEV] = Camera(recordings("day"), pace=12)
    leaving = asyncio.ensure_future(Viewer(ha).get())
    await _until(lambda: camera.running)
    leaving.cancel()
    await _until(lambda: os.path.exists(_paths(ha)[1]))
    assert camera.asked == 1


async def test_a_download_during_a_play_waits_for_its_file(ha, recordings, monkeypatch):
    async def _to_mp4(self, *args):
        raise AssertionError("it is being converted for the viewer already")

    monkeypatch.setattr(AidotSdPlaybackView, "_to_mp4", _to_mp4)
    camera = ha.cameras[DEV] = Camera(recordings("day"), pace=8)
    await Viewer(ha).get()
    response = await AidotSdPlaybackView(ha).get(
        _request(sign_sd_playback_url(DEV, KEY), dl="1")
    )
    assert response.headers["Content-Disposition"].startswith("attachment;")
    assert camera.asked == 1


# --------------------------------------------------------------------------- #
# When it does not go well
# --------------------------------------------------------------------------- #
async def test_stop_ends_the_playlist_with_what_there_is(ha, recordings, tmp_path):
    camera = ha.cameras[DEV] = Camera(recordings("day"))
    viewer = Viewer(ha)
    await viewer.get()
    # The clip page sends its Stop to the URL it plays.
    assert (await viewer.view.post(_request(viewer.url))).status == 204
    await viewer.to_the_end()
    assert 6 <= sum(viewer.durations) < SECONDS and camera.asked == 1
    got = await _played(viewer, tmp_path)
    assert got["video"].times[-1] == pytest.approx(sum(viewer.durations), abs=0.2)
    assert (await viewer.view.post(_request(viewer.url))).status == 409
    # Kept for a while, as before.
    raw, out_any, _webkit = _paths(ha)
    await _until(lambda: os.path.exists(out_any))
    assert os.path.exists(raw.replace(".ts", ".incomplete"))


async def test_a_fetch_that_fails_midway_ends_the_playlist(ha, recordings, tmp_path):
    camera = ha.cameras[DEV] = Camera(recordings("day"), fail_at=12)
    viewer = Viewer(ha, url=sign_sd_playlist_url(DEV, KEY, now=time.time() - 1))
    await viewer.to_the_end()
    assert 8 <= sum(viewer.durations) <= 12
    await _played(viewer, tmp_path)
    assert not any(os.path.exists(p) for p in _paths(ha))
    # The player asking again does not wake the camera again; a new tap does.
    await viewer.get()
    assert camera.asked == 1
    again = Viewer(ha, url=sign_sd_playlist_url(DEV, KEY, now=time.time() + 2))
    await again.get()
    assert camera.asked == 2 and again.uris[0] != viewer.uris[0]


@pytest.mark.parametrize(
    ("outcome", "status", "words"),
    [("failed", 503, "try again"), ("refused", 502, "refused")],
)
async def test_what_cannot_play_is_said_as_it_was(ha, outcome, status, words):
    asked = []

    async def _capture(record, part):
        asked.append(part)
        # Something came, but nothing to make a picture of.
        pathlib.Path(part).write_bytes(b"x" * 1000)
        return outcome

    camera = ha.cameras[DEV] = Camera(pathlib.Path(__file__))
    camera.async_capture_sd_recording = _capture
    viewer = Viewer(ha)
    for _ in range(3):  # Home Assistant's player asks three times for one tap
        response = await viewer.get()
        assert response.status == status and words in response.text
        assert ("Retry-After" in response.headers) is (status == 503)
    assert len(asked) == 1


async def test_a_picture_nobody_can_convert_is_said_before_the_fetch_ends(
    ha, recordings, monkeypatch
):
    async def _plans(self):
        return [("libx264", [], ["-c:v", "no_such_encoder"])]

    monkeypatch.setattr(proxy.AidotVideoProxyView, "_encoder_plans", _plans)
    camera = ha.cameras[DEV] = Camera(recordings("day"))
    response = await Viewer(ha).get()
    assert response.status == 502 and "converted" in response.text
    assert camera.running
    # The recording is kept all the same.
    await _until(lambda: os.path.exists(_paths(ha)[0]))


@pytest.mark.parametrize("after", [None, 5])
async def test_a_hardware_encoder_that_fails_loses_nothing(
    ha, recordings, tmp_path, monkeypatch, after
):
    """At once, or with 5 s converted, some of which a viewer has had."""
    binary = tmp_path / "ffmpeg-hw"
    convert = 'ffmpeg "$@"\n' if after else ""
    binary.write_text(f"#!/bin/sh\n{convert}exit 1\n")
    binary.chmod(0o755)
    monkeypatch.setattr(proxy, "library_ffmpeg_binary", lambda: str(binary))
    hardware = ("h264_hw", [], [*SOFTWARE[2], "-t", str(after)])

    async def _plans(self):
        return [hardware, SOFTWARE]

    monkeypatch.setattr(proxy.AidotVideoProxyView, "_encoder_plans", _plans)
    camera = ha.cameras[DEV] = Camera(recordings("day"))
    viewer = Viewer(ha)
    await viewer.get()
    assert camera.running
    await viewer.to_the_end()
    assert camera.asked == 1
    assert sum(viewer.durations) == pytest.approx(SECONDS, abs=0.1)
    assert viewer.text.count("#EXT-X-DISCONTINUITY\n") == (1 if after else 0)
    assert viewer.text.count("#EXT-X-MAP") == (2 if after else 1)
    if not after:
        _is_whole(await _played(viewer, tmp_path), 20)
    await _until(lambda: os.path.exists(_paths(ha)[1]))
    _is_whole(_decoded(_paths(ha)[1]), 20)


async def test_a_recording_is_kept_though_the_hardware_ffmpeg_is_gone(
    ha, recordings, tmp_path, monkeypatch
):
    """The library proved it once, and it has been taken off the disk since."""
    gone = str(tmp_path / "ffmpeg-hw")
    monkeypatch.setattr(proxy, "library_ffmpeg_binary", lambda: gone)

    async def _plans(self):
        return [("h264_hw", [], ["-c:v", "h264_hw"]), SOFTWARE]

    monkeypatch.setattr(proxy.AidotVideoProxyView, "_encoder_plans", _plans)
    converted = []
    to_mp4 = AidotSdPlaybackView._to_mp4

    async def _to_mp4(self, *args):
        converted.append(args)
        return await to_mp4(self, *args)

    monkeypatch.setattr(AidotSdPlaybackView, "_to_mp4", _to_mp4)
    ha.cameras[DEV] = Camera(recordings("day"), pace=24)
    viewer = await Viewer(ha).to_the_end()
    _is_whole(await _played(viewer, tmp_path), 20)
    await _until(lambda: os.path.exists(_paths(ha)[1]))
    _is_whole(_decoded(_paths(ha)[1]), 20)
    assert not converted  # joined from what was played, not made a second time


async def test_a_hung_encoder_is_given_up_on(ha, recordings, tmp_path, monkeypatch):
    binary = tmp_path / "ffmpeg-hw"
    binary.write_text("#!/bin/sh\nexec sleep 60\n")
    binary.chmod(0o755)
    monkeypatch.setattr(proxy, "library_ffmpeg_binary", lambda: str(binary))
    monkeypatch.setattr(sd_hls, "_STUCK_S", 0.5)
    monkeypatch.setattr(sd_hls, "_FINISH_S", 0.5)

    async def _plans(self):
        return [("h264_hw", [], ["-c:v", "h264_hw"]), SOFTWARE]

    monkeypatch.setattr(proxy.AidotVideoProxyView, "_encoder_plans", _plans)
    ha.cameras[DEV] = Camera(recordings("day"), pace=24)
    viewer = await Viewer(ha).to_the_end()
    _is_whole(await _played(viewer, tmp_path), 20)


async def test_a_file_left_by_a_killed_home_assistant_is_not_played(ha, recordings):
    raw = _paths(ha)[0]
    os.makedirs(os.path.dirname(raw))
    pathlib.Path(raw.replace(".ts", ".part.ts")).write_bytes(b"old" * 1000)
    # The camera's own check: the file is gone when it is asked to write it.
    ha.cameras[DEV] = Camera(recordings("day"), pace=24)
    await Viewer(ha).to_the_end()


# --------------------------------------------------------------------------- #
# Who may ask for what
# --------------------------------------------------------------------------- #
async def test_a_signature_is_good_for_one_view_only(ha):
    async def _capture(record, part):
        raise AssertionError("nothing is fetched for a bad signature")

    ha.cameras[DEV] = Camera(pathlib.Path(__file__))
    ha.cameras[DEV].async_capture_sd_recording = _capture
    playlist, file = AidotSdPlaylistView(ha), AidotSdPlaybackView(ha)
    ours = sign_sd_playlist_url(DEV, KEY)
    for view, url in (
        (playlist, sign_sd_playback_url(DEV, KEY)),
        (playlist, sign_sd_thumbnail_url(DEV, KEY)),
        (playlist, sign_sd_playlist_url(DEV, KEY, now=0.0)),
        (file, ours),
    ):
        assert (await view.get(_request(url))).status == 403
        assert (await view.post(_request(url))).status == 403
    for changed in ({"sig": "0" * 64}, {"key": "sd-20261027T214721-0"}):
        assert (await playlist.get(_request(ours, **changed))).status == 403
    assert (await playlist.get(_request(ours, key="../../x"))).status == 400


async def test_a_segment_url_only_names_what_a_playlist_named(ha, recordings):
    ha.cameras[DEV] = Camera(recordings("day"), pace=24)
    viewer = await Viewer(ha).to_the_end()
    token, name = viewer.uris[0].split("/")
    assert isinstance(await viewer.file(f"{token}/{name}"), web.FileResponse)
    for bad in ("0-index.m3u8", "0-s99.m4s", "1-s0.m4s", "..", "0-../0/s0.m4s", ""):
        assert (await viewer.segment_view.get(None, token, bad)).status == 404
    assert (await viewer.segment_view.get(None, "x" * 22, name)).status == 404


async def test_the_urls_lead_to_the_views(hass, hass_client_no_auth, recordings, ha):
    """Through Home Assistant's own web server, without its login."""
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "http", {})
    for view in (AidotSdPlaybackView, AidotSdPlaylistView, AidotSdSegmentView):
        hass.http.register_view(view(ha))
    client = await hass_client_no_auth()
    ha.cameras[DEV] = Camera(recordings("day"), pace=12)
    url = sign_sd_playlist_url(DEV, KEY)
    assert urlsplit(url).path.endswith(".m3u8")
    response = await client.get(url)
    assert response.status == 200
    assert response.headers["Content-Type"].startswith("application/vnd.apple.mpegurl")
    assert response.headers["Cache-Control"] == "no-store"
    text = await response.text()
    segment = re.findall(r"^[^#\n].*$", text, re.M)[0]
    # Relative to the playlist's own URL.
    where = f"{urlsplit(url).path.rsplit('/', 1)[0]}/{segment}"
    response = await client.get(where, headers={"Range": "bytes=0-7"})
    assert response.status == 206 and (await response.read())[4:8] in (
        b"styp",
        b"moof",
        b"sidx",
    )
    assert response.headers["Content-Type"] == "video/mp4"
    assert (await client.post(url)).status in (204, 409)
    assert (await client.get(sign_sd_playback_url(DEV, KEY))).status == 200


# --------------------------------------------------------------------------- #
# Which one a tap gets
# --------------------------------------------------------------------------- #
async def _resolve(hass, identifier=f"{DEV}/{KEY}", target=None):
    item = SimpleNamespace(identifier=identifier, target_media_player=target)
    media = await AidotMediaSource(hass).async_resolve_media(item)
    path = urlsplit(media.url).path
    assert (path, media.mime_type) in (
        (SD_PLAYLIST_PATH, "application/x-mpegURL"),
        (SD_PROXY_PATH, "video/mp4"),
    )
    return "playlist" if path == SD_PLAYLIST_PATH else "file"


async def test_a_recording_that_is_cached_or_cast_is_a_file(ha):
    ha.cameras[DEV] = Camera(pathlib.Path(__file__))
    assert await _resolve(ha) == "playlist"
    assert await _resolve(ha, target="media_player.tv") == "file"
    assert await _resolve(ha, f"{DEV}/{KEY}/mp4") == "file"
    raw, out_any, out_webkit = _paths(ha)
    os.makedirs(os.path.dirname(raw))
    for path in (raw, out_any, out_webkit):
        pathlib.Path(path).write_bytes(b"x")
        assert await _resolve(ha) == "file"
        os.unlink(path)
    # A fragment whose time is up is fetched again.
    pathlib.Path(raw).write_bytes(b"x")
    sd_proxy._mark_partial(raw)
    assert await _resolve(ha) == "file"
    old = time.time() - sd_proxy._PARTIAL_KEEP_S - 5
    os.utime(raw.replace(".ts", ".incomplete"), (old, old))
    assert await _resolve(ha) == "playlist"


async def test_a_play_still_being_converted_is_joined_though_all_has_arrived(ha):
    # The file would have to wait for it; the segments are there.
    ha.cameras[DEV] = Camera(pathlib.Path(__file__))
    raw = _paths(ha)[0]
    os.makedirs(os.path.dirname(raw))
    pathlib.Path(raw).write_bytes(b"x")
    play = sd_hls.SdPlay(ha, DEV, raw, False)
    sd_hls.add_play(play)
    assert await _resolve(ha) == "playlist"
    play.finish("ok")
    assert await _resolve(ha) == "file"
    await play.close()


async def test_a_second_tap_joins_the_play(ha, recordings):
    ha.cameras[DEV] = Camera(recordings("day"), pace=8)
    viewer = Viewer(ha)
    await viewer.get()
    assert await _resolve(ha) == "playlist"
    await viewer.to_the_end()
    assert await _resolve(ha) == "file"


# --------------------------------------------------------------------------- #
# Clearing up
# --------------------------------------------------------------------------- #
def _folders(hass):
    root = pathlib.Path(hass.config.path(CACHE_DIRNAME), sd_hls.HLS_DIRNAME)
    return sorted(p.name for p in root.iterdir()) if root.exists() else []


async def test_segments_go_a_while_after_the_last_use(ha, recordings, monkeypatch):
    monkeypatch.setattr(sd_hls, "_KEEP_S", 1.0)
    ha.cameras[DEV] = Camera(recordings("day"), pace=24)
    viewer = await Viewer(ha).to_the_end()
    await _until(lambda: os.path.exists(_paths(ha)[1]))
    for _ in range(6):  # used, so kept
        await asyncio.sleep(0.3)
        assert isinstance(await viewer.file(viewer.uris[0]), web.FileResponse)
    assert len(_folders(ha)) == 1
    await _until(lambda: not _folders(ha))
    assert (await viewer.file(viewer.uris[0])).status == 404
    assert os.path.exists(_paths(ha)[1])  # the kept file stays
    # The same URL still plays, off the kept capture.
    viewer.text = ""
    await viewer.to_the_end()
    assert ha.cameras[DEV].asked == 1


async def test_ending_a_camera_s_plays_removes_them_mid_way(ha, recordings):
    camera = ha.cameras[DEV] = Camera(recordings("day"))
    viewer = Viewer(ha)
    await viewer.get()
    await sd_hls.async_end_plays(device_ids=["another"])
    assert len(_folders(ha)) == 1
    await sd_hls.async_end_plays(device_ids=[DEV])
    assert _folders(ha) == [] and camera.running
    assert (await viewer.file(viewer.uris[0])).status == 404


async def test_deleting_a_recording_removes_its_segments(ha, recordings):
    ha.cameras[DEV] = Camera(recordings("day"), pace=24)
    viewer = await Viewer(ha).to_the_end()
    ha.cameras[DEV].sd_cache.records.clear()
    await async_drop_cached_recording(ha, DEV, KEY)
    assert _folders(ha) == []
    assert (await viewer.get()).status == 404


async def test_what_a_killed_home_assistant_left_is_removed(ha, recordings):
    ha.cameras[DEV] = Camera(recordings("day"), pace=24)
    await Viewer(ha).to_the_end()
    (live,) = _folders(ha)
    cache_dir = pathlib.Path(ha.config.path(CACHE_DIRNAME))
    (cache_dir / "hls" / "old" / "0").mkdir(parents=True)
    (cache_dir / "hls" / "old" / "0" / "s0.m4s").write_bytes(b"x")
    sd_hls.remove_leftovers(str(cache_dir))
    assert _folders(ha) == [live]
    sd_hls.remove_leftovers(str(cache_dir / "never-made"))


async def test_only_so_many_plays_are_kept(ha, tmp_path):
    plays = []
    for index in range(sd_hls._MAX_PLAYS + 2):
        play = sd_hls.SdPlay(ha, DEV, str(tmp_path / f"{index}.ts"), False)
        sd_hls.add_play(play)

        async def _idle(play=play):
            try:
                play.finish("ok")
                await asyncio.sleep(60)
            finally:
                await play.close()

        play.task = ha.async_create_background_task(_idle(), "idle")
        await asyncio.sleep(0.05)
        plays.append(play)
    assert list(sd_hls._plays.values()) == plays[2:]
