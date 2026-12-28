"""The go2rtc this integration runs itself (go2rtc_server).

An install with only Home Assistant's bundled go2rtc had no live view for an
SDES camera: that server cannot take a published stream, and nothing else was
there to publish into. The integration now starts a private go2rtc from the
program Home Assistant ships. These tests drive the real process handling
against a stand-in program (fake_go2rtc.py); the generated configuration is
checked against real go2rtc releases by scripts/own_go2rtc_check.py.
"""

import asyncio
import logging
import os
import signal
import socket
import stat
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml
from aidot_cameras.camera.go2rtc import Go2rtcClient
from homeassistant.helpers import storage

from custom_components.aidot import go2rtc_server as gs
from custom_components.aidot.go2rtc_server import async_get_or_start as _real_start

_FAKE = Path(__file__).with_name("fake_go2rtc.py")
# conftest has every go2rtc unanswering; these tests ask a real process.
_REAL_AVAILABLE = Go2rtcClient.available


def _program(tmp_path: Path, mode: str) -> str:
    """An executable that runs the stand-in in ``mode``, as go2rtc is run."""
    path = tmp_path / f"go2rtc-{mode}"
    path.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{_FAKE}" {mode} "$@"\n')
    path.chmod(0o755)
    return str(path)


def _alive(pid: int) -> bool:
    return gs._running(pid)


# go2rtc_server tells whether a process still runs, and what it was started
# with, from /proc. That is Linux, as is every Home Assistant install that
# ships the go2rtc program; elsewhere it answers "not running" for every pid.
# The tests that read a process's state through it are skipped where there
# is no /proc; every other test here runs anywhere.
needs_proc = pytest.mark.skipif(
    not os.path.exists("/proc/self/stat"),
    reason="go2rtc_server reads a process's state from /proc (Linux only)",
)


def _wait_listening(port: int, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while True:
        try:
            socket.create_connection(("127.0.0.1", port), 0.5).close()
            return
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.02)


@pytest.fixture
def server_env(hass, tmp_path, monkeypatch, socket_enabled):
    """The real start, files under tmp_path, and a stop at the end."""
    monkeypatch.setattr(gs, "async_get_or_start", _real_start)
    monkeypatch.setattr(Go2rtcClient, "available", _REAL_AVAILABLE)
    monkeypatch.setattr(hass.config, "config_dir", str(tmp_path))
    yield tmp_path
    # Synchronous teardown runs in the loop's thread but outside it.
    server = gs.current(hass)
    if server is not None:
        hass.loop.run_until_complete(gs.async_stop(hass))


def _use(monkeypatch, program: str | None) -> None:
    monkeypatch.setattr(gs, "find_binary", lambda: program)


# --------------------------------------------------------------------------- #
# what is written and where                                                    #
# --------------------------------------------------------------------------- #


def _config(**values) -> str:
    made = {"api_port": 41001, "rtsp_port": 41002, "username": "u", "password": "p"}
    return gs._CONFIG.format(**{**made, **values})


def test_the_config_listens_on_loopback_only_and_loads_only_what_is_used():
    cfg = yaml.safe_load(_config())
    assert cfg["api"]["listen"] == "127.0.0.1:41001"
    assert cfg["rtsp"] == {"listen": "127.0.0.1:41002"}
    # go2rtc 1.10 loads only the named parts; an older release ignores the
    # list, so every other listener it would open is switched off by name.
    # http is the source type a pulled camera is defined with and isapi the
    # one the card's microphone arrives through (talk_endpoint); neither
    # opens a listener.
    assert cfg["app"] == {"modules": ["api", "rtsp", "http", "isapi", "mpeg"]}
    for part in ("webrtc", "srtp", "rtmp"):
        assert cfg[part] == {"listen": ""}
    assert "streams" not in cfg


def test_the_config_keeps_the_api_to_this_integration():
    """Loopback is every program on the host, and the API can run programs."""
    cfg = yaml.safe_load(_config(username="someone", password="s3cret"))
    api = cfg["api"]
    assert (api["username"], api["password"]) == ("someone", "s3cret")
    # go2rtc lets loopback callers in without the password unless told not to.
    assert api["local_auth"] is True
    # Only what this integration and the library call: not the paths that
    # rewrite the configuration, restart the server or serve a stream.
    assert api["allow_paths"] == ["/api", "/api/streams"]
    # And no program may be named as a stream's source.
    assert cfg["exec"] == {"allow_paths": []}


async def test_every_server_makes_up_its_own_password(hass):
    one, other = gs.ManagedGo2rtc(hass, "x"), gs.ManagedGo2rtc(hass, "x")
    assert one._password != other._password and one._username != other._username
    assert len(one._password) >= 32
    one.api_port = 41001
    assert one.query_url == (f"http://{one._username}:{one._password}@127.0.0.1:41001")
    # The address handed to anything that logs carries neither.
    assert one.api_url == "http://127.0.0.1:41001"
    assert one.rtsp_url("cam") == f"rtsp://127.0.0.1:{one.rtsp_port}/cam"


def test_two_free_ports_are_two_different_ports(socket_enabled):
    a, b = gs._free_ports(2)
    assert a != b and a > 0 and b > 0


def test_its_files_are_under_the_configuration_directory(tmp_path):
    """Not in the shared temporary directory, where any user could put them."""
    one = gs._paths(str(tmp_path))
    assert one == gs._paths(str(tmp_path))
    assert set(one).isdisjoint(gs._paths("/other/config"))
    base = os.path.join(str(tmp_path), ".cache", "aidot")
    assert one == (
        os.path.join(base, "go2rtc.yaml"),
        os.path.join(base, "go2rtc.pid"),
    )
    gs._write_text(one[0], "x")
    # The directory is made for this user only, and so is the file.
    assert stat.S_IMODE(os.stat(base).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(one[0]).st_mode) == 0o600


@pytest.mark.parametrize(
    ("value", "mode"),
    [(None, "auto"), ("", "auto"), ("0", "off"), ("1", "forced"), ("yes", "auto")],
)
def test_the_switch_has_three_positions(monkeypatch, value, mode):
    if value is None:
        monkeypatch.delenv(gs.ENV, raising=False)
    else:
        monkeypatch.setenv(gs.ENV, value)
    assert gs.mode() == mode


# --------------------------------------------------------------------------- #
# starting and stopping                                                        #
# --------------------------------------------------------------------------- #


@needs_proc
async def test_it_starts_answers_and_stops_leaving_nothing(
    hass, server_env, monkeypatch, caplog
):
    caplog.set_level(logging.INFO)
    _use(monkeypatch, _program(server_env, "serve"))

    server = await gs.async_get_or_start(hass)

    assert server is not None and server.running and server.started_once
    assert server.api_url == f"http://127.0.0.1:{server.api_port}"
    assert server.api_port != server.rtsp_port
    config, pid_file = gs._paths(hass.config.config_dir)
    # Readable by this user only: it names the cameras' streams.
    assert stat.S_IMODE(os.stat(config).st_mode) == 0o600
    pid = int(Path(pid_file).read_text())
    assert _alive(pid)
    assert "started this integration's own server" in caplog.text
    assert gs.current(hass) is server

    await gs.async_stop(hass)

    assert not _alive(pid)
    assert not os.path.exists(config) and not os.path.exists(pid_file)
    assert not server.running and server.stopped
    # Stopped for good: a late caller does not bring it back, and is not
    # given a new one either, which nothing would stop again.
    assert await server.async_ensure_running() is False
    with patch.object(
        gs.asyncio, "create_subprocess_exec", wraps=asyncio.create_subprocess_exec
    ) as spawn:
        assert await gs.async_get_or_start(hass) is server
    assert spawn.call_count == 0 and not server.running
    assert gs.current(hass) is server

    # An entry being set up again is what lets a new one be started.
    server.is_target = True
    gs.forget_stopped(hass)
    assert gs.current(hass) is None and not gs.is_target(hass)
    again = await gs.async_get_or_start(hass)
    assert again is not server and again.running
    # One that runs is not forgotten.
    gs.forget_stopped(hass)
    assert gs.current(hass) is again


async def test_a_second_caller_gets_the_same_server_and_no_second_process(
    hass, server_env, monkeypatch
):
    _use(monkeypatch, _program(server_env, "serve"))
    with patch.object(
        gs.asyncio, "create_subprocess_exec", wraps=asyncio.create_subprocess_exec
    ) as spawn:
        first, second = await asyncio.gather(
            gs.async_get_or_start(hass), gs.async_get_or_start(hass)
        )
        third = await gs.async_get_or_start(hass)
    assert first is second is third
    assert spawn.call_count == 1


async def test_no_program_means_no_server(hass, server_env, monkeypatch):
    _use(monkeypatch, None)
    assert await gs.async_get_or_start(hass) is None
    assert gs.current(hass) is None
    assert os.listdir(server_env) == []


async def test_switched_off_nothing_is_started_whoever_asks(
    hass, server_env, monkeypatch
):
    """The cameras' target and the microphone's relay both ask here."""
    monkeypatch.setenv(gs.ENV, "0")
    found = []
    monkeypatch.setattr(gs, "find_binary", lambda: found.append(1))
    assert await gs.async_get_or_start(hass) is None
    assert gs.current(hass) is None and not found


async def test_a_program_that_exits_is_reported_once_and_not_retried_at_once(
    hass, server_env, monkeypatch, caplog
):
    caplog.set_level(logging.DEBUG, logger=gs.__name__)
    _use(monkeypatch, _program(server_env, "exit"))
    with patch.object(
        gs.asyncio, "create_subprocess_exec", wraps=asyncio.create_subprocess_exec
    ) as spawn:
        server = await gs.async_get_or_start(hass)
        assert server is not None
        assert not server.running and not server.started_once
        # Within the retry pause nothing is started again.
        assert await server.async_ensure_running() is False
        assert spawn.call_count == 1
        # After it, one more try, said at DEBUG this time.
        server._retry_at = 0.0
        assert await server.async_ensure_running() is False
        assert spawn.call_count == 2
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    text = warnings[0].getMessage()
    assert "exited with code 3" in text
    assert "fake go2rtc: told to exit" in text  # its own last words
    # The pause doubles, so a program that never starts costs little.
    pause = server._retry_at - time.monotonic()
    assert gs._RETRY_S[0] * 2 - 1 < pause <= gs._RETRY_S[0] * 2


async def test_a_program_that_cannot_be_run_is_reported_not_raised(
    hass, server_env, monkeypatch, caplog
):
    _use(monkeypatch, str(server_env / "no-such-program"))
    server = await gs.async_get_or_start(hass)
    assert server is not None and not server.running
    assert "could not be started" in caplog.text


async def test_a_program_that_never_answers_is_stopped(
    hass, server_env, monkeypatch, caplog
):
    monkeypatch.setattr(gs, "_START_TIMEOUT_S", 0.6)
    _use(monkeypatch, _program(server_env, "silent"))
    server = await gs.async_get_or_start(hass)
    assert server is not None and not server.running
    assert "did not answer" in caplog.text
    pid_file = gs._paths(hass.config.config_dir)[1]
    assert not _alive(int(Path(pid_file).read_text()))


async def test_one_that_dies_is_started_again_on_the_ports_it_had(
    hass, server_env, monkeypatch, caplog
):
    caplog.set_level(logging.INFO)
    _use(monkeypatch, _program(server_env, "serve"))
    server = await gs.async_get_or_start(hass)
    ports = (server.api_port, server.rtsp_port)
    config, pid_file = gs._paths(hass.config.config_dir)
    # go2rtc keeps the cameras' stream definitions in its configuration file.
    with open(config, "a", encoding="ascii") as fh:
        fh.write("streams:\n  aidot_x:\n    - rtsp://127.0.0.1:1/aidot-placeholder\n")
    first_pid = int(Path(pid_file).read_text())

    os.kill(first_pid, signal.SIGKILL)
    for _ in range(100):
        if not server.running:
            break
        await asyncio.sleep(0.05)
    assert not server.running

    assert await gs.async_get_or_start(hass) is server
    assert server.running
    assert (server.api_port, server.rtsp_port) == ports
    assert int(Path(pid_file).read_text()) != first_pid
    assert "aidot_x" in Path(config).read_text()  # not written over
    assert "exited (code -9); starting it again" in caplog.text


async def test_one_that_ignores_the_stop_request_is_killed(
    hass, server_env, monkeypatch
):
    monkeypatch.setattr(gs, "_TERMINATE_TIMEOUT_S", 0.5)
    _use(monkeypatch, _program(server_env, "stubborn"))
    await gs.async_get_or_start(hass)
    pid = int(Path(gs._paths(hass.config.config_dir)[1]).read_text())
    await gs.async_stop(hass)
    assert not _alive(pid)


# --------------------------------------------------------------------------- #
# the API is this integration's alone                                          #
# --------------------------------------------------------------------------- #


async def test_the_running_server_refuses_a_caller_without_the_password(
    hass, server_env, monkeypatch
):
    _use(monkeypatch, _program(server_env, "serve"))
    server = await gs.async_get_or_start(hass)
    plain = gs.async_get_clientsession(hass)
    async with plain.get(f"{server.api_url}/api") as resp:
        assert resp.status == 401
    # The library's client, built with the address that has it, is let in;
    # one built with the bare address is not.
    assert await server.client().available()
    assert not await gs.Go2rtcClient(plain, server.api_url).available()


@pytest.mark.parametrize("kind", ["open", "unrestricted"])
async def test_a_go2rtc_that_does_not_enforce_the_lock_is_stopped_and_not_used(
    hass, server_env, monkeypatch, caplog, kind
):
    """An old go2rtc ignores the keys without a word and answers anybody."""
    _use(monkeypatch, _program(server_env, kind))
    with patch.object(
        gs.asyncio, "create_subprocess_exec", wraps=asyncio.create_subprocess_exec
    ) as spawn:
        server = await gs.async_get_or_start(hass)
        assert server is not None
        assert not server.running and not server.started_once
        pid = int(Path(gs._paths(hass.config.config_dir)[1]).read_text())
        assert not _alive(pid)
        # Not a fault that passes: it is not tried again.
        server._retry_at = 0.0
        assert await server.async_ensure_running() is False
        assert spawn.call_count == 1
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    text = warnings[0].getMessage()
    assert "does not keep its API to this integration" in text
    assert "tried again" not in text
    assert server._password not in caplog.text


async def test_the_address_a_client_is_built_with_is_not_the_one_it_shows(
    hass, server_env, monkeypatch, caplog
):
    """The credentials ride on the address the library's client is given; the
    client takes them off, so neither its own address nor a log line it
    writes at DEBUG has them."""
    caplog.set_level(logging.DEBUG)
    _use(monkeypatch, _program(server_env, "serve"))
    server = await gs.async_get_or_start(hass)
    client = server.client()
    assert client.base_url == server.api_url
    assert await client.available()
    # The stand-in takes no write; the library says so in the log.
    assert not await client.ensure_stream("aidot_x", "rtsp://127.0.0.1:1/x")
    assert "aidot_x" in caplog.text
    assert server._password not in caplog.text
    assert server._username not in caplog.text


# --------------------------------------------------------------------------- #
# a start that is interrupted or fails part way                                #
# --------------------------------------------------------------------------- #


async def test_a_caller_cancelled_during_the_start_does_not_orphan_the_server(
    hass, server_env, monkeypatch
):
    """A view that timed out used to leave a child that was never used."""
    _use(monkeypatch, _program(server_env, "serve"))
    spawned = asyncio.Event()
    real = asyncio.create_subprocess_exec

    async def _spawn(*args, **kwargs):
        proc = await real(*args, **kwargs)
        spawned.set()
        return proc

    with patch.object(gs.asyncio, "create_subprocess_exec", _spawn):
        caller = hass.async_create_task(gs.async_get_or_start(hass))
        await spawned.wait()
        caller.cancel()
        with pytest.raises(asyncio.CancelledError):
            await caller
        server = gs.current(hass)
        assert server is not None
        # The start went on without its caller, and the next one finds it.
        assert await server.async_ensure_running() is True
    assert server.running and server.started_once


async def test_a_start_that_failed_before_the_config_was_written_writes_it_next_time(
    hass, server_env, monkeypatch
):
    """go2rtc given a file that is not there runs on its defaults."""
    _use(monkeypatch, _program(server_env, "serve"))
    config = gs._paths(hass.config.config_dir)[0]
    real_write = gs._write_text
    failed = []

    def _write(path, text):
        if path == config and not failed:
            failed.append(path)
            raise OSError("disk full")
        real_write(path, text)

    monkeypatch.setattr(gs, "_write_text", _write)
    with patch.object(
        gs.asyncio, "create_subprocess_exec", wraps=asyncio.create_subprocess_exec
    ) as spawn:
        server = await gs.async_get_or_start(hass)
        assert server is not None and not server.running
        # Nothing was started without its configuration file.
        assert spawn.call_count == 0 and not os.path.exists(config)
        server._retry_at = 0.0
        assert await server.async_ensure_running() is True
        assert spawn.call_count == 1
    cfg = yaml.safe_load(Path(config).read_text())
    assert cfg["api"]["listen"] == f"127.0.0.1:{server.api_port}"
    assert cfg["api"]["password"] == server._password


async def test_a_configuration_file_that_has_gone_is_written_again(
    hass, server_env, monkeypatch
):
    """A user may clear ``.cache`` while the server runs; if it then exits,
    it is not started again on go2rtc's defaults."""
    _use(monkeypatch, _program(server_env, "serve"))
    server = await gs.async_get_or_start(hass)
    ports = (server.api_port, server.rtsp_port)
    config, pid_file = gs._paths(hass.config.config_dir)
    os.unlink(config)
    os.kill(int(Path(pid_file).read_text()), signal.SIGKILL)
    for _ in range(100):
        if not server.running:
            break
        await asyncio.sleep(0.05)
    assert not server.running

    assert await server.async_ensure_running() is True
    assert (server.api_port, server.rtsp_port) == ports
    cfg = yaml.safe_load(Path(config).read_text())
    assert cfg["api"]["listen"] == f"127.0.0.1:{ports[0]}"
    assert cfg["api"]["password"] == server._password


@pytest.mark.parametrize(("mode", "used"), [("serve", True), ("open", False)])
async def test_a_pid_file_that_cannot_be_written_skips_no_check(
    hass, server_env, monkeypatch, mode, used
):
    """The lock is still looked at, and a server without one is not used."""
    _use(monkeypatch, _program(server_env, mode))
    pid_file = gs._paths(hass.config.config_dir)[1]
    real_write = gs._write_text

    def _write(path, text):
        if path == pid_file:
            raise OSError("disk full")
        real_write(path, text)

    monkeypatch.setattr(gs, "_write_text", _write)
    server = await gs.async_get_or_start(hass)
    assert server is not None
    assert server.running is used and server.started_once is used
    assert await server.async_ensure_running() is used


# --------------------------------------------------------------------------- #
# a server left by a Home Assistant that was killed                            #
# --------------------------------------------------------------------------- #


@needs_proc
async def test_a_server_left_by_an_earlier_run_is_stopped_first(
    hass, server_env, monkeypatch, caplog
):
    caplog.set_level(logging.INFO)
    program = _program(server_env, "serve")
    config, pid_file = gs._paths(hass.config.config_dir)
    left_api, left_rtsp = gs._free_ports(2)
    gs._write_text(config, _config(api_port=left_api, rtsp_port=left_rtsp))
    left = subprocess.Popen(  # noqa: S603 - the stand-in, with a fixed argv
        [program, "-c", config], stdout=subprocess.DEVNULL
    )
    try:
        gs._write_text(pid_file, str(left.pid))
        # What an earlier run leaves has long been up and holds its ports. One
        # still starting is not that: it would read the file written next.
        await hass.async_add_executor_job(_wait_listening, left_api)
        _use(monkeypatch, program)
        started = time.monotonic()
        server = await gs.async_get_or_start(hass)
        assert server.running
        assert server.api_port != left_api
        assert await hass.async_add_executor_job(left.wait, 5) == -signal.SIGTERM
        assert "stopping the server an earlier run left" in caplog.text
        assert int(Path(pid_file).read_text()) != left.pid
        # It was stopped, not waited out: its parent (this test) had not
        # collected it yet, and it held nothing by then.
        assert time.monotonic() - started < gs._TERMINATE_TIMEOUT_S
    finally:
        if left.poll() is None:
            left.kill()
            left.wait()


def test_a_recycled_pid_is_left_alone(tmp_path):
    """The pid file may name a process that is no longer ours."""
    other = subprocess.Popen(["sleep", "30"])  # noqa: S603, S607
    try:
        pid_file = tmp_path / "x.pid"
        pid_file.write_text(str(other.pid))
        gs._stop_stale(str(pid_file), str(tmp_path / "x.yaml"))
        assert other.poll() is None
    finally:
        other.kill()
        other.wait()


@needs_proc
def test_a_process_that_exited_and_was_not_collected_is_not_running():
    done = subprocess.Popen(["true"])  # noqa: S603, S607
    try:
        deadline = time.monotonic() + 5
        while gs._running(done.pid) and time.monotonic() < deadline:
            time.sleep(0.01)
        assert os.path.exists(f"/proc/{done.pid}")  # still listed
        assert not gs._running(done.pid)
    finally:
        done.wait()
    assert not gs._running(done.pid)
    assert gs._running(os.getpid())


@pytest.mark.parametrize("content", [None, "", "not-a-pid", "999999999"])
def test_a_missing_or_bad_pid_file_is_nothing_to_stop(tmp_path, content):
    pid_file = tmp_path / "x.pid"
    if content is not None:
        pid_file.write_text(content)
    gs._stop_stale(str(pid_file), str(tmp_path / "x.yaml"))


# --------------------------------------------------------------------------- #
# the "a go2rtc on 1984 has been seen" flag                                    #
# --------------------------------------------------------------------------- #


async def test_the_seen_flag_survives_a_restart_and_is_written_only_on_change(
    hass, hass_storage, monkeypatch
):
    monkeypatch.setattr(gs, "Store", storage.Store)
    # Nothing recorded yet is neither answer: the first run of a version
    # that keeps the flag cannot tell which kind of install it is on.
    assert await gs.async_other_seen(hass) is None
    await gs.async_note_other_seen(hass, False)
    assert hass_storage[gs.STORAGE_KEY]["data"] == {"seen": False}
    hass_storage.pop(gs.STORAGE_KEY)
    await gs.async_note_other_seen(hass, False)
    assert gs.STORAGE_KEY not in hass_storage  # no change, no file

    await gs.async_note_other_seen(hass, True)
    assert hass_storage[gs.STORAGE_KEY]["data"] == {"seen": True}
    assert await gs.async_other_seen(hass) is True

    # A restart: what this process remembered is gone, the file is not.
    hass.data[gs.DOMAIN].pop(gs._SEEN)
    hass.data[gs.DOMAIN].pop(gs._SEEN_STORE)
    assert await gs.async_other_seen(hass) is True

    await gs.async_note_other_seen(hass, False)
    assert hass_storage[gs.STORAGE_KEY]["data"] == {"seen": False}


async def test_an_unreadable_flag_file_reads_as_nothing_recorded(
    hass, hass_storage, monkeypatch
):
    monkeypatch.setattr(gs, "Store", storage.Store)
    hass_storage[gs.STORAGE_KEY] = {
        "version": gs.STORAGE_VERSION,
        "key": gs.STORAGE_KEY,
        "data": ["not", "a", "dict"],
    }
    assert await gs.async_other_seen(hass) is None
