"""What the cloud clip view does with each outcome of making a clip.

test_proxy.py covers the signatures, the encoder plans and the sharing of one
producer between a play and a prewarm. Here: a clip that encodes lands in the
cache with no temp left behind, a URL that never resolves runs no ffmpeg, an
ffmpeg that hangs or whose player leaves is killed, and the cache keeps to
its budget whatever the disk does.
"""

import asyncio
import logging
import os
import sys
import time
import types
import urllib.parse
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp import web

from custom_components.aidot import proxy
from custom_components.aidot.proxy import (
    _HEVC_PASSTHROUGH_PLAN,
    _cache_name,
    _enforce_cache_limits,
    touch_if_usable,
    async_prewarm_events,
    get_ffmpeg_binary,
    remove_legacy_clip_cache,
    sign_playback_url,
)

_SOFTWARE = ("libx264", [], ["-c:v", "libx264"])


@pytest.fixture(autouse=True)
def _keep_the_registered_view(monkeypatch):
    """Each view made here registers itself as the prewarm target; put the
    one registered before back afterwards."""
    monkeypatch.setattr(proxy, "_instance", proxy._instance)


def _view(tmp_path):
    async def _exec(fn, *a):
        return fn(*a)

    hass = SimpleNamespace(
        config=SimpleNamespace(path=lambda *a: str(tmp_path)),
        async_add_executor_job=_exec,
        data={},
    )
    view = proxy.AidotVideoProxyView(hass)

    async def _plans():
        return [_SOFTWARE]

    view._encoder_plans = _plans
    return view


def _ffmpeg(view, answers):
    """ffmpeg answering ``answers`` in turn, writing its output on rc 0."""
    runs: list[list[str]] = []
    it = iter(answers)

    async def _run(argv):
        runs.append(argv)
        rc = next(it)
        if rc == 0:
            with open(argv[-1], "wb") as fh:
                fh.write(b"mp4")
        return rc, b"" if rc == 0 else b"Invalid data"

    view._run_ffmpeg = _run
    return runs


@pytest.fixture
def cameras(monkeypatch):
    found: dict = {}
    monkeypatch.setattr(proxy, "get_camera_coordinators", lambda _hass: found)
    return found


def _camera(url=None, raises=None):
    media = AsyncMock(side_effect=raises, return_value=(url, "application/x-mpegURL"))
    return SimpleNamespace(
        device_client=SimpleNamespace(
            async_get_event_video_media=media,
            async_get_event_video_url=AsyncMock(return_value=None),
        )
    )


# --------------------------------------------------------------------------- #
# Making the clip
# --------------------------------------------------------------------------- #
async def test_an_hevc_clip_is_remuxed_first_and_cached_with_no_temp_left(
    tmp_path, cameras, caplog
):
    cameras["dev"] = _camera("https://cdn.example/clip.m3u8?Signature=secret")
    view = _view(tmp_path)
    runs = _ffmpeg(view, [0])
    cache = tmp_path / "clip_hevc.mp4"
    with caplog.at_level(logging.DEBUG, logger=proxy.__name__):
        outcome = await view._transcode_to_cache("dev", "v1:e", str(cache), hevc=True)
    assert outcome == "ok"
    assert cache.read_bytes() == b"mp4"
    assert not (tmp_path / "clip_hevc.mp4.part").exists()
    (argv,) = runs
    assert argv[argv.index("-c:v") + 1 : argv.index("-c:v") + 4] == list(
        _HEVC_PASSTHROUGH_PLAN[2][1:]
    )
    # The signed media URL is a bearer credential: never in the log.
    assert "<signed-url>" in caplog.text and "Signature=secret" not in caplog.text


async def test_a_clip_that_never_resolves_runs_no_ffmpeg(
    tmp_path, cameras, monkeypatch
):
    monkeypatch.setattr(proxy, "_CLIP_READY_RETRIES", 0)
    view = _view(tmp_path)
    runs = _ffmpeg(view, [])
    cache = tmp_path / "clip.mp4"
    assert await view._transcode_to_cache("dev", "v1:e", str(cache)) == "not_ready"
    assert runs == [] and os.listdir(tmp_path) == []


async def test_a_url_that_cannot_be_refreshed_after_a_failed_encode_is_a_failure(
    tmp_path, cameras
):
    # The first URL resolved and every plan failed on it; the cloud then has
    # no fresh one. That is an encode failure (502), not "not ready" (503).
    calls = []

    async def _media(event):
        calls.append(event)
        return ("https://cdn.example/clip.m3u8", "x") if len(calls) == 1 else None

    cam = _camera()
    cam.device_client.async_get_event_video_media = _media
    cameras["dev"] = cam
    view = _view(tmp_path)
    runs = _ffmpeg(view, [1])
    cache = tmp_path / "clip.mp4"
    assert await view._transcode_to_cache("dev", "v1:e", str(cache)) == "failed"
    assert len(runs) == 1 and len(calls) == 2
    assert os.listdir(tmp_path) == []


async def test_resolving_asks_the_camera_and_never_raises(tmp_path, cameras, caplog):
    view = _view(tmp_path)
    with caplog.at_level(logging.DEBUG, logger=proxy.__name__):
        assert await view._resolve_url("dev", "v1:e") is None
        assert "no coordinator" in caplog.text
        cameras["dev"] = _camera(raises=TimeoutError("cloud slow"))
        assert await view._resolve_url("dev", "v1:e") is None
        assert "resolve failed" in caplog.text
    cameras["dev"] = _camera("https://cdn.example/clip.m3u8")
    assert await view._resolve_url("dev", "v1:e") == "https://cdn.example/clip.m3u8"


# --------------------------------------------------------------------------- #
# The ffmpeg process
# --------------------------------------------------------------------------- #
def _python(code: str) -> list[str]:
    """A stand-in ffmpeg: this interpreter running ``code``."""
    return [sys.executable, "-c", code]


async def test_ffmpeg_s_exit_code_and_stderr_come_back(tmp_path):
    view = _view(tmp_path)
    rc, err = await view._run_ffmpeg(
        _python("import sys; sys.stderr.write('bad input'); sys.exit(3)")
    )
    assert (rc, err) == (3, b"bad input")


async def test_an_ffmpeg_that_hangs_is_killed_at_the_ceiling(
    tmp_path, monkeypatch, caplog
):
    monkeypatch.setattr(proxy, "_TRANSCODE_TIMEOUT", 0.2)
    view = _view(tmp_path)
    started = time.monotonic()
    rc, err = await view._run_ffmpeg(_python("import time; time.sleep(30)"))
    assert (rc, err) == (-1, b"transcode timed out")
    assert time.monotonic() - started < 10
    assert "killing ffmpeg" in caplog.text


async def test_an_ffmpeg_whose_request_is_cancelled_is_killed(tmp_path, monkeypatch):
    procs = []
    real_exec = asyncio.create_subprocess_exec

    async def _exec(*argv, **kw):
        procs.append(await real_exec(*argv, **kw))
        return procs[-1]

    monkeypatch.setattr(proxy.asyncio, "create_subprocess_exec", _exec)
    view = _view(tmp_path)
    run = asyncio.ensure_future(
        view._run_ffmpeg(_python("import time; time.sleep(30)"))
    )
    while not procs:
        await asyncio.sleep(0.01)
    run.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run
    assert procs[0].returncode is not None, "the ffmpeg was not left running"


async def test_a_cancel_as_ffmpeg_ends_is_still_a_cancel(tmp_path, monkeypatch):
    """Killing what has just ended raises, and that took the cancellation's
    place: a card recording's play that was ended went on for ten minutes, and
    unloading the integration waited for it."""

    class _Ended:
        returncode = 0

        async def communicate(self):
            await asyncio.Event().wait()

        def kill(self):
            raise ProcessLookupError

        async def wait(self):
            return 0

    async def _exec(*_argv, **_kw):
        return _Ended()

    monkeypatch.setattr(proxy.asyncio, "create_subprocess_exec", _exec)
    run = asyncio.ensure_future(_view(tmp_path)._run_ffmpeg(["ffmpeg"]))
    await asyncio.sleep(0.01)
    run.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run


# --------------------------------------------------------------------------- #
# The view
# --------------------------------------------------------------------------- #
class _Req:
    def __init__(self, query, ua="Mozilla/5.0 (X11) Chrome/120"):
        self.query = query
        self.headers = {"User-Agent": ua}


def _signed(event="v1:e"):
    url = sign_playback_url("dev", event)
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))


async def test_a_cached_clip_is_served_without_waiting_on_anything(tmp_path):
    view = _view(tmp_path)
    view._transcode_to_cache = AsyncMock()
    (tmp_path / f"{_cache_name('v1:e')}.mp4").write_bytes(b"mp4")
    resp = await view.get(_Req(_signed()))
    assert isinstance(resp, web.FileResponse)
    view._transcode_to_cache.assert_not_awaited()
    assert not proxy._EVENT_LOCKS


async def test_a_request_without_an_event_is_a_bad_request(tmp_path):
    view = _view(tmp_path)
    resp = await view.get(_Req({k: v for k, v in _signed().items() if k != "event"}))
    assert resp.status == 400


async def test_an_unsafe_event_is_never_prewarmed(tmp_path):
    view = _view(tmp_path)
    view._transcode_to_cache = AsyncMock()
    await view.warm("dev", "../../etc/passwd")
    view._transcode_to_cache.assert_not_awaited()


async def test_prewarming_needs_the_view_and_warms_only_the_newest(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(proxy, "_instance", None)
    await async_prewarm_events("dev", ["v1:a"])  # nothing registered: a no-op
    view = _view(tmp_path)
    assert proxy._instance is view
    warmed = []

    async def _warm(device_id, event):
        warmed.append(event)

    view.warm = _warm
    events = [f"v1:{n}" for n in range(proxy._PREWARM_COUNT + 3)]
    await async_prewarm_events("dev", events)
    assert warmed == events[: proxy._PREWARM_COUNT]


def test_home_assistant_s_configured_ffmpeg_is_used_when_there_is_one(monkeypatch):
    fake = types.ModuleType("homeassistant.components.ffmpeg")
    fake.get_ffmpeg_manager = lambda hass: SimpleNamespace(binary="/opt/ffmpeg")
    monkeypatch.setitem(sys.modules, "homeassistant.components.ffmpeg", fake)
    assert get_ffmpeg_binary(object()) == "/opt/ffmpeg"

    def _not_set_up(hass):
        raise KeyError("ffmpeg")

    fake.get_ffmpeg_manager = _not_set_up
    assert get_ffmpeg_binary(object()) == "ffmpeg"


# --------------------------------------------------------------------------- #
# The cache on disk
# --------------------------------------------------------------------------- #
def test_a_cached_file_that_cannot_be_touched_is_still_served(tmp_path, monkeypatch):
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"mp4")

    def _read_only(path, times):
        raise PermissionError(path)

    monkeypatch.setattr(proxy.os, "utime", _read_only)
    assert touch_if_usable(str(clip)) is True
    assert touch_if_usable(str(tmp_path / "missing.mp4")) is False


def test_the_cache_drops_the_oldest_clips_to_stay_in_budget(tmp_path):
    now = time.time()
    for age, name in [(30, "old.mp4"), (20, "mid.mp4"), (10, "new.mp4")]:
        path = tmp_path / name
        path.write_bytes(b"x" * 100)
        os.utime(path, (now - age, now - age))
    (tmp_path / "notes.txt").write_bytes(b"y" * 1000)  # not the cache's
    (tmp_path / "gone.mp4").symlink_to(tmp_path / "nowhere")  # vanished
    _enforce_cache_limits(str(tmp_path), 200, 3600)
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "gone.mp4",
        "mid.mp4",
        "new.mp4",
        "notes.txt",
    ]


def test_a_cache_directory_that_is_not_there_is_left_alone(tmp_path):
    _enforce_cache_limits(str(tmp_path / "never-made"), 0, 0)
    assert list(tmp_path.iterdir()) == []


def test_an_old_cache_that_cannot_be_read_or_emptied_is_left(tmp_path, monkeypatch):
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    (legacy / "a.mp4").write_bytes(b"x")
    (legacy / "b.mp4").write_bytes(b"x")
    real_listdir, real_unlink = os.listdir, os.unlink

    def _no_list(path):
        raise PermissionError(path)

    monkeypatch.setattr(proxy.os, "listdir", _no_list)
    assert remove_legacy_clip_cache(str(legacy)) == 0
    monkeypatch.setattr(proxy.os, "listdir", real_listdir)

    def _busy(path):
        if path.endswith("a.mp4"):
            raise PermissionError(path)
        real_unlink(path)

    monkeypatch.setattr(proxy.os, "unlink", _busy)
    assert remove_legacy_clip_cache(str(legacy)) == 1
    assert [p.name for p in legacy.iterdir()] == ["a.mp4"]
