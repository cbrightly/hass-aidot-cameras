"""The upstream-noise filter must lose chatter and nothing else.

Every sample below is a REAL message from python-aidot 0.3.56's own call sites
(``aidot/device_client.py``, ``aidot/discover.py``), not an invented string - a
filter tested against paraphrases proves nothing about the log it will actually
see.
"""

import errno
import logging
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from custom_components.aidot.upstream_log import UpstreamNoiseFilter, install

LOGGER_NAME = "aidot.device_client"

# --- upstream's routine chatter (device_client.py lines 161-371) ------------ #
NOISE = [
    "3d6037bce874 send_ping {'service': 'test', 'method': 'pingreq', 'seq': '123456'}",
    "a1b2c3d4e5f6:reveive_data : {'service': 'test', 'method': 'pingresp'}",
    "a1b2c3d4e5f6:connect device: 192.0.2.10",
    "a1b2c3d4e5f6:connect success: 192.0.2.10",
    "a1b2c3d4e5f6:login result: {'ack': {'code': 200}}",
    "a1b2c3d4e5f6 send_action ['OnOff', 'Dimming']",
]

# --- the one WARNING that matters (device_client.py line 176) --------------- #
KEEP_WARNINGS = [
    "a1b2c3d4e5f6:connect device error: [Errno 111] Connection refused",
    "a1b2c3d4e5f6:connect device error: timed out",
]

# --- upstream ERRORs; all must survive unconditionally ---------------------- #
KEEP_ERRORS = [
    "a1b2c3d4e5f6:login error, code: 4354",
    "a1b2c3d4e5f6 login read status error [Errno 104] Connection reset by peer",
    "a1b2c3d4e5f6:read status error incomplete read",
    "a1b2c3d4e5f6:recv error: boom",
    "a1b2c3d4e5f6:send action error boom",
    "a1b2c3d4e5f6 ping error boom",
]


def _record(msg: str, level: int = logging.WARNING) -> logging.LogRecord:
    return logging.LogRecord(LOGGER_NAME, level, __file__, 1, msg, None, None)


ALL_LOGGERS = ("aidot.device_client", "aidot.discover", "aidot.client")


def _strip_filters() -> None:
    for name in ALL_LOGGERS:
        logger = logging.getLogger(name)
        for f in [f for f in logger.filters if isinstance(f, UpstreamNoiseFilter)]:
            logger.removeFilter(f)


@pytest.fixture(autouse=True)
def clean_logging_state():
    """Leave no filter or level behind, and inherit none.

    install() is idempotent by design, so a filter left over from another test
    would make an install-count assertion silently vacuous. The suite runs in
    random order, so this cannot be handled by writing the tests in sequence.
    """
    _strip_filters()
    levels = {n: logging.getLogger(n).level for n in ALL_LOGGERS}
    yield
    _strip_filters()
    for name, level in levels.items():
        logging.getLogger(name).setLevel(level)


@pytest.fixture
def filt():
    """A filter with the logger at its normal (non-debug) level."""
    logging.getLogger(LOGGER_NAME).setLevel(logging.WARNING)
    return UpstreamNoiseFilter()


@pytest.mark.parametrize("msg", NOISE)
def test_routine_chatter_is_dropped(filt, msg):
    assert filt.filter(_record(msg)) is False


@pytest.mark.parametrize("msg", KEEP_WARNINGS)
def test_the_only_useful_warning_survives(filt, msg):
    """'connect device error' is the sole signal that a light failed to connect.

    This is the whole reason the filter exists rather than
    `aidot.device_client: error`, which would silence exactly this.
    """
    assert filt.filter(_record(msg)) is True


@pytest.mark.parametrize("msg", KEEP_ERRORS)
def test_errors_always_survive(filt, msg):
    assert filt.filter(_record(msg, logging.ERROR)) is True


def test_credentials_never_reach_the_log(filt):
    """Upstream dumps the raw device record - password and aesKey included."""
    raw = (
        "a1b2c3d4e5f6:{'id': 'abc', 'mac': '00:00:5e:00:53:01', "
        "'password': '61tCqYWCTLw3', 'aesKey': ['yMrke5j61XgCEtcP'], "
        "'modelId': 'LK.IPC.A001064'}"
    )
    assert filt.filter(_record(raw)) is False

    # Dropped even at ERROR, and even with debug deliberately enabled: there is
    # no level at which writing a device password to disk is the right call.
    assert filt.filter(_record(raw, logging.ERROR)) is False
    logging.getLogger(LOGGER_NAME).setLevel(logging.DEBUG)
    assert filt.filter(_record(raw)) is False


def test_debug_brings_the_chatter_back(filt):
    """The escape hatch: `aidot.device_client: debug` restores the protocol log."""
    logging.getLogger(LOGGER_NAME).setLevel(logging.DEBUG)
    for msg in NOISE:
        assert filt.filter(_record(msg)) is True


def test_unknown_messages_fail_open(filt):
    """A message we do not recognise must be emitted, never swallowed.

    This is the safety property: if upstream rewords a line or adds a new
    failure mode, the worst case is noise returning - not a silent failure.
    """
    for msg in (
        "a1b2c3d4e5f6: some entirely new upstream message",
        "device unreachable after 3 retries",
        "",
    ):
        assert filt.filter(_record(msg)) is True


def test_a_record_that_cannot_be_formatted_is_emitted(filt):
    """A broken record must not take the logging subsystem down with it."""
    bad = logging.LogRecord(
        LOGGER_NAME, logging.WARNING, __file__, 1, "%s %s", ("only-one-arg",), None
    )
    assert filt.filter(bad) is True


def test_install_is_idempotent():
    """Setup runs per config entry and on reload; filters must not accumulate."""
    logger = logging.getLogger(LOGGER_NAME)
    before = len(logger.filters)  # clean_logging_state guarantees ours is absent
    install()
    install()
    install()
    added = [f for f in logger.filters if isinstance(f, UpstreamNoiseFilter)]
    assert len(added) == 1, "install() must not stack filters on repeat calls"
    assert len(logger.filters) == before + 1, "no unrelated filter was disturbed"


def test_install_covers_every_chatty_upstream_logger():
    install()
    for name in ALL_LOGGERS:
        logger = logging.getLogger(name)
        assert any(isinstance(f, UpstreamNoiseFilter) for f in logger.filters), name


def test_discover_chatter_is_dropped(filt):
    """aidot.discover logs every broadcast and every datagram at WARNING too."""
    for msg in (
        "send_broadcast {'service': 'discover', 'payload': {'userId': 'u1'}}",
        "datagram_received {'payload': {'devId': 'abc'}}",
        "setup_discover",
    ):
        rec = logging.LogRecord(
            "aidot.discover", logging.WARNING, __file__, 1, msg, None, None
        )
        logging.getLogger("aidot.discover").setLevel(logging.WARNING)
        assert filt.filter(rec) is False


# --- routine ERRORs demoted to WARNING -------------------------------------- #
# discover.py's error_received() formats the OSError itself, so build the real
# exception rather than typing its text: the strerror wording differs by libc.
def _discover_error(code: int, text: str) -> str:
    return f"user-1:Error occurred: {OSError(code, text)}"


DEMOTED_DISCOVER = [
    _discover_error(errno.ENETUNREACH, "Network unreachable"),
    _discover_error(errno.ENETUNREACH, "Network is unreachable"),
    _discover_error(errno.EHOSTUNREACH, "Host is unreachable"),
    _discover_error(errno.ENETDOWN, "Network is down"),
    _discover_error(errno.EHOSTDOWN, "Host is down"),
]

# client.py logs ("async_get ClientError: %s %s", err, response_data).
_EXPIRED_BODY = {"code": 21026, "desc": "Please login again.", "data": None}
_EXPIRED_ERR = "401, message='', url='https://api.example.invalid/v21/houses'"

KEPT_DISCOVER_ERRORS = [
    _discover_error(errno.EACCES, "Permission denied"),
    _discover_error(errno.ECONNREFUSED, "Connection refused"),
    f"user-1:Connection lost due to error: {OSError(errno.ENETUNREACH, 'x')}",
    "Broadcast failed: boom",
    "user-1:Connection is closed",
]

KEPT_CLIENT_ERRORS = [
    ("async_get ClientError: %s %s", (_EXPIRED_ERR.replace("401", "500"), {})),
    ("async_get ClientError: %s %s", (_EXPIRED_ERR, {"code": 21025, "desc": "x"})),
    ("async_post ClientError: %s %s", (_EXPIRED_ERR, _EXPIRED_BODY)),
    ("async_refresh_token ClientError: %s %s", (_EXPIRED_ERR, _EXPIRED_BODY)),
    ("async_post_login ClientError: %s", ("401, message=''",)),
]


def _named(name: str, msg: str, args=None, level: int = logging.ERROR):
    return logging.LogRecord(name, level, __file__, 1, msg, args, None)


@pytest.fixture
def at_warning():
    for name in ALL_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    return UpstreamNoiseFilter()


@pytest.mark.parametrize("msg", DEMOTED_DISCOVER)
def test_transient_network_error_is_demoted_to_warning(at_warning, msg):
    rec = _named("aidot.discover", msg)
    assert at_warning.filter(rec) is True
    assert rec.levelno == logging.WARNING
    assert rec.levelname == "WARNING"


def test_login_again_401_on_a_get_is_demoted_to_warning(at_warning):
    rec = _named(
        "aidot.client", "async_get ClientError: %s %s", (_EXPIRED_ERR, _EXPIRED_BODY)
    )
    assert at_warning.filter(rec) is True
    assert rec.levelno == logging.WARNING
    assert rec.levelname == "WARNING"


@pytest.mark.parametrize("msg", KEPT_DISCOVER_ERRORS)
def test_other_discover_errors_stay_errors(at_warning, msg):
    rec = _named("aidot.discover", msg)
    assert at_warning.filter(rec) is True
    assert rec.levelno == logging.ERROR


@pytest.mark.parametrize(("msg", "args"), KEPT_CLIENT_ERRORS)
def test_other_client_errors_stay_errors(at_warning, msg, args):
    rec = _named("aidot.client", msg, args)
    assert at_warning.filter(rec) is True
    assert rec.levelno == logging.ERROR


def test_demotion_is_per_logger(at_warning):
    """The discover pattern on another logger is not demoted, and vice versa."""
    rec = _named("aidot.device_client", DEMOTED_DISCOVER[0])
    assert at_warning.filter(rec) is True
    assert rec.levelno == logging.ERROR
    rec = _named(
        "aidot.discover", "async_get ClientError: %s %s", (_EXPIRED_ERR, _EXPIRED_BODY)
    )
    assert at_warning.filter(rec) is True
    assert rec.levelno == logging.ERROR


def test_a_demoted_record_honours_an_error_only_logger(at_warning):
    """`aidot.discover: error` hides it, as it would any other WARNING."""
    logging.getLogger("aidot.discover").setLevel(logging.ERROR)
    assert at_warning.filter(_named("aidot.discover", DEMOTED_DISCOVER[0])) is False


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.fixture
def captured():
    handlers = {}
    for name in ALL_LOGGERS:
        logger = logging.getLogger(name)
        logger.setLevel(logging.WARNING)
        handlers[name] = _Capture()
        logger.addHandler(handlers[name])
    yield handlers
    for name, handler in handlers.items():
        logging.getLogger(name).removeHandler(handler)


def test_installed_filter_demotes_once_across_reloads(captured):
    """Repeated setup (reloads) leaves one filter, so one WARNING per message."""
    for _ in range(3):
        install()
    for name in ALL_LOGGERS:
        logger = logging.getLogger(name)
        assert sum(isinstance(f, UpstreamNoiseFilter) for f in logger.filters) == 1

    logging.getLogger("aidot.discover").error(DEMOTED_DISCOVER[0])
    logging.getLogger("aidot.discover").error(KEPT_DISCOVER_ERRORS[0])
    logging.getLogger("aidot.client").error(
        "async_get ClientError: %s %s", _EXPIRED_ERR, _EXPIRED_BODY
    )

    assert [r.levelname for r in captured["aidot.discover"].records] == [
        "WARNING",
        "ERROR",
    ]
    assert [r.levelname for r in captured["aidot.client"].records] == ["WARNING"]


# --- a cloud GET that could not connect ------------------------------------- #
# Built from aiohttp's own exceptions, so the text is what client.py formats
# into "async_get ClientError: %s %s" (the reply is still {} - none came).
def _connect_error(cls, reason: BaseException) -> str:
    import aiohttp

    key = SimpleNamespace(host="api.example.invalid", port=443, ssl=True, is_ssl=True)
    return str(getattr(aiohttp, cls)(key, reason))


def _connect_failures():
    import socket

    return [
        _connect_error(
            "ClientConnectorDNSError",
            socket.gaierror(-3, "Temporary failure in name resolution"),
        ),
        _connect_error(
            "ClientConnectorError", OSError(errno.ENETUNREACH, "Network unreachable")
        ),
        _connect_error(
            "ClientConnectorError",
            ConnectionRefusedError(
                errno.ECONNREFUSED, "Connect call failed ('192.0.2.1', 443)"
            ),
        ),
    ]


def _tls_failures():
    import ssl

    return [
        _connect_error(
            "ClientConnectorCertificateError",
            ssl.SSLCertVerificationError(
                1, "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed"
            ),
        ),
        _connect_error(
            "ClientConnectorSSLError",
            ssl.SSLError(1, "[SSL: WRONG_VERSION_NUMBER] wrong version number"),
        ),
    ]


@pytest.mark.parametrize("err", _connect_failures())
def test_a_get_that_could_not_connect_is_demoted_to_warning(at_warning, err):
    rec = _named("aidot.client", "async_get ClientError: %s %s", (err, {}))
    assert at_warning.filter(rec) is True
    assert rec.levelno == logging.WARNING
    assert rec.levelname == "WARNING"


@pytest.mark.parametrize("err", _tls_failures())
def test_a_tls_or_certificate_failure_stays_an_error(at_warning, err):
    rec = _named("aidot.client", "async_get ClientError: %s %s", (err, {}))
    assert at_warning.filter(rec) is True
    assert rec.levelno == logging.ERROR


@pytest.mark.parametrize(
    ("logger", "msg"),
    [
        # Only the GET: a failed login or token refresh is not retried by a poll.
        ("aidot.client", "async_post_login ClientError: %s"),
        ("aidot.client", "async_refresh_token ClientError: %s"),
        ("aidot.device_client", "async_get ClientError: %s"),
    ],
)
def test_a_connect_failure_elsewhere_stays_an_error(at_warning, logger, msg):
    rec = _named(logger, msg, (_connect_failures()[0],))
    assert at_warning.filter(rec) is True
    assert rec.levelno == logging.ERROR
