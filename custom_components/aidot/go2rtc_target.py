"""Which go2rtc this integration publishes to.

An explicit `AIDOT_GO2RTC_API` first, then the add-on's go2rtc on
127.0.0.1:1984 / 8554, then a server this integration runs itself from the
go2rtc program Home Assistant ships (go2rtc_server), else none. Home
Assistant's bundled go2rtc is never a target: its go2rtc provider decodes the
server's whole stream list with go2rtc_client, whose Producer requires a
`url`, and a published stream's producer has none, so publishing there fails
every camera's WebRTC offer.

The add-on comes before this integration's own server, and an install that
has had one keeps waiting for it: see _own_server_is_due.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import aiohttp

from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from aidot_cameras.camera.go2rtc import (
    DEFAULT_BASE_URL,
    DEFAULT_RTSP_PORT,
    Go2rtcClient,
)

from . import go2rtc_server
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

KIND_EXPLICIT = "explicit"
KIND_ADDON = "addon"
#: The server this integration started itself (go2rtc_server).
KIND_MANAGED = "managed"
#: How long, once Home Assistant is running, an install that has had a go2rtc
#: on port 1984 waits for it before this integration starts its own. Long
#: enough for an add-on that starts after Home Assistant; an install known
#: to have none does not wait at all.
_OTHER_GRACE_S = 300.0
#: The same wait on the first start of a version that remembers the answer,
#: when nothing is known yet. Short, and once: an install with no other
#: go2rtc should not be kept from its cameras. async_settle asks again the
#: moment it is over; without it (a resolve that finds nothing is kept for
#: _TTL_S) it would run to the next resolve after that.
_FIRST_GRACE_S = 45.0
#: When the wait for a go2rtc on port 1984 ends, while there is one: set by
#: the first resolve that finds Home Assistant running and nothing there.
_WAITING_UNTIL = "go2rtc-waiting-for-other-until"
#: Set once it has been said that port 1984 answers while ours is in use.
_SAID_OTHER_APPEARED = "go2rtc-said-other-appeared"
#: The URL Home Assistant gives its own managed go2rtc (HA go2rtc/const.py,
#: HA_MANAGED_URL). A user's `go2rtc: url:` also fills hass.data["go2rtc"];
#: this one marks HA's own server, which is never a target, so
#: _ha_reads_target can answer for it without a probe.
HA_MANAGED_URL = "http://localhost:11984/"

_TTL_S = 60.0
_STORE = "go2rtc-target"
#: Set once the add-on has answered in this process; see _resolve.
_ADDON_SEEN = "go2rtc-addon-seen"
#: The kind last announced at INFO, so an uncached answer is not re-announced.
_ANNOUNCED = "go2rtc-target-announced"
# Whether the last resolved target answered, kept apart from _STORE so that
# invalidate() (which a failed registration calls on every view) does not make
# the "did not answer" line repeat once per view during an outage.
_LAST_ANSWERED = "go2rtc-target-last-answered"
#: Whether the last resolved target is read by HA's provider; see _ha_reads_target.
_HA_READS = "go2rtc-target-ha-reads"
#: Dispatched with the new value whenever that flips, so cameras holding a
#: publishing session can stop it (a running session keeps its first target).
SIGNAL_GO2RTC_HA_READS = "aidot_go2rtc_ha_reads"
#: Repairs issue raised while HA's provider reads the server we would publish into.
HA_READS_ISSUE = "go2rtc_shared_with_ha"
#: Whether SDES_NO_GO2RTC_ISSUE is currently raised; see note_sdes_no_go2rtc.
_NO_GO2RTC_RAISED = "go2rtc-sdes-no-go2rtc-raised"
#: Repairs issue raised once Home Assistant is running and an SDES camera has
#: no go2rtc to publish into at all (not the ha_reads case above, which has
#: its own issue). See camera.py _sdes_has_no_go2rtc.
SDES_NO_GO2RTC_ISSUE = "sdes_no_go2rtc"


@dataclass(frozen=True)
class Go2rtcTarget:
    api_url: str
    session: Any
    rtsp_host: str
    rtsp_port: int
    kind: str
    #: False for a server that answered earlier in this process and does not
    #: now (an add-on at its latest probe, this integration's own having
    #: exited): still the target (see _resolve), but nothing to publish a
    #: pullable camera into right now.
    answered: bool = True
    #: True when Home Assistant's own go2rtc provider reads this same server
    #: (see _ha_reads_target). Nothing may be published into it then: HA's
    #: client cannot decode a published stream and fails every WebRTC offer.
    ha_reads: bool = False
    #: The address a client of this server is built with, where that is not
    #: ``api_url``: the integration's own server's, which carries the
    #: credentials its API asks for. Kept out of the repr, and so of any log.
    client_url: str | None = field(default=None, repr=False)

    @property
    def private(self) -> bool:
        """Whether nothing off this host, or without its password, reaches it.

        Only this integration's own server. What must not be open to the
        network (the source that takes a viewer's microphone) goes on a
        private server and no other.
        """
        return self.kind == KIND_MANAGED

    def client(self, timeout: float = 5.0) -> Go2rtcClient:
        return Go2rtcClient(
            self.session, self.client_url or self.api_url, timeout=timeout
        )

    def rtsp_url(self, name: str) -> str:
        return f"rtsp://{self.rtsp_host}:{self.rtsp_port}/{name}"


def _host_of(url: str) -> str:
    return urlsplit(url).hostname or "127.0.0.1"


def _rtsp_port_override() -> int:
    """AIDOT_GO2RTC_RTSP_PORT, defensively: a bad value falls back and warns.

    A typo'd port must not break resolve_go2rtc_target on every call (it
    would never get cached), so a non-integer or out-of-range value logs one
    warning naming the variable and its value and falls back to the add-on's
    default port instead of raising.
    """
    raw = os.environ.get("AIDOT_GO2RTC_RTSP_PORT")
    if not raw:
        return DEFAULT_RTSP_PORT
    try:
        port = int(raw)
    except ValueError:
        port = None
    if port is None or not (1 <= port <= 65535):
        _LOGGER.warning(
            "AIDOT_GO2RTC_RTSP_PORT=%r is not a valid port (1-65535); using %d",
            raw,
            DEFAULT_RTSP_PORT,
        )
        return DEFAULT_RTSP_PORT
    return port


#: The go2rtc versions Home Assistant's client (go2rtc_client 0.4.0,
#: rest.py _MIN_VERSION_SUPPORTED / _MIN_VERSION_UNSUPPORTED) accepts. HA does
#: not load its provider for a server outside this range, so such a server is
#: never read by HA and cannot be broken by a published stream.
_HA_CLIENT_MIN = "1.9.13"
_HA_CLIENT_MAX = "2.0.0"
_LOOPBACK = {"localhost", "127.0.0.1", "::1"}


def _ha_client_accepts(value: object) -> bool | None:
    """Whether HA's client would load its provider for this go2rtc version.

    Parsed the way HA's client parses it (AwesomeVersion), so a version with a
    suffix ("1.9.14-dev") is judged as HA judges it. None when unparseable.
    """
    from awesomeversion import AwesomeVersion, AwesomeVersionException

    try:
        v = AwesomeVersion(str(value))
        return AwesomeVersion(_HA_CLIENT_MIN) <= v < AwesomeVersion(_HA_CLIENT_MAX)
    except (AwesomeVersionException, TypeError, ValueError):
        return None


def _host_port(url: str) -> tuple[str, int | None]:
    parts = urlsplit(url)
    try:
        port = parts.port
    except ValueError:
        port = None
    if port is None:
        port = {"http": 80, "https": 443}.get(parts.scheme)
    return (parts.hostname or "").lower(), port


async def _get_json(
    session: aiohttp.ClientSession, url: str, timeout: float = 3.0
) -> Any:
    """GET url and parse JSON with the raw session, never HA's decoder."""
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=timeout)) as r:
            if r.status != 200:
                return None
            return await r.json(content_type=None)
    except Exception:
        return None


async def _this_host_addresses(hass: HomeAssistant) -> set[str]:
    """This host's own addresses: loopback plus every adapter address HA knows."""
    found = set(_LOOPBACK)
    try:
        from homeassistant.components.network import async_get_adapters

        for adapter in await async_get_adapters(hass):
            for v4 in adapter.get("ipv4") or []:
                if v4.get("address"):
                    found.add(str(v4["address"]).lower())
            for v6 in adapter.get("ipv6") or []:
                if v6.get("address"):
                    found.add(str(v6["address"]).lower())
    except Exception:
        _LOGGER.debug("could not read the network adapters", exc_info=True)
    return found


async def _same_server_by_address(hass: HomeAssistant, a: str, b: str) -> bool:
    """Both URLs name this host (loopback or one of its own addresses) at the
    same port: one listener, so one server."""
    ha, pa = _host_port(a)
    hb, pb = _host_port(b)
    if pa is None or pa != pb:
        return False
    if ha == hb:
        return True
    mine = await _this_host_addresses(hass)
    return ha in mine and hb in mine


def is_publisher(producer: object) -> bool:
    """Whether an entry of a stream's ``producers`` is one that publishes to
    go2rtc, not one go2rtc dials. Up to 1.10.0 it has no ``url``; from 1.11.0
    it has the word ``external`` for one (internal/streams/producer.go)."""
    return isinstance(producer, dict) and producer.get("url") in (
        None,
        "",
        "external",
    )


async def _ha_reads_target(
    hass: HomeAssistant, api_url: str, session: aiohttp.ClientSession
) -> bool | None:
    """Whether Home Assistant's go2rtc provider reads the server at api_url.

    HA's provider lists the server's whole /api/streams on every WebRTC offer,
    and its client cannot decode a stream a camera publishes into (up to go2rtc
    1.10.0 the publisher has no url), so publishing into the server HA reads
    fails every camera's live view. True, False, or None when it cannot be told right now
    (the caller keeps its last answer). Gates, cheapest first:

    1. No handle, or HA's own managed server: False (installs without a
       ``go2rtc: url:`` line, the reference topology, stop here, no probe).
    2. HA's ``url:`` server outside the versions HA's client accepts: False,
       HA never loads its provider for it.
    3. Identity: HA's server lists our ``aidot_*`` streams (only this
       integration names streams so), or both URLs name this host at the same
       port, or both list the same non-empty set of streams. Build details
       (version, revision, config path) are not compared: two installs of one
       release share them.
    4. HA's server cannot be read: True only by address (same host and port),
       otherwise None.
    """
    cfg = hass.data.get("go2rtc")
    url = getattr(cfg, "url", None)
    ha_session = getattr(cfg, "session", None)
    if not (isinstance(url, str) and url and ha_session is not None):
        return False
    if url.rstrip("/") == HA_MANAGED_URL.rstrip("/"):
        return False
    base = url.rstrip("/")
    info = await _get_json(ha_session, f"{base}/api")
    if not isinstance(info, dict):
        return True if await _same_server_by_address(hass, url, api_url) else None
    accepts = _ha_client_accepts(info.get("version"))
    if accepts is False:
        return False
    theirs = await _get_json(ha_session, f"{base}/api/streams")
    if isinstance(theirs, dict) and any(str(k).startswith("aidot_") for k in theirs):
        return True
    if await _same_server_by_address(hass, url, api_url):
        return True
    our_streams = await _get_json(session, f"{api_url.rstrip('/')}/api/streams")
    if (
        isinstance(theirs, dict)
        and isinstance(our_streams, dict)
        and theirs
        and set(theirs) == set(our_streams)
    ):
        return True
    if not isinstance(theirs, dict) or accepts is None:
        return None
    return False


async def _addon_answers(hass: HomeAssistant) -> bool:
    """Does a go2rtc answer on the add-on's address? A 3 s probe."""
    client = Go2rtcClient(async_get_clientsession(hass), DEFAULT_BASE_URL, timeout=3.0)
    return await client.available()


def log_unanswered(api_url: str) -> None:
    """The one INFO line for a go2rtc target that stopped answering.

    Logged by the resolver for the add-on and by camera.py's reachability
    check for an explicit AIDOT_GO2RTC_API; each caller decides when.
    """
    _LOGGER.info(
        "go2rtc did not answer at %s; cameras that can be pulled will be"
        " served that way instead of publishing",
        api_url,
    )


def invalidate(hass: HomeAssistant) -> None:
    hass.data.setdefault(DOMAIN, {}).pop(_STORE, None)


async def resolve_go2rtc_target(hass: HomeAssistant) -> Go2rtcTarget | None:
    """The go2rtc to publish to, cached for a minute; None when there is none."""
    store = hass.data.setdefault(DOMAIN, {})
    cached = store.get(_STORE)
    now = time.monotonic()
    if cached and now - cached[0] < _TTL_S:
        return cached[1]
    target = await _resolve(hass)
    kind = target.kind if target else None
    if kind != store.get(_ANNOUNCED, ""):
        store[_ANNOUNCED] = kind
        _LOGGER.info(
            "go2rtc: publishing to %s",
            f"the {target.kind} server at {target.api_url} (RTSP {target.rtsp_host}:{target.rtsp_port})"
            if target
            else "nothing - no go2rtc answered; cameras that can be pulled are served that way",
        )
    was_answered = store.get(_LAST_ANSWERED, True)
    store[_LAST_ANSWERED] = target is None or target.answered
    if target is not None and not target.answered and was_answered:
        log_unanswered(target.api_url)
    _note_ha_reads(hass, store, target)
    if target is not None:
        # Any target resolving - an add-on or AIDOT_GO2RTC_API answering,
        # found by a DTLS camera's resolve as much as an SDES one's - means
        # this is not the "no go2rtc anywhere" case note_sdes_no_go2rtc(True)
        # describes. Clearing it here, not only from an SDES camera's own
        # _sdes_has_no_go2rtc, means a battery-only install with no viewer
        # yet still sees the issue clear as soon as the add-on answers.
        note_sdes_no_go2rtc(hass, False)
    # While Home Assistant is still starting, the add-on may simply not be up
    # yet, so a None then is not cached: the next call asks again.
    if hass.state is CoreState.running or target is not None:
        store[_STORE] = (now, target)
    return target


def _note_ha_reads(
    hass: HomeAssistant, store: dict[str, Any], target: Go2rtcTarget | None
) -> None:
    """On a change of target.ha_reads: log, raise or clear the issue, signal."""
    from homeassistant.helpers import issue_registry as ir
    from homeassistant.helpers.dispatcher import async_dispatcher_send

    reads = bool(target is not None and target.ha_reads)
    if reads == store.get(_HA_READS, False):
        return
    store[_HA_READS] = reads
    ha_url = getattr(hass.data.get("go2rtc"), "url", None) or "?"
    try:
        if reads:
            _LOGGER.warning(
                "go2rtc: Home Assistant's go2rtc (url: %s) is the server the"
                " cameras would publish into, and Home Assistant cannot read a"
                " published stream - every camera's live view would fail."
                " Standard cameras are pulled instead and SDES cameras are not"
                " streamed; see Settings -> Repairs",
                ha_url,
            )
            ir.async_create_issue(
                hass,
                DOMAIN,
                HA_READS_ISSUE,
                is_fixable=False,
                is_persistent=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=HA_READS_ISSUE,
                translation_placeholders={"url": ha_url},
            )
        else:
            ir.async_delete_issue(hass, DOMAIN, HA_READS_ISSUE)
    except Exception:  # a test double for hass, or a registry not yet loaded
        _LOGGER.debug("could not update the go2rtc shared issue", exc_info=True)
    async_dispatcher_send(hass, SIGNAL_GO2RTC_HA_READS, reads)


def note_sdes_no_go2rtc(hass: HomeAssistant, active: bool) -> None:
    """Raise or clear SDES_NO_GO2RTC_ISSUE, once per process per change.

    Called from camera.py's _sdes_has_no_go2rtc for every SDES camera on
    every setup and view, so the registry call itself (not just the
    per-camera log warning) must happen only when the state actually
    changes - otherwise every camera's every call would re-raise an issue
    that is already open.
    """
    from homeassistant.helpers import issue_registry as ir

    store = hass.data.setdefault(DOMAIN, {})
    if active == store.get(_NO_GO2RTC_RAISED, False):
        return
    store[_NO_GO2RTC_RAISED] = active
    try:
        if active:
            ir.async_create_issue(
                hass,
                DOMAIN,
                SDES_NO_GO2RTC_ISSUE,
                is_fixable=False,
                is_persistent=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=SDES_NO_GO2RTC_ISSUE,
            )
        else:
            ir.async_delete_issue(hass, DOMAIN, SDES_NO_GO2RTC_ISSUE)
    except Exception:  # a test double for hass, or a registry not yet loaded
        _LOGGER.debug("could not update the sdes no go2rtc issue", exc_info=True)


async def _ha_reads_or_last(
    hass: HomeAssistant,
    api_url: str,
    session: aiohttp.ClientSession,
    answered: bool,
) -> bool:
    """_ha_reads_target, keeping the last answer while it cannot be told.

    An add-on that is restarting cannot be read, and neither can HA's server
    when it is the same one; letting that read as "not read" cleared the flag,
    let sessions publish into the server when it came back, and broke every
    view until the next resolve. So an unanswered target, or an unknown
    answer, keeps the previous value.
    """
    last = bool(hass.data.setdefault(DOMAIN, {}).get(_HA_READS, False))
    if not answered:
        return last
    reads = await _ha_reads_target(hass, api_url, session)
    return last if reads is None else reads


async def _resolve(hass: HomeAssistant) -> Go2rtcTarget | None:
    explicit = os.environ.get("AIDOT_GO2RTC_API")
    if explicit:
        session = async_get_clientsession(hass)
        return Go2rtcTarget(
            explicit,
            session,
            _host_of(explicit),
            _rtsp_port_override(),
            KIND_EXPLICIT,
            ha_reads=await _ha_reads_or_last(hass, explicit, session, True),
        )
    store = hass.data.setdefault(DOMAIN, {})
    managed = go2rtc_server.mode()
    answers = await _addon_answers(hass)
    if answers:
        store[_ADDON_SEEN] = True
        store.pop(_WAITING_UNTIL, None)
        await go2rtc_server.async_note_other_seen(hass, True)
    if managed == "forced" or (managed == "auto" and go2rtc_server.is_target(hass)):
        # Ours, once started, stays the target for the life of the process:
        # a running session keeps the server it first published into.
        own = await _own_target(hass)
        if own is not None:
            if answers and managed == "auto" and not store.get(_SAID_OTHER_APPEARED):
                store[_SAID_OTHER_APPEARED] = True
                _LOGGER.info(
                    "go2rtc: a server now answers on 127.0.0.1:1984; the"
                    " cameras keep publishing into this integration's own"
                    " until Home Assistant restarts, then use that one"
                )
            return own
    # Sticky: once the add-on has answered in this process, a failed probe does
    # not drop the target. The add-on stays the target, marked unanswered:
    # pullable cameras use their serve, SDES still publishes.
    if answers or store.get(_ADDON_SEEN):
        session = async_get_clientsession(hass)
        return Go2rtcTarget(
            DEFAULT_BASE_URL,
            session,
            "127.0.0.1",
            DEFAULT_RTSP_PORT,
            KIND_ADDON,
            answered=answers,
            ha_reads=await _ha_reads_or_last(hass, DEFAULT_BASE_URL, session, answers),
        )
    if (
        managed == "auto"
        and hass.state is CoreState.running
        and await _own_server_is_due(hass, store)
    ):
        own = await _own_target(hass)
        if own is not None:
            return own
    # Nothing to publish into: Home Assistant's own go2rtc is never a target,
    # and this integration has no server of its own (no go2rtc program on
    # this system, it did not start, or it is switched off). Standard cameras
    # pull; SDES cameras open no session once HA is running (camera.py
    # _sdes_has_no_go2rtc). While HA is still starting,
    # resolve_go2rtc_target does not cache this None, so the add-on is asked
    # again once it may be up.
    return None


async def _own_server_is_due(hass: HomeAssistant, store: dict[str, Any]) -> bool:
    """Whether to start this integration's own go2rtc now.

    Called with Home Assistant running and nothing answering on port 1984. An
    install known to have no go2rtc there gets ours at once. One that had one
    (remembered across restarts) is given _OTHER_GRACE_S for it to come up:
    an add-on can start after Home Assistant, and cameras that moved to our
    server on a slow start would leave whatever else reads the add-on's
    server (an NVR, a dashboard card) without them. An install nothing is
    known about yet (the first start of a version that keeps the answer) is
    given _FIRST_GRACE_S, for the same reason. After the wait the other
    server is taken to be gone, or never there, and that is recorded, so the
    next start does not wait again.
    """
    seen = await go2rtc_server.async_other_seen(hass)
    if seen is False:
        return True
    grace = _OTHER_GRACE_S if seen else _FIRST_GRACE_S
    now = time.monotonic()
    if now < store.setdefault(_WAITING_UNTIL, now + grace):
        return False
    store.pop(_WAITING_UNTIL, None)
    if seen:
        _LOGGER.info(
            "go2rtc: the server that used to answer on 127.0.0.1:1984 has not"
            " answered for %d s since Home Assistant started; using this"
            " integration's own instead",
            int(grace),
        )
    await go2rtc_server.async_note_other_seen(hass, False)
    return True


def waiting_for_other(hass: HomeAssistant) -> float | None:
    """Seconds left of the wait for a go2rtc on port 1984, or None.

    While it lasts there is no target, and not because none can be had: this
    integration's own server is started when it is over.
    """
    until = hass.data.get(DOMAIN, {}).get(_WAITING_UNTIL)
    if not isinstance(until, float):
        return None
    return max(0.0, until - time.monotonic())


async def async_settle(hass: HomeAssistant) -> Go2rtcTarget | None:
    """Find the cameras' go2rtc now, and again when a wait for one is over.

    Run once Home Assistant has started. Nothing else asks until a camera is
    viewed, and the wait for a go2rtc on port 1984 would then begin with that
    view and be the viewer's. Returns what was found.
    """
    for _ in range(3):
        target = await resolve_go2rtc_target(hass)
        left = waiting_for_other(hass)
        if target is not None or left is None:
            return target
        await asyncio.sleep(left + 0.5)
        invalidate(hass)
    return None


async def _own_target(hass: HomeAssistant) -> Go2rtcTarget | None:
    """This integration's own server as a target, started if need be.

    None with no go2rtc program on this system, or while the server has never
    yet started: there is then nothing to publish into, which is what None
    says. One that ran and stopped stays the target, marked unanswered, as
    the add-on does: it is started again by the next resolve after its retry
    pause, on the ports it had.
    """
    server = await go2rtc_server.async_get_or_start(hass)
    if server is None or not server.started_once:
        return None
    server.is_target = True
    return Go2rtcTarget(
        server.api_url,
        async_get_clientsession(hass),
        "127.0.0.1",
        server.rtsp_port,
        KIND_MANAGED,
        answered=server.running,
        client_url=server.query_url,
    )
