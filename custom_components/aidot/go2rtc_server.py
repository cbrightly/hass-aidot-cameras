"""A go2rtc this integration runs itself, for an install with no other one.

The cameras publish into a go2rtc, and Home Assistant's own cannot take a
published stream (see go2rtc_target). An install with nothing answering on
port 1984 therefore had no live view for an SDES camera (the battery and PTZ
models) until its owner installed a second go2rtc.

Home Assistant OS and Container ship the go2rtc program; Home Assistant runs
its own server from it. This runs a second, private one from the same
program: the cameras publish into it and Home Assistant's server pulls each
camera from it over RTSP, which is how it reads the add-on's server on an
install that has one. Nothing is downloaded, and an install without the
program (Home Assistant Core) keeps what it had.

It listens on this host's loopback only, on two free ports chosen at its
first start and kept for the life of the process, so a restart of the server
leaves every URL handed out valid. Only its API and RTSP parts, and the
source types a camera is defined with (an RTSP or HTTP address, and the one
the card's microphone arrives through, see talk_endpoint), are loaded where
the go2rtc release can be told which to load (1.10 and later); on an older
one the other listeners are switched off by name.

Loopback is shared with every other program on the host, and go2rtc's API
can define a stream that runs a program, rewrite the configuration file and
restart the server. So the API is locked as Home Assistant locks its own:
a user name and password made up for each run and asked of loopback callers
too, only the two paths this integration calls, and no program allowed to be
run. A go2rtc that does not enforce that is stopped again and not used. Its
files are under the configuration directory, where only Home Assistant can
write. The RTSP port asks for nothing, as Home Assistant's own does not.

With another go2rtc as the cameras' target (an add-on's, which other
machines can usually reach), this one is still started when the card's
microphone is in use, as a relay: see camera.py's _talk_relay_url.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import logging
import os
import secrets
import shutil
import signal
import socket
import time
from collections import deque
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store

from aidot_cameras.camera.go2rtc import Go2rtcClient

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

#: ``0`` never starts one; ``1`` uses it even when another go2rtc answers on
#: port 1984. Unset: only when no other go2rtc is there (see go2rtc_target).
ENV = "AIDOT_GO2RTC_MANAGED"

STORAGE_VERSION = 1
STORAGE_KEY = f"{DOMAIN}.go2rtc"

_SERVER = "go2rtc-managed-server"
_SEEN = "go2rtc-other-seen"
_SEEN_STORE = "go2rtc-other-seen-store"

#: How long a start waits for the API to answer.
_START_TIMEOUT_S = 15.0
_TERMINATE_TIMEOUT_S = 5.0
#: Pause before a start is tried again, doubling up to the ceiling.
_RETRY_S = (5.0, 300.0)
_LOG_LINES = 20

# mpeg: from 1.11.0 a pulled camera's MPEG-TS is read by a module of its own. An
# older go2rtc passes over the name.
_CONFIG = """\
# Written by the AiDot Cameras integration each time it starts this server.
# Edits are lost. go2rtc adds the cameras' streams below as they register.
app:
  modules: [api, rtsp, http, isapi, mpeg]
api:
  listen: "127.0.0.1:{api_port}"
  username: "{username}"
  password: "{password}"
  local_auth: true
  allow_paths: ["/api", "/api/streams"]
exec:
  allow_paths: []
rtsp:
  listen: "127.0.0.1:{rtsp_port}"
webrtc:
  listen: ""
srtp:
  listen: ""
rtmp:
  listen: ""
"""


def mode() -> str:
    """``off``, ``forced`` or ``auto``, from AIDOT_GO2RTC_MANAGED."""
    raw = os.environ.get(ENV, "").strip()
    if raw == "0":
        return "off"
    if raw == "1":
        return "forced"
    return "auto"


def find_binary() -> str | None:
    """The go2rtc program Home Assistant ships, or None. Blocking."""
    return shutil.which("go2rtc")


def _free_ports(count: int) -> list[int]:
    """``count`` loopback TCP ports that were free a moment ago. Blocking."""
    socks = []
    try:
        for _ in range(count):
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.bind(("127.0.0.1", 0))
            socks.append(s)
        return [s.getsockname()[1] for s in socks]
    finally:
        for s in socks:
            s.close()


def _paths(config_dir: str) -> tuple[str, str]:
    """(config file, pid file) for the Home Assistant at ``config_dir``.

    Under its configuration directory, beside the clip cache (and out of
    backups, which skip ``.cache``): only Home Assistant can write there, so
    no other user of the host can put a file where go2rtc will read its
    configuration, and two Home Assistants on one host do not stop each
    other's server.
    """
    base = os.path.join(config_dir, ".cache", "aidot")
    return os.path.join(base, "go2rtc.yaml"), os.path.join(base, "go2rtc.pid")


def _running(pid: int) -> bool:
    """Whether ``pid`` is a process that still runs.

    One that has exited and not yet been collected by its parent keeps its
    entry, and holds no port.
    """
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as fh:
            return fh.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


def _stop_stale(pid_path: str, config_path: str) -> None:
    """Stop a server an earlier Home Assistant process left running. Blocking.

    Home Assistant killed without its stop event leaves the child holding its
    ports. The pid file names it; it is stopped only if that process is still
    one started with this configuration file, so a recycled pid is left alone.
    """
    try:
        with open(pid_path, encoding="ascii") as fh:
            pid = int(fh.read().strip())
        with open(f"/proc/{pid}/cmdline", "rb") as fh:
            argv = fh.read().split(b"\0")
    except (OSError, ValueError):
        return
    if config_path.encode() not in argv:
        return
    _LOGGER.info("go2rtc: stopping the server an earlier run left (pid %d)", pid)
    with contextlib.suppress(OSError):
        os.kill(pid, signal.SIGTERM)
    deadline = time.monotonic() + _TERMINATE_TIMEOUT_S
    while time.monotonic() < deadline and _running(pid):
        time.sleep(0.1)
    if _running(pid):
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)


def _write_text(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as fh:
        fh.write(text)


class ManagedGo2rtc:
    """One go2rtc child process and the ports it was given."""

    def __init__(self, hass: HomeAssistant, binary: str) -> None:
        self._hass = hass
        self._binary = binary
        self._config_path, self._pid_path = _paths(hass.config.config_dir)
        # Made up for this process and kept in it and in the config file.
        self._username = secrets.token_hex(16)
        self._password = secrets.token_hex(16)
        #: Set once the configuration file naming them is written.
        self.api_port = 0
        self.rtsp_port = 0
        #: The go2rtc program here does not enforce the API's lock.
        self._unusable = False
        self._proc: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task[None] | None = None
        self._lines: deque[str] = deque(maxlen=_LOG_LINES)
        self._lock = asyncio.Lock()
        self._stopped = False
        #: Starts that failed since the last one that worked.
        self._failures = 0
        self._retry_at = 0.0
        #: True once a start has succeeded. Until then there is nothing to
        #: publish into and no reason to expect there will be.
        self.started_once = False
        #: The cameras publish into this server (go2rtc_target._own_target).
        #: False while it runs only as the microphone's relay beside another.
        self.is_target = False

    @property
    def api_url(self) -> str:
        return f"http://127.0.0.1:{self.api_port}"

    @property
    def query_url(self) -> str:
        """``api_url`` carrying the credentials: what a client is built with.

        Never logged here; the library's client takes the credentials off it
        and sends them as a header, so its own address is ``api_url``.
        """
        return f"http://{self._username}:{self._password}@127.0.0.1:{self.api_port}"

    def rtsp_url(self, name: str) -> str:
        return f"rtsp://127.0.0.1:{self.rtsp_port}/{name}"

    def client(self, timeout: float = 5.0) -> Go2rtcClient:
        session = async_get_clientsession(self._hass)
        return Go2rtcClient(session, self.query_url, timeout=timeout)

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    @property
    def stopped(self) -> bool:
        """Stopped for good (Home Assistant stopping, the last entry unloaded)."""
        return self._stopped

    async def async_ensure_running(self) -> bool:
        """Start the server if it is not running; whether it is now.

        A server that exited is started again here, on the ports it had, by
        the next caller that needs it - at most once per retry pause, so one
        that cannot start does not cost every view a start timeout.

        The start runs in a task of its own. A caller that is cancelled part
        way (a view that timed out) would otherwise leave a child running
        that was never found to answer, and so never used.
        """
        if self._stopped or self._unusable:
            return False
        if not self._lock.locked():
            # Nothing in flight to wait for: the answer is at hand.
            if self.running:
                return True
            if time.monotonic() < self._retry_at:
                return False
        task = self._hass.async_create_background_task(
            self._ensure_running(), "aidot go2rtc start"
        )
        return await asyncio.shield(task)

    async def _ensure_running(self) -> bool:
        async with self._lock:
            if self._stopped or self._unusable:
                return False
            if self.running:
                return True
            if time.monotonic() < self._retry_at:
                return False
            if await self._start():
                self._failures = 0
                return True
            pause = min(_RETRY_S[0] * 2**self._failures, _RETRY_S[1])
            self._retry_at = time.monotonic() + pause
            self._failures += 1
            return False

    async def _start(self) -> bool:
        if self._proc is not None:
            _LOGGER.warning(
                "go2rtc: this integration's server exited (code %s); starting"
                " it again. Its last lines: %s",
                self._proc.returncode,
                " | ".join(self._lines) or "(none)",
            )
            await self._reap()
        try:
            if not self.api_port:
                await self._hass.async_add_executor_job(
                    _stop_stale, self._pid_path, self._config_path
                )
                api_port, rtsp_port = await self._hass.async_add_executor_job(
                    _free_ports, 2
                )
                await self._write_config(api_port, rtsp_port)
                self.api_port, self.rtsp_port = api_port, rtsp_port
            elif not await self._hass.async_add_executor_job(
                os.path.exists, self._config_path
            ):
                await self._write_config(self.api_port, self.rtsp_port)
            self._lines.clear()
            self._proc = await asyncio.create_subprocess_exec(
                self._binary,
                "-c",
                self._config_path,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except OSError as exc:
            self._say_failed("could not be started: %s" % exc)
            return False
        try:
            await self._hass.async_add_executor_job(
                _write_text, self._pid_path, str(self._proc.pid)
            )
        except OSError as exc:
            # Only the next Home Assistant to start needs it, to stop a server
            # this one was killed too suddenly to stop.
            _LOGGER.debug("go2rtc: the pid file was not written: %s", exc)
        self._reader = self._hass.async_create_background_task(
            self._read_log(self._proc), "aidot go2rtc log"
        )
        client = self.client(timeout=1.0)
        deadline = time.monotonic() + _START_TIMEOUT_S
        while time.monotonic() < deadline:
            if self._proc.returncode is not None:
                break
            if await client.available():
                if not await self._locked():
                    await self._reap()
                    self._unusable = True
                    self._say_failed(
                        "does not keep its API to this integration (too old"
                        " a go2rtc?) and is not used",
                        retried=False,
                    )
                    return False
                _LOGGER.info(
                    "go2rtc: started this integration's own server (%s, API"
                    " 127.0.0.1:%d, RTSP 127.0.0.1:%d)",
                    self._binary,
                    self.api_port,
                    self.rtsp_port,
                )
                self.started_once = True
                return True
            await asyncio.sleep(0.1)
        code = self._proc.returncode
        await self._reap()
        self._say_failed(
            ("exited with code %s" % code if code is not None else "did not answer")
            + "; its last lines: "
            + (" | ".join(self._lines) or "(none)")
        )
        return False

    async def _write_config(self, api_port: int, rtsp_port: int) -> None:
        """Write the server's configuration file.

        Once, and again only when it has gone: go2rtc keeps the cameras'
        stream definitions in this file, and a restart of the server should
        find them. Never started without it: go2rtc given a file that is not
        there runs on its defaults, every listener on every address.
        """
        await self._hass.async_add_executor_job(
            _write_text,
            self._config_path,
            _CONFIG.format(
                api_port=api_port,
                rtsp_port=rtsp_port,
                username=self._username,
                password=self._password,
            ),
        )

    async def _locked(self) -> bool:
        """Whether the running server enforces the lock its config asks for.

        A go2rtc too old to know the keys ignores them without a word: it
        would answer anybody on this host, and its API can run programs.
        Asked two things: a caller without the password is refused, and a
        path that was not allowed (the one that rewrites the configuration)
        is not served to a caller with it.
        """
        session = async_get_clientsession(self._hass)
        timeout = aiohttp.ClientTimeout(total=3.0)
        token = base64.b64encode(f"{self._username}:{self._password}".encode())
        known = {"Authorization": "Basic " + token.decode()}
        try:
            async with session.get(f"{self.api_url}/api", timeout=timeout) as resp:
                if resp.status != 401:
                    return False
            async with session.get(
                f"{self.api_url}/api/config", timeout=timeout, headers=known
            ) as resp:
                return resp.status in (403, 404)
        except (aiohttp.ClientError, TimeoutError):
            return False

    def _say_failed(self, what: str, *, retried: bool = True) -> None:
        if self._failures:
            _LOGGER.debug("go2rtc: this integration's server %s", what)
            return
        _LOGGER.warning(
            "go2rtc: this integration's own server (%s) %s.%s Until it runs,"
            " SDES cameras have nothing to publish into",
            self._binary,
            what,
            " It is tried again later." if retried else "",
        )

    async def _read_log(self, proc: asyncio.subprocess.Process) -> None:
        stream = proc.stdout
        if stream is None:
            return
        while True:
            try:
                line = await stream.readline()
            except ValueError:
                # Longer than the reader holds, and dropped by it. Going on
                # keeps the pipe empty: a full one would stop the server.
                continue
            if not line:
                return
            text = line.decode("utf-8", "replace").rstrip()
            self._lines.append(text)
            _LOGGER.debug("go2rtc: %s", text)

    async def _reap(self) -> None:
        """Stop the child if it runs, and collect it and its log reader."""
        proc, self._proc = self._proc, None
        if proc is not None:
            if proc.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), _TERMINATE_TIMEOUT_S)
                except TimeoutError:
                    with contextlib.suppress(ProcessLookupError):
                        proc.kill()
                    await proc.wait()
            else:
                await proc.wait()
        reader, self._reader = self._reader, None
        if reader is not None:
            reader.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await reader

    async def async_stop(self) -> None:
        """Stop the server for good and remove its files."""
        async with self._lock:
            self._stopped = True
            was_running = self.running
            await self._reap()
            await self._hass.async_add_executor_job(self._remove_files)
            if was_running:
                _LOGGER.info("go2rtc: stopped this integration's own server")

    def _remove_files(self) -> None:
        for path in (self._pid_path, self._config_path):
            with contextlib.suppress(OSError):
                os.remove(path)


def current(hass: HomeAssistant) -> ManagedGo2rtc | None:
    """This process's server, running or not, once one has been asked for."""
    return hass.data.get(DOMAIN, {}).get(_SERVER)


def is_target(hass: HomeAssistant) -> bool:
    """Whether the cameras publish into this process's server.

    False while it runs only as the microphone's relay beside another go2rtc.
    """
    server = current(hass)
    return server is not None and server.is_target


async def async_get_or_start(hass: HomeAssistant) -> ManagedGo2rtc | None:
    """The server, started if need be; None with no go2rtc program here.

    One that was stopped for good is returned as it is, not replaced: a call
    still in flight when Home Assistant stops must not start a child that
    nothing would stop again. None too when it is switched off.
    """
    if mode() == "off":
        return None
    store = hass.data.setdefault(DOMAIN, {})
    server: ManagedGo2rtc | None = store.get(_SERVER)
    if server is None:
        binary = await hass.async_add_executor_job(find_binary)
        if binary is None:
            return None
        # Another caller may have created it while the lookup ran.
        server = store.get(_SERVER)
        if server is None:
            server = store[_SERVER] = ManagedGo2rtc(hass, binary)
    await server.async_ensure_running()
    return server


async def async_stop(hass: HomeAssistant) -> None:
    """Stop this process's server, if it started one, for good."""
    server = current(hass)
    if server is not None:
        await server.async_stop()


def forget_stopped(hass: HomeAssistant) -> None:
    """An entry is being set up: a server stopped earlier may be replaced."""
    server = current(hass)
    if server is not None and server.stopped:
        hass.data[DOMAIN].pop(_SERVER, None)


def _seen_store(hass: HomeAssistant) -> Store[dict[str, Any]]:
    store = hass.data.setdefault(DOMAIN, {})
    if _SEEN_STORE not in store:
        store[_SEEN_STORE] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
    return store[_SEEN_STORE]


async def async_other_seen(hass: HomeAssistant) -> bool | None:
    """Whether a go2rtc on port 1984 answered in this or an earlier run.

    Kept across restarts so that an install which has one is never moved off
    it merely because it was slow to come up after a restart. None when
    nothing has been recorded yet: the first run of a version that keeps it.
    """
    store = hass.data.setdefault(DOMAIN, {})
    if _SEEN not in store:
        data = await _seen_store(hass).async_load()
        seen = data.get("seen") if isinstance(data, dict) else None
        # Another caller may have answered while the file was read.
        store.setdefault(_SEEN, seen if isinstance(seen, bool) else None)
    return store[_SEEN]


async def async_note_other_seen(hass: HomeAssistant, seen: bool) -> None:
    """Record whether port 1984 has a go2rtc; written only on a change."""
    if await async_other_seen(hass) is seen:
        return
    hass.data.setdefault(DOMAIN, {})[_SEEN] = seen
    await _seen_store(hass).async_save({"seen": seen})
