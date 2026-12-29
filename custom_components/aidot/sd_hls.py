"""Play a card recording while it is still being fetched, as HLS.

A recording comes off the card about as fast as it plays, so waiting for the
finished file means waiting for the clip's whole length. The library writes
the capture as an MPEG-TS that only ever grows (``growing=True``); here one
ffmpeg follows it from its start, converts it for one kind of client and cuts
it into short fMP4 segments, and a playlist of those is what the player gets.

A play (:class:`SdPlay`) is one recording converted for one kind of client:
H.264 for ordinary browsers, the camera's HEVC for Apple WebKit. Every viewer
of that kind shares it, and both kinds share the capture. Its segments live in
a folder of their own under the clip cache, named by a random token that is
also what a segment's URL carries, and go some minutes after the last request.

sd_proxy.py owns the rest: the signed playlist URL, the capture, the encoder
plans and the cached MP4 a replay or a download is served.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import secrets
import shutil
import time
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import BinaryIO

from homeassistant.core import HomeAssistant

from .proxy import ensure_dir, ffmpeg_stderr_line

_LOGGER = logging.getLogger(__name__)

#: Where the plays' folders are, in the clip cache directory.
HLS_DIRNAME = "hls"

#: Seconds of picture in a segment, where the picture is converted. A copied
#: one can only be cut at the camera's own keyframes, 4 s apart.
SEGMENT_S = 2
#: What the playlist gives as the longest segment. RFC 8216 does not let it
#: change once it is served, so it is the longest either kind makes.
_TARGET_S = 4
#: What there must be before the playlist is first answered: three segments of
#: a converted picture, two of a copied one.
_READY_SEGMENTS = 2
_READY_S = 6
#: The same for a picture of few frames a second. The camera sends its sound in
#: pieces that overlap, so towards its end it arrives slower than it plays: a
#: night clip begun on 6 s paused three times for 1 s (A001064, 2026-12-26).
_READY_SLOW_S = 10
#: Copied, its segments are twice as long, so each is finished later: begun on
#: 12 s it still paused twice, for 5 s in all.
_READY_SLOW_COPIED_S = 16
#: How far behind the newest segment a player may be: more than any recording
#: lasts. hls.js, as Home Assistant sets it up, plays up to twice as fast to
#: catch up with a live stream, and until the end is known this looks like one.
_HOLD_BACK_S = 600

#: At this many frames a second or fewer (a night clip has 4) libx264 is not to
#: look ahead: the some 15 frames it holds back for that are 3 s then. By day
#: they are under a second, and make the file smaller.
SLOW_FPS = 8

#: How often the growing file and ffmpeg's list are looked at again.
_POLL_S = 0.25
_CHUNK = 256 * 1024
#: ffmpeg taking nothing for this long, or not ending this long after its
#: input has, has hung.
_STUCK_S = 30.0
_FINISH_S = 300.0

#: How long a play is kept after its last request, and one that came to
#: nothing: long enough for the player's own retries of the same tap.
_KEEP_S = 600.0
_KEEP_FAILED_S = 30.0
#: Most plays kept at a time; the oldest finished one goes first.
_MAX_PLAYS = 8

#: Where a capture is being written, by the path it will have when finished.
#: Set for exactly as long as it is.
growing: dict[str, str] = {}

_plays: dict[str, SdPlay] = {}  # by token
_current: dict[tuple[str, bool], SdPlay] = {}  # by recording and kind

_SEGMENT_NAME = re.compile(r"s\d+\.m4s")
_INIT = "init.mp4"
_INDEX = "index.m3u8"

#: Encoders that make a forced keyframe one a segment can start with only when
#: told to.
_FORCED_IDR = {"h264_nvenc": "-forced-idr", "h264_qsv": "-forced_idr"}


#: Every picture lasts until the next one. ffmpeg gives each the same length,
#: and where pictures are missing at the start of a segment it then puts the
#: next one straight after the last, seconds early, with an offset below zero
#: that hls.js reads as one of 13 hours: the player stops there.
_TRUE_LENGTHS = r"setts=duration=if(eq(NEXT_PTS\,NOPTS)\,DURATION\,NEXT_PTS-PTS)"

#: hls.js cannot go on into a segment without sound: Chrome stood still 2 s
#: before the end of a night clip. The library ends the sound with the picture;
#: here holes in it are filled, and the last picture is covered. (Padding without
#: an end and -shortest left 9 s of silence after the picture on a Raspberry Pi 5:
#: that keeps back no more than 10 s of it.)
_WHOLE_SOUND = "aresample=async=1:first_pts=0,apad=pad_dur=0.3"


@dataclass(frozen=True)
class Segment:
    """One finished segment: which ffmpeg run made it, its file and length."""

    run: int
    file: str
    seconds: float


def _read_run(folder: str, run: int) -> list[Segment]:
    """The segments a run has finished, from the list ffmpeg keeps of them."""
    try:
        with open(os.path.join(folder, str(run), _INDEX), encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return []
    found: list[Segment] = []
    seconds = 0.0
    for line in lines:
        if line.startswith("#EXTINF:"):
            seconds = float(line[len("#EXTINF:") :].split(",", 1)[0])
        elif _SEGMENT_NAME.fullmatch(line):
            found.append(Segment(run, line, seconds))
    return found


def playlist_text(
    token: str, segments: Sequence[Segment], ended: bool, *, hold_back: bool = True
) -> str:
    """The media playlist (RFC 8216) of ``segments``.

    An EVENT playlist: it is only added to, so a viewer can go back to any
    part of it. URIs are relative to the playlist's own. ``hold_back`` is for
    hls.js, in whatever browser: Apple's own player lets a viewer skip only to
    what is that far behind the newest segment, which is nowhere (AVPlayer,
    macOS 27.2).
    """
    longest = max(int(s.seconds + 0.5) for s in segments)
    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:7",
        f"#EXT-X-TARGETDURATION:{max(_TARGET_S, longest)}",
        "#EXT-X-MEDIA-SEQUENCE:0",
        "#EXT-X-PLAYLIST-TYPE:EVENT",
        "#EXT-X-INDEPENDENT-SEGMENTS",
        # From the start, not from what is newest.
        "#EXT-X-START:TIME-OFFSET=0,PRECISE=YES",
    ]
    if hold_back:
        lines.append(f"#EXT-X-SERVER-CONTROL:HOLD-BACK={_HOLD_BACK_S}")
    run: int | None = None
    for segment in segments:
        if segment.run != run:
            if run is not None:
                # Another encoder took over: its own header, its own clock.
                lines.append("#EXT-X-DISCONTINUITY")
            run = segment.run
            lines.append(f'#EXT-X-MAP:URI="{token}/{run}-{_INIT}"')
        lines += [f"#EXTINF:{segment.seconds:.6f},", f"{token}/{run}-{segment.file}"]
    if ended:
        lines.append("#EXT-X-ENDLIST")
    return "\n".join(lines) + "\n"


def segment_argv(
    binary: str,
    *,
    encoder: str | None,
    input_args: Sequence[str],
    video_args: Sequence[str],
    audio: str | None,
    slow: bool,
    start_at: float,
    patient: bool,
) -> list[str]:
    """The ffmpeg command that cuts the capture on its stdin into segments.

    It runs in the folder it writes to. ``encoder`` None copies the picture.
    ``slow`` is for a picture of few frames a second (SLOW_FPS).
    ``start_at`` leaves out what an earlier run has already made. ``patient``
    lets ffmpeg study the input for its own 5 s before anything is written.
    """
    argv = [binary, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *input_args]
    if not patient:
        argv += ["-analyzeduration", "1500000", "-fpsprobesize", "0"]
    argv += ["-f", "mpegts", "-i", "pipe:0", "-map", "0:v:0"]
    if audio:
        argv += ["-map", "0:a:0"]
    if start_at:
        argv += ["-ss", f"{start_at:.3f}"]
    argv += video_args
    if encoder is not None:
        argv += [
            # No B-frames: the first picture is then at 0, not two frames in.
            "-bf",
            "0",
            "-g",
            "60",
            "-force_key_frames",
            f"expr:gte(t,n_forced*{SEGMENT_S})",
            # Every frame at its own time. The hls muxer would otherwise have
            # a constant rate, and the encoder's clock ticks once a frame,
            # which at a night clip's 4 a second is 0.1 s off the sound.
            "-fps_mode",
            "vfr",
            "-enc_time_base:v",
            "1:90000",
        ]
        if slow and encoder == "libx264":
            argv += ["-tune", "zerolatency"]
        if encoder in _FORCED_IDR:
            argv += [_FORCED_IDR[encoder], "1"]
    argv += ["-bsf:v", _TRUE_LENGTHS]
    if audio:
        # Two channels: with one, at the cameras' 16 kHz, the encoder of ffmpeg
        # 9.1 never ends where sound begins after a second or more of silence.
        argv += ["-af", _WHOLE_SOUND, "-c:a", "aac", "-ac", "2"]
    return [
        *argv,
        "-f",
        "hls",
        "-hls_time",
        str(SEGMENT_S),
        "-hls_playlist_type",
        "event",
        "-hls_segment_type",
        "fmp4",
        "-hls_fmp4_init_filename",
        _INIT,
        "-hls_segment_filename",
        "s%d.m4s",
        # Files get their names once they are whole.
        "-hls_flags",
        "temp_file",
        _INDEX,
    ]


def _open_capture(raw_path: str) -> BinaryIO | None:
    """The capture as it is now, if anything has been written of it."""
    part = growing.get(raw_path)
    # In this order: it is moved from the first to the second.
    for path in (part, raw_path) if part else (raw_path,):
        try:
            source = open(path, "rb")  # noqa: SIM115 - the caller closes it
        except OSError:
            continue
        try:
            size = os.fstat(source.fileno()).st_size
        except OSError:
            size = 0
        if size:
            return source
        source.close()
    return None


def _identity(stat: os.stat_result) -> tuple[int, int, int]:
    return stat.st_dev, stat.st_ino, stat.st_size


class SdPlay:
    """One recording being played by clients of one kind."""

    def __init__(
        self, hass: HomeAssistant, device_id: str, raw_path: str, webkit: bool
    ) -> None:
        self.hass = hass
        self.device_id = device_id
        self.raw_path = raw_path
        self.webkit = webkit
        self.token = secrets.token_urlsafe(16)
        self.folder = os.path.join(os.path.dirname(raw_path), HLS_DIRNAME, self.token)
        self.task: asyncio.Task[None] | None = None
        #: Set once no more segments will come.
        self.done = asyncio.Event()
        self.outcome = "ok"
        self._ended_at: float | None = None
        self._last_used = time.monotonic()
        self._runs: list[list[Segment]] = []
        self._whole_of: tuple[int, int, int] | None = None
        #: A picture of few frames a second (SLOW_FPS).
        self.slow = False
        #: The segments were made without the sound, which had not begun.
        self.unheard = False

    @property
    def segments(self) -> list[Segment]:
        return [segment for run in self._runs for segment in run]

    @property
    def seconds(self) -> float:
        """How much of the recording is in the segments."""
        return sum(segment.seconds for segment in self.segments)

    def answers(self, minted: float) -> bool:
        """Whether a URL signed at ``minted`` is served from this play: any
        while it runs; once it has ended only those from before it did, so a
        new tap after a failure asks the camera again and the player's own
        retries do not."""
        return self._ended_at is None or minted < self._ended_at

    def finish(self, outcome: str) -> None:
        """Say that no more segments will come, and why. The first call counts."""
        if not self.done.is_set():
            self.outcome = outcome
            self._ended_at = time.time()
            self.done.set()

    # -- What a client asks for ----------------------------------------------

    async def ready(self) -> None:
        """Wait until there is enough to start playing, or there will be no more."""
        while True:
            self._last_used = time.monotonic()
            ended = self.done.is_set()
            await self._refresh()
            enough = _READY_S
            if self.slow:
                enough = _READY_SLOW_COPIED_S if self.webkit else _READY_SLOW_S
            if ended or (
                len(self.segments) >= _READY_SEGMENTS and self.seconds >= enough
            ):
                return
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(_POLL_S):
                    await self.done.wait()

    def playlist(self, *, hold_back: bool = True) -> str | None:
        """The playlist as it stands; None when there is nothing to play."""
        segments = self.segments
        if not segments:
            return None
        return playlist_text(
            self.token, segments, self.done.is_set(), hold_back=hold_back
        )

    def file(self, name: str) -> str | None:
        """The path of the file a playlist of this play names, else None.

        ``name`` comes off a URL: it is looked up, never made into a path.
        """
        self._last_used = time.monotonic()
        for run, segments in enumerate(self._runs):
            for file in (_INIT, *(s.file for s in segments)) if segments else ():
                if name == f"{run}-{file}":
                    return os.path.join(self.folder, str(run), file)
        return None

    async def _refresh(self) -> None:
        run = len(self._runs) - 1
        if run < 0:
            return
        found = await self.hass.async_add_executor_job(_read_run, self.folder, run)
        # A playlist only ever grows, whichever of two reads ends last.
        if run < len(self._runs) and len(found) > len(self._runs[run]):
            self._runs[run] = found

    # -- Making the segments -------------------------------------------------

    async def open(self, capture: asyncio.Task[str]) -> BinaryIO | None:
        """The capture's file once there is something in it; None if it ended
        without."""
        while True:
            over = capture.done()
            source = await self.hass.async_add_executor_job(
                _open_capture, self.raw_path
            )
            if source is not None or over:
                return source
            await asyncio.wait((capture,), timeout=_POLL_S)

    async def run(
        self, argv: list[str], source: BinaryIO, capture: asyncio.Task[str]
    ) -> bool:
        """One ffmpeg (``segment_argv``) over the whole capture, from its
        start; True when it did all of it. A run after one that failed goes
        on from the ``seconds`` there are."""
        first = not self.segments
        self._runs.append([])
        folder = os.path.join(self.folder, str(len(self._runs) - 1))
        await self.hass.async_add_executor_job(ensure_dir, folder)
        ok = await self._run_ffmpeg(argv, folder, source, capture)
        await self._refresh()
        if ok and first:
            stat = await self.hass.async_add_executor_job(os.fstat, source.fileno())
            self._whole_of = _identity(stat)
        return ok

    async def _run_ffmpeg(
        self,
        argv: list[str],
        folder: str,
        source: BinaryIO,
        capture: asyncio.Task[str],
    ) -> bool:
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                cwd=folder,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as exc:
            _LOGGER.debug("card recording segments: %s", exc)
            return False
        assert proc.stdin is not None and proc.stderr is not None
        errors = asyncio.ensure_future(_first_lines(proc.stderr))
        feeding = asyncio.ensure_future(self._feed(source, proc.stdin, capture))
        leaving = asyncio.ensure_future(proc.wait())
        fed = False
        try:
            await asyncio.wait((feeding, leaving), return_when=asyncio.FIRST_COMPLETED)
            fed = feeding.done() and feeding.exception() is None
            if fed:
                proc.stdin.close()
                await asyncio.wait((leaving,), timeout=_FINISH_S)
        finally:
            feeding.cancel()
            if proc.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
            await asyncio.wait((feeding, leaving, errors))
            if not feeding.cancelled():
                feeding.exception()  # ffmpeg has gone; its own words are below
        if fed and proc.returncode == 0:
            return True
        _LOGGER.debug(
            "card recording segments failed rc=%s: %s",
            proc.returncode,
            ffmpeg_stderr_line(errors.result()),
        )
        return False

    async def _feed(
        self,
        source: BinaryIO,
        stdin: asyncio.StreamWriter,
        capture: asyncio.Task[str],
    ) -> None:
        """Hand ffmpeg the file as it grows, until the capture has ended and
        all of it is handed over."""
        offset = 0
        while True:
            # Asked before the read, so nothing written before the end is missed.
            over = capture.done()
            chunk = await self.hass.async_add_executor_job(
                os.pread, source.fileno(), _CHUNK, offset
            )
            if chunk:
                offset += len(chunk)
                stdin.write(chunk)
                async with asyncio.timeout(_STUCK_S):
                    await stdin.drain()
            elif over:
                return
            else:
                await asyncio.wait((capture,), timeout=_POLL_S)

    # -- Afterwards ----------------------------------------------------------

    def join(self) -> str | None:
        """Blocking: the segments as one file, if they are all of what the
        finished capture holds and one encoder made them; else None."""
        # Only a run that found no segments before it sets _whole_of, and it is
        # the last: all the segments are its own.
        segments = self.segments
        if self._whole_of is None or self.unheard or not segments:
            return None
        folder = os.path.join(self.folder, str(len(self._runs) - 1))
        try:
            if _identity(os.stat(self.raw_path)) != self._whole_of:
                return None
            joined = os.path.join(self.folder, "joined.mp4")
            with open(joined, "wb") as out:
                for file in (_INIT, *(s.file for s in segments)):
                    with open(os.path.join(folder, file), "rb") as part:
                        shutil.copyfileobj(part, out)
        except OSError:
            return None
        return joined

    async def expire(self) -> None:
        """Return when nobody has asked for anything for a while."""
        keep = _KEEP_S if self.segments else _KEEP_FAILED_S
        while True:
            left = self._last_used + keep - time.monotonic()
            if left <= 0:
                return
            await asyncio.sleep(left)

    async def close(self) -> None:
        """Forget the play and remove its files."""
        self._runs = []
        self.finish("unavailable")
        _plays.pop(self.token, None)
        key = (self.raw_path, self.webkit)
        if _current.get(key) is self:
            del _current[key]
        await self.hass.async_add_executor_job(_remove_folder, self.folder)


async def _first_lines(stream: asyncio.StreamReader) -> bytes:
    """Read ``stream`` to its end; the start of it. A damaged recording can
    make ffmpeg write a line for every frame."""
    kept = b""
    while chunk := await stream.read(4096):
        kept = (kept + chunk)[:4096]
    return kept


def _remove_folder(folder: str) -> None:
    shutil.rmtree(folder, ignore_errors=True)


def add_play(play: SdPlay) -> None:
    """Make ``play`` the one its recording and kind are served from."""
    idle = [p for p in _plays.values() if p.done.is_set() and p.task is not None]
    for old in idle[: max(0, len(_plays) - _MAX_PLAYS + 1)]:
        assert old.task is not None
        old.task.cancel()
    _plays[play.token] = play
    _current[(play.raw_path, play.webkit)] = play


def find_play(raw_path: str, webkit: bool) -> SdPlay | None:
    return _current.get((raw_path, webkit))


def is_playing(raw_path: str) -> bool:
    """Whether a recording is being played while it is fetched right now."""
    return any(p.raw_path == raw_path and not p.done.is_set() for p in _plays.values())


def segment_file(token: str, name: str) -> str | None:
    """The file a playlist's URL names, or None."""
    play = _plays.get(token)
    return play.file(name) if play is not None else None


async def async_end_plays(
    *, device_ids: Collection[str] = (), raw_path: str | None = None
) -> None:
    """End the plays of these cameras, or of one recording, and remove their
    segments. The fetch itself is not stopped."""
    tasks = [
        play.task
        for play in _plays.values()
        if play.task is not None
        and (play.device_id in device_ids or play.raw_path == raw_path)
    ]
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.wait(tasks)


def remove_leftovers(cache_dir: str) -> None:
    """Blocking: remove the folders of plays that are not there any more (Home
    Assistant was killed while they were)."""
    root = os.path.join(cache_dir, HLS_DIRNAME)
    try:
        names = os.listdir(root)
    except OSError:
        return
    for name in names:
        if name not in _plays:
            _remove_folder(os.path.join(root, name))
