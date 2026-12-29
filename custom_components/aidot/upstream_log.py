"""Quiet upstream ``python-aidot``'s routine chatter without losing real failures.

Upstream 0.3.56 logs at WARNING what 0.3.55 logged at INFO: every ping, every
received frame, every command, every connect, the full login response, and - on
each ``DeviceClient`` construction - the entire raw device record, which
contains the device's ``password`` and ``aesKey``. On a normal fleet that is a
few lines every 30 seconds per device, which buries everything else in the log
and writes device credentials to disk in plaintext.

Home Assistant's ``logger:`` configuration can only set a *level* per logger, and
a level is the wrong instrument here. Of upstream's nine WARNING call sites in
``device_client``, exactly one is worth keeping:

    connect device error: <exc>     <- the ONLY signal that a connect/login failed

Everything else is routine. So ``aidot.device_client: error`` - the obvious
workaround - silences the flood by trading away the single message that tells
you a light cannot connect, leaving that failure completely silent. This module
filters by message instead, so the flood goes and that warning stays.

Design notes:

* **Fails open.** A message that matches no known-noise pattern is always
  emitted. If upstream rewords or adds a log line, the worst case is that some
  noise comes back - never that a new failure is swallowed.
* **ERROR and above always pass**; the only patterns consulted first are the
  credential dump and the three routine blips below, which pass as WARNING.
* **Debug is an escape hatch.** Set ``aidot.device_client: debug`` in HA's
  ``logger:`` config and the suppressed chatter returns, so it is available when
  actually debugging the LAN protocol. Nothing is permanently lost.
* **The credential dump is dropped at every level**, including debug. There is no
  reason for a device password or AES key to reach the log, and "you had to opt
  in" is not a good enough reason to write one to disk.
* **Three routine blips are demoted from ERROR to WARNING**, not dropped. Light
  discovery's "Error occurred: [Errno 101] Network unreachable" (and its
  host-unreachable / network-down siblings) is logged on every broadcast while
  an interface is briefly down, for example just after the host reboots; a
  cloud GET answered "Please login again." with a 401 is followed by a token
  refresh (upstream's, then the integration's stored-login retry), and a
  refresh that fails is reported on its own; and a cloud GET that could not
  connect at all (DNS, no route, refused) is logged once per device-list fetch,
  so once per camera poll while the internet is down, and the next poll
  retries it - an outage that lasts is reported by the coordinators that
  fail on it (Home Assistant's own ERROR, entities unavailable). All are
  matched exactly - the errno, or ``async_get`` with the 401 and that text or
  with aiohttp's "Cannot connect to host" wording (not its TLS and
  certificate failures, which are not transient) - so every other upstream
  ERROR stays an ERROR.
"""

from __future__ import annotations

import errno
import logging
import re

# Upstream loggers that emit routine chatter at WARNING. `aidot.discover` and
# `aidot.client` are quieter than `device_client` but log on the same pattern.
_UPSTREAM_LOGGERS = ("aidot.device_client", "aidot.discover", "aidot.client")

# Routine per-device / per-frame chatter. Matched against the formatted message.
# Both spellings of the receive line are listed because upstream's own is a typo
# (`reveive_data`) that may well be corrected without otherwise changing the line.
_NOISE = re.compile(
    r"send_ping\b"
    r"|send_action\b"
    r"|re[cv]eive_data\b"
    r"|:connect device:"
    r"|:connect success:"
    r"|:login result:"
    r"|send_broadcast\b"
    r"|datagram_received\b"
    r"|\bsetup_discover\b"
)

# The raw device record upstream dumps on construction. Keyed on the credential
# fields themselves rather than on message shape, so a reworded line still gets
# caught - this is the one pattern where a miss actually matters.
_CREDENTIALS = re.compile(r"'aesKey':|\"aesKey\":|'password':|\"password\":")

# Transient network errnos that the discovery socket reports while an interface
# is down or has no route yet. Matched by number (as this platform defines it)
# rather than by strerror text, which differs between C libraries ("Network
# unreachable" on musl, "Network is unreachable" on glibc).
_TRANSIENT_ERRNOS = tuple(
    str(code)
    for code in (
        getattr(errno, name, None)
        for name in ("ENETUNREACH", "EHOSTUNREACH", "ENETDOWN", "EHOSTDOWN")
    )
    if code is not None
)

# Demoted to WARNING, per logger. discover.py's error_received() line, for one
# of the errnos above; client.py's async_get line for a 401 whose body asks for
# a new login - a token refresh follows it, and reports its own failure - or for
# aiohttp's ClientConnectorError ("Cannot connect to host <host>:<port> ssl:...
# [<reason>]"), unless the reason is a TLS or certificate failure (the
# SSL/certificate subclasses put "SSL..." or "[SSL: ...]" first in it).
_DEMOTE = {
    "aidot.discover": re.compile(
        r":Error occurred: \[Errno (?:" + "|".join(_TRANSIENT_ERRNOS) + r")\]"
    ),
    "aidot.client": re.compile(
        r"^async_get ClientError: (?:"
        r"401,.*Please login again\."
        r"|Cannot connect to host [^\[]*\[(?!\[?SSL)"
        r")"
    ),
}


class UpstreamNoiseFilter(logging.Filter):
    """Drop upstream's routine chatter; keep everything that could matter."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Return True to emit the record."""
        try:
            message = record.getMessage()
        except Exception:  # a broken record must never break logging itself
            return True

        # Never write device credentials to the log, at any level.
        if _CREDENTIALS.search(message):
            return False

        # A recognised routine blip logged at ERROR: emit it as a WARNING, and
        # only if this logger would have emitted a WARNING at all.
        demote = _DEMOTE.get(record.name)
        if (
            record.levelno == logging.ERROR
            and demote is not None
            and demote.search(message)
        ):
            record.levelno = logging.WARNING
            record.levelname = logging.getLevelName(logging.WARNING)
            return logging.getLogger(record.name).isEnabledFor(logging.WARNING)

        # Real failures always pass, before any pattern matching.
        if record.levelno > logging.WARNING:
            return True

        # Anything we do not positively recognise as noise is emitted.
        if not _NOISE.search(message):
            return True

        # Recognised noise: keep it only when debug was deliberately enabled for
        # this logger, so `aidot.device_client: debug` still shows the protocol.
        return logging.getLogger(record.name).getEffectiveLevel() <= logging.DEBUG


def install() -> None:
    """Attach the filter to upstream's loggers. Safe to call repeatedly.

    Filters attached to a logger run for records created *by that logger*, so
    each upstream logger is handled by name rather than relying on propagation
    from a parent.
    """
    for name in _UPSTREAM_LOGGERS:
        logger = logging.getLogger(name)
        if any(isinstance(f, UpstreamNoiseFilter) for f in logger.filters):
            continue
        logger.addFilter(UpstreamNoiseFilter())
