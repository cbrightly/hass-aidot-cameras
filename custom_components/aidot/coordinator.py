"""Coordinator for Aidot."""

import asyncio
import contextlib
import inspect
from collections.abc import Awaitable, Callable, Container, Coroutine, Iterator
from dataclasses import dataclass
from datetime import timedelta
from ipaddress import IPv4Network
import logging
import os
import time
from typing import TYPE_CHECKING, Any, ClassVar, cast

from aidot_cameras import configure_stream_limits
from aidot_cameras.client import AidotClient
from aidot_cameras.const import (
    CONF_ACCESS_TOKEN,
    CONF_AES_KEY,
    CONF_DEVICE_LIST,
    CONF_ID,
    CONF_PRODUCT,
    CONF_SERVICE_MODULES,
    CONF_IDENTITY,
    CONF_MODEL_ID,
    RUNTIME_ONLY_LOGIN_INFO_KEYS,
    is_camera_model,
)
from aidot_cameras.camera.lan_control import (
    CameraLanClient,
    CameraLanError,
    discover_subnet,
)
from aidot_cameras.camera.models import CameraDeviceInformation, CameraStatusData

# Import from aidot_cameras, never `aidot`: the latter is an implementation
# detail of the camera library and an undeclared dependency for this
# integration.  `device_session_authenticated` is the library's shape-aware
# LAN-session check - see _is_connected below for why it is not a comparison.
from aidot_cameras.device_client import (
    CameraDeviceClient,
    DeviceClient,
    device_session_authenticated,
)
from aidot_cameras.camera.sd_playback import decode_playcontrol_reply
from aidot_cameras.lan_retry import LanRetryMixin
from aidot_cameras.exceptions import (
    AidotAuthFailed,
    AidotSdPlaybackUnavailable,
    AidotUserOrPassIncorrect,
)

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from . import (
    battery_issue,
    busy_issue,
    dtls_pins,
    library_settings,
    pin_issue,
    wifi_issue,
)
from .const import (
    CONF_ENABLE_LOCAL_CONTROL,
    DEFAULT_ENABLE_LOCAL_CONTROL,
    DOMAIN,
    SD_CONTINUOUS_DAYS,
    SD_LOOKBACK_DAYS,
    SD_PLAYBACK_CAP_S,
    SD_RIDE_MIN_INTERVAL_S,
    SD_RIDE_SETTLE_S,
    SD_SESSION_POLL_S,
    SD_SESSION_WAIT_S,
    SD_NEXT_HOLD_BATTERY_S,
    SD_NEXT_HOLD_S,
    SD_THUMBNAIL_CAP,
    SD_THUMBNAIL_CAP_SHORT,
    SD_THUMBNAIL_MORE_TIMEOUT_S,
    SD_THUMBNAIL_TIMEOUT_S,
    WIFI_ISSUE_RSSI_MIN_SPACING_S,
)
from .sd_recordings import (
    SdCache,
    is_continuous,
    sd_capture_done,
    sd_record_key,
    sd_record_stamp,
)

if TYPE_CHECKING:
    # A name from `aidot` itself, for the type checker only: the class a
    # device client's ``status`` is declared as.  The library re-exports that
    # client (DeviceClient is upstream's class) but not this, and its own
    # DeviceStatusData is a subclass a light's status is not an instance of.
    # python-aidot ships no py.typed, hence the ignore; pyright still reads
    # its source for the type.
    from aidot.device_client import (  # pyright: ignore[reportMissingTypeStubs]
        DeviceStatusData,
    )


@dataclass
class _HeldSdSession:
    """The session of a card recording that is over, kept for the next one."""

    session: Any
    #: Whether the live view was running before the play, to warm it again.
    was_warm: bool
    #: Ends the wait.
    timer: asyncio.Future[Any] | None = None


#: The camera's media slot is held for a card recording (media_slot_owner).
SLOT_SD = "sd"

#: The camera's answer when it will not play a recording (no card, no such
#: record): PLAY_START's reply carries this as its result channel. Measured on
#: an A000088 with no card, 2026-10-27.
_PLAY_REFUSED = 0xFFFFFFFF

#: How often a capture looks at what has arrived.
_CAPTURE_POLL_S = 0.5


type AidotConfigEntry = ConfigEntry[AidotDeviceManagerCoordinator]
_LOGGER = logging.getLogger(__name__)

#: The account refresh: the full device list (one request for the houses,
#: one per owned house for its devices, one for the product metadata), which
#: adds and removes devices and pushes their cloud attributes.
#:
#: A new device does not wait for it on an account with a camera: each
#: camera's 5-minute poll fetches the same full list (shared through a 60 s
#: cache), and a device in it that has no coordinator yet triggers this
#: refresh at once (_note_new_devices), so it appears within about 5 minutes
#: at no extra cost.
UPDATE_DEVICE_LIST_INTERVAL = timedelta(hours=6)
#: With no camera nothing else fetches the list, so the account refresh is
#: the only way a new device is found: every 30 minutes instead of 6 hours
#: (about 6 small requests an hour instead of one every 2 hours).
UPDATE_DEVICE_LIST_INTERVAL_NO_CAMERAS = timedelta(minutes=30)
UPDATE_CAMERA_ATTRS_INTERVAL = timedelta(minutes=5)
#: Sound detection, wifi and SD details change when someone edits a
#: setting, so they are polled far less often than device attributes.
EXTRAS_REFRESH_SECONDS = 30 * 60
#: The pause between two keys while the first set after a start is fetched.
EXTRAS_FILL_SECONDS = 30
UPDATE_LIGHT_RECONNECT_INTERVAL = timedelta(minutes=5)

_LIGHT_CONNECT_TIMEOUT = 10.0

_CONF_TYPE = "type"


def _module_identities(device: dict[str, Any]) -> Iterator[str]:
    """The identity of each service module the product advertises, lower-cased."""
    product = device.get(CONF_PRODUCT) or {}
    for module in product.get(CONF_SERVICE_MODULES) or []:
        yield (module.get(CONF_IDENTITY) or "").lower()


def _is_camera_device(device: dict[str, Any]) -> bool:
    """Return True if the device is a camera (IPC model or camera service module)."""
    if is_camera_model(device.get(CONF_MODEL_ID)):
        return True
    return any(
        "camera" in ident or "ipc" in ident for ident in _module_identities(device)
    )


def _has_usable_aes_key(device: dict[str, Any]) -> bool:
    """True when the record carries an aesKey the device client can actually use.

    Written defensively: ``aesKey`` may be absent, ``[]`` or ``[None]``, and the
    previous ``device[CONF_AES_KEY][0]`` indexed blindly - an empty list raised
    IndexError out of the comprehension that filters the device list, which
    dropped *every* remaining light rather than just the odd one.
    """
    aes_key = device.get(CONF_AES_KEY)
    return isinstance(aes_key, list) and bool(aes_key) and aes_key[0] is not None


#: The direction codes of the models known to move, by a marker in the model
#: id, for the window before the camera advertises its own: left and right
#: (see button.py for the codes) on the one reference model, which pans only.
_PTZ_FALLBACK_DIRECTIONS: dict[str, tuple[int, ...]] = {"A001064": (3, 6)}

#: What undoes ``_async_setup``'s three watches, on removal and on unload.
_STOP_WATCH_METHODS = (
    "async_stop_watching_unbind",
    "async_stop_watching_events",
    "async_stop_watching_attributes",
)

#: The camera coordinator's methods that stop a repair issue's watch.
_STOP_ISSUE_WATCHES = ("stop_pin_issue_watch", "stop_busy_issue_watch")


def camera_info_of(device_client: CameraDeviceClient) -> CameraDeviceInformation:
    """A camera client's info, which is the library's CameraDeviceInformation.

    The client declares ``info`` as the upstream class that one subclasses, so
    the type checker is told here, once.
    """
    return cast(CameraDeviceInformation, device_client.info)


def ptz_direction_codes(coordinator: "AidotCameraUpdateCoordinator") -> list[int]:
    """The PTZ direction codes this camera moves in; empty when none are known.

    The advertised codes -- the authoritative capability -- or, while there
    are none, the fallback for its model id: ptz_directions is sometimes empty
    at setup and arrives on a later refresh, and gating on it alone would
    strip controls from the one camera that needs them during that window.
    """
    info = camera_info_of(coordinator.device_client)
    if info.ptz_directions:
        return list(info.ptz_directions)
    model = info.model_id or ""
    for marker, codes in _PTZ_FALLBACK_DIRECTIONS.items():
        if marker in model:
            return list(codes)
    return []


def supports_ptz(coordinator: "AidotCameraUpdateCoordinator") -> bool:
    """Whether this camera can actually pan or tilt.

    Shared by button.py (which PTZ buttons to show) and switch.py (whether the
    auto-tracking switch ships at all). One definition, over the one source of
    direction codes (ptz_direction_codes): a control this firmware cannot
    perform is acknowledged and ignored, so a stale second copy of this rule
    produces a switch that silently does nothing.
    """
    return bool(ptz_direction_codes(coordinator))


def _advertises_light_control(device: dict[str, Any]) -> bool:
    """True when the product advertises a light control service module.

    Not every bulb reports ``type == "light"`` - controllers and strips report
    other types - so capability is the more reliable signal.
    """
    return any(
        ident.startswith("control.light") for ident in _module_identities(device)
    )


def _is_light_device(device: dict[str, Any]) -> bool:
    """Return True for a non-camera device this integration can drive as a light.

    Requires a usable aesKey (the device client cannot be built without one) and
    either ``type == "light"`` or an advertised light-control service module.
    """
    if _is_camera_device(device):
        return False
    if not _has_usable_aes_key(device):
        return False
    return device.get(_CONF_TYPE) == "light" or _advertises_light_control(device)


def _summarise_unclaimed(devices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What diagnostics show for a device the integration did not claim.

    Enough to say what it is and why it was not claimed; never the key.
    """
    rows = []
    for d in devices:
        product = d.get(CONF_PRODUCT) or {}
        rows.append(
            {
                "id": d.get(CONF_ID),
                "model_id": d.get(CONF_MODEL_ID),
                "type": d.get(_CONF_TYPE),
                "name": d.get("name"),
                "aes_key": "ok" if _has_usable_aes_key(d) else "missing",
                "service_modules": [
                    (m.get(CONF_IDENTITY) or "")
                    for m in (product.get(CONF_SERVICE_MODULES) or [])
                ],
            }
        )
    return rows


def _unclaimed_changed(seen: set[Any], devices: list[dict[str, Any]]) -> bool:
    """Update ``seen`` to the current ids; True when the set changed."""
    ids = {d.get(CONF_ID) for d in devices}
    if ids == seen:
        return False
    seen.clear()
    seen.update(ids)
    return True


def _set_status_callback(device_client: Any, callback: Any) -> None:
    """Register (or clear) the device's status-update callback.

    Non-camera devices are served by upstream's own ``DeviceClient``, which
    exposes the plain ``on_status_update`` attribute; the camera client adds a
    ``set_status_fresh_cb()`` helper that assigns the same attribute.  Prefer
    the helper when it exists so camera clients keep whatever bookkeeping it
    does, and fall back to the attribute for upstream's client.
    """
    setter = getattr(device_client, "set_status_fresh_cb", None)
    if callable(setter):
        setter(callback)
    else:
        device_client.on_status_update = callback


def _device_id(device_client: Any) -> str:
    """Return the device id for either client flavor.

    The camera client carries ``device_id`` directly; upstream's client exposes
    it as ``info.dev_id``.
    """
    return getattr(device_client, "device_id", None) or device_client.info.dev_id


def device_name(device_client: Any, fallback: str | None = None) -> str:
    """The name the account gave the device, else ``fallback``, else its id."""
    name = getattr(getattr(device_client, "info", None), "name", None)
    if name:
        return name
    return _device_id(device_client) if fallback is None else fallback


def _is_connected(device_client: Any) -> bool:
    """Return True when the device's LAN control session is authenticated.

    Delegates to the library, which is the only layer that knows how the
    installed upstream tracks this.  It is not one thing: upstream kept a
    private ``_state`` enum in 0.3.55 and replaced it with a
    ``connect_and_login`` property in 0.3.56, and both releases are live.

    This used to read ``_state`` directly.  That is not merely stale on 0.3.56
    - there is no ``_state`` at all, so the comparison evaluates False forever
    and every device reads as permanently disconnected, without raising.  The
    cost is bounded (a no-op reconnect attempt per poll; ``has_lan_state`` does
    not depend on this, precisely so a rename cannot pin every light to
    unknown), but it is invisible, which is why it goes through the library.
    """
    return device_session_authenticated(device_client)


async def _async_signed_in[T](
    ask: "Callable[[], Awaitable[T]]", sign_in: "Callable[[], Awaitable[bool]]"
) -> T:
    """``ask()`` the cloud, signing in again once if the token is refused.

    AidotAuthFailed means the access token and the refresh token are both
    gone (the integration was disabled for a while, say). ``sign_in`` tries
    the stored login (the client's async_ensure_token: a refresh token, then
    a headless re-login) and the question is asked once more; only when that
    fails does the user have to sign in (ConfigEntryAuthFailed).
    """
    try:
        return await ask()
    except AidotAuthFailed as error:
        if not await sign_in():
            raise ConfigEntryAuthFailed from error
    try:
        return await ask()
    except AidotAuthFailed as error:
        raise ConfigEntryAuthFailed from error


async def _ha_ipv4_networks(hass: HomeAssistant) -> list[IPv4Network]:
    """Home Assistant's enabled IPv4 networks, with prefixes, for the off-subnet test.

    From the network integration's adapters, which is the only helper that
    carries prefix lengths. Empty on any failure: no issue is raised on a guess.
    """
    try:
        from homeassistant.components.network import async_get_adapters

        adapters = await async_get_adapters(hass)
    except Exception:
        _LOGGER.debug("could not read the network adapters", exc_info=True)
        return []
    nets: list[IPv4Network] = []
    for adapter in adapters:
        if not adapter.get("enabled"):
            continue
        for v4 in adapter.get("ipv4") or []:
            try:
                nets.append(
                    IPv4Network(f"{v4['address']}/{v4['network_prefix']}", strict=False)
                )
            except (KeyError, ValueError):
                continue
    return nets


def _registry_device(reg: dr.DeviceRegistry, entry_id: str | None, dev_id: str):
    """The registry device for an AiDot device id, or None.

    Uses async_get_device_by_identifier, scoped to the config entry, where
    Home Assistant has it (2026.10 deprecates async_get_device, because
    identifiers are no longer unique across entries), and async_get_device on
    older versions. The one lookup every registry read here goes through, so
    a new call site cannot bring the deprecated call back.
    """
    lookup = getattr(reg, "async_get_device_by_identifier", None)
    if lookup is not None and isinstance(entry_id, str) and entry_id:
        return lookup((DOMAIN, dev_id), entry_id)
    return reg.async_get_device(identifiers={(DOMAIN, dev_id)})


def registry_device_name(hass: HomeAssistant, entry_id: str | None, dev_id: str):
    """The device's name in Home Assistant - the user's own if they set one -
    or None when the registry has no such device. Through _registry_device,
    like every registry read here."""
    device = _registry_device(dr.async_get(hass), entry_id, dev_id)
    if device is None:
        return None
    return device.name_by_user or device.name


def _device_disabled(hass: HomeAssistant, entry_id: str | None, dev_id: str) -> bool:
    """Whether the device with this id is disabled in Home Assistant.

    Best-effort: any registry error counts as enabled.
    """
    try:
        device = _registry_device(dr.async_get(hass), entry_id, dev_id)
    except Exception:
        return False
    return bool(device is not None and device.disabled_by is not None)


#: How many refreshes in a row must fail before the entities go unavailable.
#: One failed request is normal against this cloud; a run of them is not, and a
#: user staring at a battery reading from six hours ago deserves to be told.
CONSECUTIVE_FAILURES_BEFORE_UNAVAILABLE = 3


class _EntryTasks:
    """Background work bound to the config entry, so an unload cancels it."""

    config_entry: Any
    hass: HomeAssistant
    _entry_task_warned: bool = False

    def spawn_entry_task(
        self, coro: "Coroutine[Any, Any, Any]", name: str
    ) -> "asyncio.Future[Any]":
        """Run ``coro`` as a background task bound to the config entry, so an
        unload cancels it; on Home Assistant's own when there is no entry,
        which should not happen once set up - so that is said, once."""
        if self.config_entry is not None:
            return self.config_entry.async_create_background_task(self.hass, coro, name)
        if not self._entry_task_warned:
            self._entry_task_warned = True
            _LOGGER.warning(
                "No config entry to bind %s to; an unload will not cancel it", name
            )
        return self.hass.async_create_background_task(coro, name)


class AidotDeviceUpdateCoordinator(
    _EntryTasks, DataUpdateCoordinator["DeviceStatusData"]
):
    """Manage data for a single Aidot light device (TCP push updates)."""

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: AidotConfigEntry,
        device_client: DeviceClient,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            # Periodic interval drives reconnect attempts when TCP drops.
            update_interval=UPDATE_LIGHT_RECONNECT_INTERVAL,
        )
        self.device_client = device_client
        # The login in flight, if any. See _async_connect.
        self._login_task: asyncio.Future[Any] | None = None

    # True once the device itself has reported state over its LAN control
    # channel.  Until then the library's status object holds only defaults
    # (on=False, dimming/cct/rgbw unset), which must NOT be published as though
    # the device had said so - a bulb that is powered on but off-LAN would show
    # as "off" and invite a command that cannot be delivered.
    _has_lan_state: bool = False

    @property
    def has_lan_state(self) -> bool:
        """True when the status object holds real values the device reported."""
        return self._has_lan_state

    async def _async_setup(self) -> None:
        _set_status_callback(self.device_client, self._handle_status_update)
        await self._async_connect()

    async def _async_connect(self) -> None:
        """Start a LAN login and wait up to _LIGHT_CONNECT_TIMEOUT for it.

        The login runs as a task owned by the config entry and is never
        cancelled from here. The library bounds each attempt itself (20 s) and
        counts a failed one toward its retry ceiling. Cancelling it at 10 s, as
        this used to, meant an address that never answers was never counted, so
        it never reached the ceiling, its warning was never silenced and its
        repair issue never raised. The wait stays at 10 s so setup and the poll
        are no slower. A poll that finds the previous login still running
        waits on it rather than starting a second one.
        """
        if self._device_disabled():
            return
        task = self._login_task
        if task is None or task.done():
            name = f"aidot light login {_device_id(self.device_client)}"
            task = self.spawn_entry_task(self.device_client.async_login(), name)
            # Retrieve a late failure, so it is not logged as never retrieved.
            task.add_done_callback(lambda t: t.cancelled() or t.exception())
            self._login_task = task
        # Waited on, not shielded: Python 3.14's shield logs a login that fails
        # after the wait gave up as an error of its own, on top of the
        # library's warning. asyncio.wait leaves the login running past the
        # timeout, or a cancelled caller, as the shield did.
        done, _ = await asyncio.wait((task,), timeout=_LIGHT_CONNECT_TIMEOUT)
        if not done:
            _LOGGER.debug(
                "Light %s: LAN login still running after %.0f s; the library"
                " ends and counts the attempt (will retry)",
                _device_id(self.device_client),
                _LIGHT_CONNECT_TIMEOUT,
            )
            return
        task.result()

    def _device_disabled(self) -> bool:
        """Whether the owner disabled this light's device in Home Assistant.

        A disabled device has no running entity, so nothing polls it, but its
        LAN login still ran at every startup and logged a connect warning for a
        device the owner had switched off. Enabling it reloads the entry, which
        connects it then. See _device_disabled.
        """
        return _device_disabled(
            self.hass,
            getattr(self.config_entry, "entry_id", None),
            _device_id(self.device_client),
        )

    def _handle_status_update(self, status: "DeviceStatusData") -> None:
        # Only the device's own LAN push reaches here, so this is the signal that
        # the status object holds real values rather than defaults.  It also has
        # to be able to go BACK to defaults: the library's reset() sets
        # status.online False and then notifies, so following that flag both ways
        # is what keeps a dropped bulb from being republished with its last-known
        # values.  The cloud-online carry in _sync_light_coordinators writes
        # status.online directly and never comes through here, so it cannot
        # resurrect this flag.
        self._has_lan_state = bool(getattr(status, "online", False))
        self.async_set_updated_data(status)

    async def _async_update_data(self) -> "DeviceStatusData":
        # Periodic poll: attempt reconnect if the TCP link went down.
        if not _is_connected(self.device_client):
            await self._async_connect()
        # Best effort: the off-subnet check must never fail the poll, or the
        # light would go unavailable over a repair hint.
        try:
            self._note_lan_issue()
        except Exception:
            _LOGGER.debug("off-subnet check failed", exc_info=True)
        return self.device_client.status

    def _note_lan_issue(self) -> None:
        """Raise or clear the off-subnet repair issue from this poll's state."""
        from . import lan_issue

        manager = getattr(self.config_entry, "runtime_data", None)
        networks = list(getattr(manager, "lan_networks", None) or [])
        # A light's client is the library's LightDeviceClient; the LAN-retry
        # accessors it adds are not on the DeviceClient get_device_client is
        # declared to return.
        dc = cast(LanRetryMixin, self.device_client)
        lan_issue.note_light_off_subnet(
            self.hass,
            _device_id(dc),
            name=device_name(dc),
            address=dc.lan_address,
            networks=networks,
            raise_it=lan_issue.wants_issue(dc, networks),
        )


class AidotCameraUpdateCoordinator(AidotDeviceUpdateCoordinator):
    """Manage data for a single Aidot camera device (MQTT polled attributes)."""

    # What __init__ sets, as class-level defaults, so an instance made without
    # it (tests build some with __new__) reads the same starting values. The
    # mutable ones are not here: see _extras_state.
    media_slot_owner: str | None = None
    _sd_held: "_HeldSdSession | None" = None
    _sd_closing: "asyncio.Future[None] | None" = None
    _live_is_watched: "Callable[[], Awaitable[bool]] | None" = None
    _live_playing: "Callable[[], None] | None" = None
    sdes_audio_override: bool | None = None
    _sd_playing: str | None = None
    _extras_due: float = 0.0
    _extras_index: int = 0
    _extras_task: "asyncio.Future[Any] | None" = None
    _extras_inflight: bool = False
    #: Stops the DTLS certificate issue's watch (pin_issue.py), once started.
    _pin_issue_unsub: "Callable[[], None] | None" = None
    #: The busy camera issue's watch (busy_issue.py), once started.
    _busy_issue_watch: "busy_issue.BusyIssueWatch | None" = None
    #: The battery notices of a battery camera, from its first poll on.
    _battery_issues: "battery_issue.BatteryIssueWatch | None" = None
    device_client: CameraDeviceClient

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: AidotConfigEntry,
        device_client: CameraDeviceClient,
        manager: "AidotDeviceManagerCoordinator",
    ) -> None:
        super().__init__(hass, config_entry, device_client)
        # Consecutive failed cloud refreshes. See _refresh_failed: the
        # entities only go unavailable after a run of them, not one blip.
        self._consecutive_failures = 0
        self.update_interval = UPDATE_CAMERA_ATTRS_INTERVAL
        self._manager = manager
        self._motion_listeners: list[Callable[[dict[str, Any]], None]] = []
        # Per-camera serve-audio override set by the "Camera audio" switch:
        # None = follow the global SDES-audio option; True/False = force it for
        # this camera.  Read by AidotCamera._connect_options; applied on the next
        # stream open.
        self.sdes_audio_override: bool | None = None
        # The last on-device listing, and the machinery for taking another.
        # The library is stateless about this on purpose - it answers what a
        # session says, and the policy about when a session is worth having is
        # here, because only this side knows what one costs.
        self.sd_cache: SdCache | None = None
        # Camera "extras": sound detection, wifi and SD-card details. These are
        # not in the cloud device payload -- each is an MQTT round trip to the
        # camera -- so they are fetched on a much slower cadence than the
        # 5-minute attribute poll, and from a battery camera, which is asleep
        # and would answer nothing, only over a view (async_ride_extras).
        self.camera_extras: dict[str, Any] = {}
        self._extras_due: float = 0.0
        self._extras_index: int = 0
        self._extras_task = None
        self._extras_inflight: bool = False
        self._extras_tried: set[str] = set()
        # One line per camera at setup, so "is the new code actually loaded?"
        # is answerable from the log instead of inferred from silence.
        _LOGGER.debug(
            "extras: rotation armed for %s (%s)",
            device_client.device_id,
            "battery" if device_client.is_battery_camera else "mains",
        )
        self._sd_opener: Callable[[], Awaitable[bool | None]] | None = None
        self._sd_lock = asyncio.Lock()
        # Which feature holds the camera's single media slot: SLOT_SD while a
        # card recording is being played, None otherwise (the live view, or
        # nothing). The camera entity reads it and opens no live session while
        # it is SLOT_SD - a second session fights the first for the slot, and
        # the library refuses to play while this client streams live.
        self.media_slot_owner: str | None = None
        self._slot_lock = asyncio.Lock()
        # Lent by the camera entity (register_live_controls), as the session
        # opener is: stop its live session, say whether one is running, and
        # warm one again.
        self._live_stop: Callable[[], Awaitable[None]] | None = None
        self._live_is_warm: Callable[[], bool] | None = None
        self._live_rewarm: Callable[[bool], Coroutine[Any, Any, Any]] | None = None
        self._live_end: Callable[[str], None] | None = None
        self._live_is_watched: Callable[[], Awaitable[bool]] | None = None
        self._live_playing: Callable[[], None] | None = None
        # The last play's session while it waits for the next (_HeldSdSession).
        self._sd_held: _HeldSdSession | None = None
        self._sd_closing: asyncio.Future[None] | None = None
        self._rewarm_task: asyncio.Future[Any] | None = None
        self._sd_stop_requested = False
        # The recording being played (its sd_record_key), the ones queued
        # behind it, and the queued ones a stop has cancelled, so a stop names
        # one recording and never ends another's fetch.
        self._sd_playing: str | None = None
        self._sd_waiting: dict[str, int] = {}
        self._sd_cancelled: set[str] = set()
        # The listing that rides a battery camera's view (async_ride_sd_listing):
        # whether one is waiting on a session or listing right now, and when
        # one was last sent (time.monotonic), for SD_RIDE_MIN_INTERVAL_S.
        self._sd_ride_running = False
        self._sd_ride_sent_at: float | None = None
        # When a listing last got as far as the camera (time.monotonic): set
        # by async_list_sd_recordings once the library says it asked.
        self._sd_listing_asked_at: float | None = None
        # The weak Wi-Fi issue (wifi_issue.py): this camera's readings, what
        # the issue registry currently shows for it (None for no issue, else
        # the figures), and what decides whether a poll's signal value is a
        # new reading (see _wifi_reading_is_new).
        self._weak_wifi = wifi_issue.WeakWifiTracker()
        self._weak_wifi_shown: tuple[int | None, int] | None = None
        self._wifi_counted_at: float | None = None
        self._wifi_counted_rssi: Any = None
        self._wifi_awake_seen = False

    @property
    def sd_playback_active(self) -> bool:
        """Whether a card recording holds the camera's media slot right now."""
        return self.media_slot_owner == SLOT_SD

    def register_session_opener(
        self, opener: "Callable[[], Awaitable[bool | None]]"
    ) -> Callable[[], None]:
        """Let the camera entity lend the coordinator its way of opening a session.

        The entity owns the serve URLs and the connect options; the coordinator
        owns the cache. Rather than copy the former into the latter, the entity
        hands over the one call - which is already the prewarm path, so it goes
        through the open-gate and skips a camera the cloud says is offline.

        The opener returns False when it is known to have opened nothing (an
        SDES battery camera with nowhere to publish into, for instance) so the
        caller does not wait for a session that was never asked for. True or
        None (an older opener's implicit return) means "treat this as opened",
        which is this method's long-standing behaviour.
        """
        self._sd_opener = opener

        def _remove() -> None:
            if self._sd_opener is opener:
                self._sd_opener = None

        return _remove

    async def _async_list_when_the_session_lands(
        self, fn: "Callable[..., Awaitable[Any]]", dc: Any, span: dict[str, Any]
    ) -> Any:
        """Keep asking (``fn(**span)``) until the session the opener asked for exists, or give up.

        The opener does not leave a session behind when it returns. It starts
        the library's keepalive, which sets its options, schedules the handshake
        and returns at once - the session it will hold is assigned inside that
        background loop when the open completes, 15-21 s later on DTLS and
        25-70 s later on a cold SDES camera. Listing at the instant the opener
        returns therefore lists with no session, gets "could not ask", and
        leaves the cache untouched: the one path allowed to spend a camera wake
        spends it and lists nothing, and the user sees "Not listed yet - press
        the ... button" after pressing exactly that button.

        Re-asking IS the wait. A listing with no session costs nothing - the
        library answers before it sends a request - so this polls the same call
        rather than reaching into the client for the private attribute that
        holds the session. The first answer wins, including a camera that
        answered nothing: re-asking for a better answer would spend the second
        set of requests this lock exists to avoid.
        """
        deadline = time.monotonic() + SD_SESSION_WAIT_S
        while time.monotonic() < deadline:
            # A camera the cloud says has gone offline is not going to hand us a
            # session, and waiting out the full window for it would hold this
            # lock - and a pressed button - for over a minute for nothing.
            if not getattr(getattr(dc, "status", None), "online", True):
                _LOGGER.debug(
                    "Gave up waiting for a session to list %s: camera is offline",
                    getattr(dc, "device_id", "?"),
                )
                return None
            await asyncio.sleep(SD_SESSION_POLL_S)
            result = await fn(**span)
            if result is not None:
                return result
        _LOGGER.debug(
            "No session to list %s arrived within %ss",
            getattr(dc, "device_id", "?"),
            SD_SESSION_WAIT_S,
        )
        return None

    async def async_list_sd_recordings(
        self,
        *,
        open_session: bool = False,
        only_if_stale: bool = False,
        keep_on_failure: bool = False,
    ) -> bool:
        """Take a fresh on-device listing. Returns True if the cache was updated.

        ``open_session`` is the ONLY path in this integration that deliberately
        opens a session to list, and it exists solely behind a button a person
        presses. Never call it on a schedule: the open-gate serialises
        handshakes across every camera, and that serialisation was this
        project's signature failure.

        ``only_if_stale`` re-decides, under the lock, whether the listing is
        still worth taking. A piggyback that queued behind another listing
        judged staleness against a cache that listing has since replaced, so
        without this it refreshes what is already fresh.

        ``keep_on_failure`` is for a listing that rides a session it has no
        say over (async_ride_sd_listing): one the camera did not answer, or
        one cut short because that session ended, does not replace a list the
        camera did give. The button keeps reporting silence as silence.
        """
        dc = self.device_client
        fn = dc.async_get_sd_recordings
        if self.sd_playback_active:
            # A recording is being played: its session carries the play's own
            # commands, and a listing sent down the same channel would cross
            # them. The next session lists.
            return False
        # A listing rides a live session, or opens one.
        await self.async_let_go_of_sd_session()

        # One listing at a time per camera: a button press during a piggyback
        # would otherwise send two sets of requests down the same channel.
        async with self._sd_lock:
            if (
                only_if_stale
                and self.sd_cache is not None
                and not self.sd_cache.is_stale(time.time())
            ):
                # Whoever held the lock has just listed. Serialising the second
                # listing behind the first is not the same as not sending it,
                # and sending it costs two more AVIO requests - up to 23 s of
                # timeouts on a silent camera - to re-fetch what was written
                # milliseconds ago.
                return False

            opened = False
            if open_session and self._sd_opener is not None:
                try:
                    # False means the opener knows it opened nothing (an SDES
                    # battery camera with nowhere to publish into, say) - skip
                    # waiting for a session that was never asked for. True or
                    # None (an older opener's implicit return) means treat
                    # this as opened, same as before this check existed.
                    if await self._sd_opener() is not False:
                        opened = True
                except Exception as exc:
                    _LOGGER.debug(
                        "Could not open a session to list %s: %s", dc.device_id, exc
                    )
            # The button also asks for the recordings a camera makes round the
            # clock. A listing that rides a view does not: they are many, and it
            # has the channel only for as long as the viewer stays.
            span: dict[str, Any] = {"days": SD_LOOKBACK_DAYS}
            if open_session:
                span |= {"continuous": True, "continuous_days": SD_CONTINUOUS_DAYS}
            try:
                result = await fn(**span)
                if result is None and opened:
                    # We asked for this session ourselves, so it is worth
                    # waiting for. A piggyback never gets here: it lists from a
                    # session that exists or not at all.
                    result = await self._async_list_when_the_session_lands(fn, dc, span)
            except Exception as exc:
                _LOGGER.debug("On-device listing failed for %s: %s", dc.device_id, exc)
                return False

            if result is None:
                # "Could not ask", not "the card is empty". Overwriting the
                # cache here would publish a claim the camera never made.
                return False

            # Anything but None means the requests went to the camera, heard
            # or not. The ride's rate limit counts from here, not from every
            # attempt that ended before it sent anything.
            self._sd_listing_asked_at = time.monotonic()

            previous = self.sd_cache
            if keep_on_failure:
                why = self._sd_listing_failed(dc, result, previous)
                if why is not None:
                    _LOGGER.debug(
                        "On-device listing of %s over a view's session failed"
                        " (%s); the previous list is kept",
                        dc.device_id,
                        why,
                    )
                    return False

            thumbnails: dict[str, bytes] = {}
            records = list(result.records)
            if previous is not None and not result.continuous_answered:
                # Not asked for the recordings made round the clock, or asked in
                # vain: the ones already held are kept.
                records += [r for r in previous.records if is_continuous(r)]
            if previous is not None:
                # A picture already held for a recording still on the card is
                # the same picture, and is not asked for again.
                listed = {sd_record_key(r) for r in result.records}
                thumbnails = {
                    k: v for k, v in previous.thumbnails.items() if k in listed
                }
            # The list first: the pictures can take a dozen seconds, and the
            # session can end before them.
            cache = self.sd_cache = SdCache(
                thumbnails=thumbnails,
                records=records,
                # Carried, not re-derived: after this point nothing can tell a
                # silent camera from an empty card, so the library's answer is
                # the only place the distinction exists.
                answered=result.answered,
                complete=result.complete,
                continuous_listed=result.continuous_answered
                or (previous is not None and previous.continuous_listed),
                fetched_at=time.time(),
            )
            short = not open_session or getattr(dc, "is_battery_camera", False)
            cache.thumbnails.update(
                await self._async_sd_thumbnails(
                    dc,
                    [r for r in result.records if not is_continuous(r)],
                    held=thumbnails,
                    cap=SD_THUMBNAIL_CAP_SHORT if short else SD_THUMBNAIL_CAP,
                )
            )
            # Deliberately NOT async_update_listeners(): the camera
            # coordinator's listeners are entity state writes driven by device
            # data, nothing subscribes to this cache, and the browser pulls it
            # on demand. Firing them from a background listing would push a
            # state write for every camera entity with no new data behind it.
            return True

    @staticmethod
    def _sd_listing_failed(
        dc: Any, result: Any, previous: SdCache | None
    ) -> str | None:
        """Why a listing taken over somebody else's session is not kept; None
        when it is.

        The viewer whose session it rides can leave at any moment, and the
        library reports a channel that died under a request exactly as it
        reports a silent camera: ``answered`` False, or a list that stops
        short (``complete`` False). Neither says anything about the card.
        """
        if previous is None:
            # Nothing is held that this could spoil. It is stored as the
            # button's would be: an unanswered one says "the camera did not
            # answer" and expires early (SdCache.is_stale), which is more
            # than a list that was never taken says.
            return None
        if not result.answered:
            return "the camera did not answer"
        if not result.complete and not dc.has_live_session and previous.answered:
            # A partial list from a camera still connected is the camera's
            # own answer and is shown as partial. This one was cut off by the
            # session ending; with nothing better held it is still kept.
            return "the session ended before the list was whole"
        return None

    def register_live_controls(
        self,
        *,
        stop: "Callable[[], Awaitable[None]]",
        is_warm: "Callable[[], bool]",
        rewarm: "Callable[[bool], Coroutine[Any, Any, Any]]",
        end: "Callable[[str], None]",
        is_watched: "Callable[[], Awaitable[bool]] | None" = None,
        playing: "Callable[[], None] | None" = None,
    ) -> Callable[[], None]:
        """Let the camera entity lend the calls a card playback needs from it.

        The entity owns the live session's go2rtc target and its stop
        bookkeeping, so a playback stops and restores the live view through it
        rather than reaching past it into the library. ``rewarm(warm)`` is
        called after every play: it clears the playback status, and warms the
        live session again only when ``warm``. ``end(why)`` lets go of a running
        session, for the next view to open the camera anew. ``is_watched()`` says
        whether somebody has the live view open. ``playing()`` sets the playback
        status for a recording that follows another, with no live view to stop.
        """
        self._live_stop, self._live_is_warm, self._live_rewarm = stop, is_warm, rewarm
        self._live_end = end
        self._live_is_watched, self._live_playing = is_watched, playing

        def _remove() -> None:
            if self._live_stop is stop:
                self._live_stop = self._live_is_warm = self._live_rewarm = None
                self._live_end = self._live_is_watched = self._live_playing = None

        return _remove

    @callback
    def end_live_session(self, why: str) -> None:
        """Let go of the live session, if one runs, and with it the stream Home
        Assistant made of it: for a change that only a new session can have."""
        if self._live_end is not None:
            self._live_end(why)

    def request_sd_playback_stop(self, key: str | None = None) -> bool:
        """End a card playback; False when there was nothing to stop.

        ``key`` names one recording (its sd_record_key): the fetch of that one
        is stopped, or, if it is still queued behind another, cancelled before
        it starts. Another recording's fetch is never touched. None (the
        service) stops whatever is playing.
        """
        if key is not None and key != self._sd_playing:
            if key in getattr(self, "_sd_waiting", {}):
                self._sd_cancelled.add(key)
                return True
            return False
        if not self.sd_playback_active:
            return False
        self._sd_stop_requested = True
        return True

    async def async_capture_sd_recording(self, record: Any, ts_path: str) -> str:
        """Play one recording off the card into ``ts_path``; the outcome.

        ``"ok"``, ``"partial"`` (it ended - stopped, capped or gone quiet -
        short of the length the camera reported), ``"cancelled"`` (stopped
        while queued, before it began), ``"refused"`` (the camera would not
        play it), ``"no_media"``, ``"unavailable"`` (the library cannot play
        it here) or ``"failed"``.

        Takes the camera's one media slot for the length of the play: the live
        session is stopped first (the library refuses to play while this
        client streams live, and two sessions fight for the slot anyway), live
        opens back off while it is held, and the live view is warmed again
        afterwards only if it was warm before and the camera is not on a
        battery. One play per camera at a time; a second waits.
        """
        key = sd_record_key(record)
        self._sd_waiting[key] = self._sd_waiting.get(key, 0) + 1
        try:
            async with self._slot_lock:
                if key in self._sd_cancelled:
                    self._sd_cancelled.discard(key)
                    return "cancelled"
                self._sd_playing = key
                try:
                    return await self._hold_slot_and_capture(record, ts_path)
                finally:
                    self._sd_playing = None
        finally:
            left = self._sd_waiting.get(key, 1) - 1
            if left:
                self._sd_waiting[key] = left
            else:
                self._sd_waiting.pop(key, None)
                self._sd_cancelled.discard(key)

    async def _hold_slot_and_capture(self, record: Any, ts_path: str) -> str:
        """Take the slot, stop the live view, capture, hand the slot back.

        The session of a play that ended well is kept for a moment, in case
        another recording follows (_keep_sd_session). The slot is free all that
        time: a live view that opens takes it (async_let_go_of_sd_session).
        """
        dc = self.device_client
        battery = bool(getattr(dc, "is_battery_camera", False))
        held = await self._take_held_sd_session()
        watched = False
        pending = self._rewarm_task
        if held is not None:
            was_warm = held.was_warm
        elif pending is not None and not pending.done():
            # The previous play is still warming the live view: it was
            # warm before that play, so it counts as warm before this one.
            pending.cancel()
            was_warm = True
        else:
            was_warm = bool(self._live_is_warm and self._live_is_warm())
        self.media_slot_owner = SLOT_SD
        self._sd_stop_requested = False
        kept = None
        try:
            if held is None:
                if was_warm and self._live_is_watched is not None:
                    watched = await self._live_is_watched()
                if self._live_stop is not None:
                    await self._live_stop()
                else:
                    await dc.async_stop_streaming()
            elif self._live_playing is not None:
                self._live_playing()
            outcome, kept = await self._capture(
                dc,
                record,
                ts_path,
                held.session if held is not None else None,
                # Whoever was watching gets the picture back at once.
                keep_s=None
                if watched
                else SD_NEXT_HOLD_BATTERY_S
                if battery
                else SD_NEXT_HOLD_S,
            )
            return outcome
        finally:
            self.media_slot_owner = None
            self._sd_stop_requested = False
            if kept is not None:
                self._keep_sd_session(
                    kept,
                    was_warm and not battery,
                    SD_NEXT_HOLD_BATTERY_S if battery else SD_NEXT_HOLD_S,
                )
            else:
                self._rewarm_live(was_warm and not battery)

    def _rewarm_live(self, warm: bool) -> None:
        """Clear the playback status, and warm the live view again if ``warm``."""
        if self._live_rewarm is not None:
            # Entry-bound, so an unload cancels a re-warm still opening.
            self._rewarm_task = self.spawn_entry_task(
                self._live_rewarm(warm), "aidot rewarm after sd playback"
            )

    def _keep_sd_session(self, session: Any, was_warm: bool, hold_s: float) -> None:
        """Keep a finished play's session for the next recording, for a while."""

        async def _wait() -> None:
            await asyncio.sleep(hold_s)
            await self.async_let_go_of_sd_session()

        held = self._sd_held = _HeldSdSession(session, was_warm)
        held.timer = self.spawn_entry_task(_wait(), "aidot sd session kept")
        if self._live_rewarm is not None:
            # Nothing plays any more: the status says so.
            self.spawn_entry_task(self._live_rewarm(False), "aidot sd playback over")

    async def _take_held_sd_session(self) -> _HeldSdSession | None:
        """The kept session, no longer kept. One that is being closed is waited
        for: the camera has the one slot."""
        closing = self._sd_closing
        if closing is not None and not closing.done():
            await asyncio.wait({closing})
        held, self._sd_held = self._sd_held, None
        if held is not None and held.timer is not None:
            if held.timer is not asyncio.current_task():
                held.timer.cancel()
        return held

    async def async_let_go_of_sd_session(self, *, rewarm: bool = True) -> None:
        """Close the session kept for the next card recording, if there is one.

        ``rewarm`` is False for a caller that opens the live view itself, or is
        shutting down: it gets the camera to itself when this returns.
        """
        held = await self._take_held_sd_session()
        if held is None:
            return

        async def _close() -> None:
            try:
                await held.session.stop()
            except Exception:
                _LOGGER.debug("a kept playback session failed to stop", exc_info=True)

        # A task of its own: whoever asked can go away, a viewer say, and the
        # camera has to be let go all the same.
        closing = self._sd_closing = asyncio.ensure_future(_close())
        await asyncio.shield(closing)
        if rewarm:
            self._rewarm_live(held.was_warm)

    async def _play_on(self, session: Any, record: Any, ts_path: str) -> bool:
        """Play ``record`` on the session of the recording before it; False
        when that session cannot, and is closed."""
        if getattr(session, "can_play_next", False):
            try:
                await session.async_sd_play_next(
                    record,
                    output_path=ts_path,
                    max_seconds=SD_PLAYBACK_CAP_S,
                    whole_sound=True,
                    growing=True,
                )
                return True
            except Exception as exc:
                _LOGGER.debug(
                    "camera %s: the open session did not take the next recording"
                    " (%s); opening another",
                    self.device_client.device_id,
                    exc,
                )
        with contextlib.suppress(Exception):
            await session.stop()
        return False

    async def _capture(
        self,
        dc: Any,
        record: Any,
        ts_path: str,
        kept: Any = None,
        *,
        keep_s: float | None = None,
    ) -> tuple[str, Any]:
        """Play ``record`` into ``ts_path``, on the session ``kept`` if it can.

        Returns the outcome (async_capture_sd_recording), and the session when it
        was left open for the next recording: for ``keep_s`` seconds, or not at
        all with None. The file is finished either way.
        """
        device = getattr(dc, "device_id", "?")
        opened = time.monotonic()
        try:
            if kept is not None and await self._play_on(kept, record, ts_path):
                session = kept
            else:
                session = await dc.async_open_sd_playback(
                    record,
                    output_path=ts_path,
                    max_seconds=SD_PLAYBACK_CAP_S,
                    whole_sound=True,
                    # Readable from the start while it is written (sd_hls.py).
                    growing=True,
                )
        except AidotSdPlaybackUnavailable as exc:
            _LOGGER.warning("camera %s: cannot play this recording: %s", device, exc)
            return "unavailable", None
        except Exception as exc:
            _LOGGER.warning("camera %s: playing a recording failed: %s", device, exc)
            return "failed", None

        reply = asyncio.ensure_future(session.playback_reply(SD_PLAYBACK_CAP_S))
        clip_seconds: int | None = None
        level, first_at, grew_at = -1, None, None
        why = None
        finished = left_open = False
        try:
            while True:
                if reply.done() and clip_seconds is None and not reply.cancelled():
                    try:
                        answer = reply.result()
                        decoded = (
                            decode_playcontrol_reply(bytes(answer.payload))
                            if answer is not None
                            else None
                        )
                    except Exception as exc:
                        # No reply is not a failed play: the media decides.
                        _LOGGER.debug(
                            "camera %s: PLAY_START reply unreadable: %s", device, exc
                        )
                        decoded = None
                    if decoded is not None and decoded.result_channel == _PLAY_REFUSED:
                        return "refused", None
                    clip_seconds = decoded.clip_seconds if decoded else 0
                now_level = await self._media_level(session, ts_path)
                now = time.monotonic()
                if now_level > level:
                    if level >= 0 or now_level > 0:
                        grew_at = now
                        first_at = first_at or now
                    level = now_level
                # The camera marks the end of the recording: the frame time
                # on SDES (library 1.0.0rc65+), PLAY_END on either transport
                # (the next library release). A recording sent faster than it
                # plays - a night clip at a low frame rate - is whole by then,
                # however little wall-clock time it took.
                why = sd_capture_done(
                    now=now,
                    opened_at=opened,
                    first_bytes_at=first_at,
                    last_growth_at=grew_at,
                    clip_seconds=clip_seconds,
                    ended=session.playback_ended,
                    # Only an SDES session goes back for sound.
                    gathering=getattr(session, "gathering_sound", False),
                )
                if why or self._sd_stop_requested:
                    break
                await asyncio.sleep(_CAPTURE_POLL_S)
            finished = True
        finally:
            reply.cancel()
            finish = getattr(session, "async_sd_finish", None)
            if finished and first_at is not None and keep_s and finish is not None:
                # The file whole, the session open for another recording.
                left_open = await self._finish_and_keep(session, finish, keep_s)
            if not left_open:
                try:
                    await session.stop()
                except Exception:
                    _LOGGER.debug(
                        "camera %s: playback stop failed", device, exc_info=True
                    )
        _LOGGER.info(
            "camera %s: card recording captured (%s, %.0f s, clip %s s)",
            device,
            why or "stopped",
            time.monotonic() - opened,
            clip_seconds,
        )
        still_open = session if left_open else None
        if first_at is None:
            return "no_media", still_open
        # Whole when it ran to the clip's length, or there was no length to
        # judge by. Anything shorter - a stop, the cap, a camera that went
        # quiet mid-clip - is partial, and is not kept as the recording.
        span = (grew_at or first_at) - first_at
        if why in ("clip", "ended") or not clip_seconds or span >= 0.9 * clip_seconds:
            return "ok", still_open
        return "partial", still_open

    async def _finish_and_keep(self, session: Any, finish: Any, keep_s: float) -> bool:
        """Whether the session is still open once its file is finished. The
        library closes it by itself a little after we would (``hold_s``)."""
        try:
            await finish(hold_s=keep_s + 5)
            return bool(session.can_play_next)
        except Exception:
            _LOGGER.debug("a playback session could not be kept", exc_info=True)
            return False

    async def _media_level(self, session: Any, ts_path: str) -> int:
        """A number that grows while the recording arrives.

        The SDES session counts packets; its file is written by ffmpeg in
        256 KB chunks, too coarse to tell a clip's end from a pause in the
        writes. A DTLS recording's raw H265 reaches no counted receiver, so
        there it is the file's size, written as it comes.
        """
        stats = getattr(session, "media_stats", None)
        if stats is not None:
            try:
                return int(stats().get("packets") or 0)
            except Exception:
                return 0

        def _size() -> int:
            try:
                return os.path.getsize(ts_path)
            except OSError:
                return 0

        return await self.hass.async_add_executor_job(_size)

    async def async_piggyback_sd_refresh(self) -> None:
        """List from a session somebody else opened, if the cache is old.

        Costs one AVIO round trip on a session that exists anyway. Deliberately
        cannot open one: that is the property the whole cost model rests on.

        It does, however, have to WAIT for one. Its caller runs the instant the
        keepalive returns, and the keepalive returns before the handshake it
        scheduled has produced anything - the session is assigned inside the
        background loop that follows, seconds later on DTLS and up to a minute
        later on a cold SDES camera. Listing at that instant asks with no
        session every single time, which is why this path never once refreshed
        a card until the wait below existed.

        Waiting is not polling. It reads a flag and sends nothing, so it cannot
        become the listing it is waiting to be able to do - re-asking for the
        listing instead would send a full listing the moment a session appeared,
        before staleness gets re-decided under the lock, which is the second
        listing ``only_if_stale`` exists to prevent.

        Staleness is decided twice, and the second time is the one that counts.
        The check here is a fast path that avoids the lock entirely; the check
        inside the lock is what stops a piggyback scheduled during a button
        press - which is every press, because the camera entity backgrounds one
        as soon as the keepalive starts - from listing the card a second time
        the moment the press finishes.
        """
        if self.sd_cache is not None and not self.sd_cache.is_stale(time.time()):
            return

        dc = self.device_client
        deadline = time.monotonic() + SD_SESSION_WAIT_S
        while not dc.has_live_session:
            if time.monotonic() >= deadline:
                _LOGGER.debug(
                    "No session to piggyback a listing of %s appeared", dc.device_id
                )
                return
            # A camera the cloud says is offline is not going to hand
            # anyone a session, so there is nothing left to wait for.
            if dc.cloud_reports_offline:
                _LOGGER.debug(
                    "Gave up waiting to piggyback a listing of %s: camera is offline",
                    dc.device_id,
                )
                return
            await asyncio.sleep(SD_SESSION_POLL_S)

        await self.async_list_sd_recordings(open_session=False, only_if_stale=True)

    def sd_ride_skip_reason(self) -> str | None:
        """Why a view's session is not used to list the card now; None to list.

        Read before a task is made and again right before the listing is
        sent, since the wait for the session in between is long.
        """
        if self._sd_ride_running:
            return "one is already waiting on this session"
        return self._sd_ride_not_due()

    def _sd_ride_not_due(self) -> str | None:
        if self.sd_playback_active or self._sd_waiting:
            # Playing, or queued to: the play stops the live session and its
            # own session carries only the play's commands.
            return "a card recording is being fetched"
        if self._sd_lock.locked():
            # Not queued behind it: whoever holds the lock is listing this
            # card, and the result is the one this would have fetched.
            return "another listing is running"
        if self.sd_cache is not None and not self.sd_cache.is_stale(time.time()):
            return "the list is recent"
        sent_at = self._sd_ride_sent_at
        if sent_at is not None and time.monotonic() - sent_at < SD_RIDE_MIN_INTERVAL_S:
            return "one was sent less than %d s ago" % SD_RIDE_MIN_INTERVAL_S
        return None

    async def async_ride_sd_listing(self) -> bool:
        """List the card over the session a view opened; True if the list was
        replaced. The CONF_SD_LIST_ON_VIEW option, battery cameras.

        The camera entity calls this each time a view is served. It opens
        nothing and wakes nothing: it waits for the session that view asked
        for, reading two flags, and lists through it once - the same call the
        refresh button makes when a stream is already running
        (async_list_sd_recordings without ``open_session``). It gives up as
        soon as the keepalive has ended, and it holds nothing the library
        counts as a viewer, so the session ends when the viewer leaves whether
        or not a listing is in flight; a listing cut off that way is dropped
        (``keep_on_failure``).

        No more than one per camera at a time, and no more often than
        SD_RIDE_MIN_INTERVAL_S (see sd_ride_skip_reason for everything that
        skips it).
        """
        if self.sd_ride_skip_reason() is not None:
            return False
        dc = self.device_client
        self._sd_ride_running = True
        try:
            if not await self._async_view_session_is_up():
                return False
            await asyncio.sleep(SD_RIDE_SETTLE_S)
            if not dc.has_live_session:
                return False
            why = self._sd_ride_not_due()
            if why is not None:
                _LOGGER.debug(
                    "Not listing %s over the view's session: %s", dc.device_id, why
                )
                return False
            # The rate limit counts listings that reached the camera. The
            # call below can still end without sending one (a playback took
            # the slot, another listing got in first, the session went, the
            # library raised), and a view that cost the camera nothing must
            # not hold off the next one.
            self._sd_listing_asked_at = None
            try:
                return await self.async_list_sd_recordings(
                    only_if_stale=True, keep_on_failure=True
                )
            finally:
                if self._sd_listing_asked_at is not None:
                    self._sd_ride_sent_at = self._sd_listing_asked_at
        finally:
            self._sd_ride_running = False

    async def async_delete_sd_recording(self, record: Any) -> bool | None:
        """Delete one recording off the card and forget it in the list held.

        The library's answer is passed on: True deleted, False the camera
        refused, None there was no session to ask through.

        Under the listing's lock, for two reasons. A delete sent while a
        listing is in flight would cross it on the one channel. And the list
        that loses the recording has to be the one held once the camera has
        answered: a listing that finished during the delete replaced
        ``sd_cache``, and removing the recording from the object read before
        the await would leave it in the list that is shown.
        """
        key = sd_record_key(record)
        await self.async_let_go_of_sd_session()
        async with self._sd_lock:
            result = await self.device_client.async_delete_sd_recordings([record])
            if not result:
                return result
            # Forget it locally; the next listing is the camera's word.
            cache = self.sd_cache
            if cache is not None:
                cache.records = [r for r in cache.records if sd_record_key(r) != key]
                cache.thumbnails.pop(key, None)
            return True

    def add_motion_listener(
        self, cb: Callable[[dict[str, Any]], None]
    ) -> Callable[[], None]:
        """Register a callback fired for each new motion/person cloud event.

        Returns a function that removes the listener.
        """
        self._motion_listeners.append(cb)

        def _remove() -> None:
            if cb in self._motion_listeners:
                self._motion_listeners.remove(cb)

        return _remove

    @callback
    def _handle_motion_event(self, event: dict[str, Any]) -> None:
        # Isolate listeners: one raising callback must not drop the event for the
        # others (event entity + occupancy sensor both subscribe) or propagate
        # into the library's motion-poll task.
        #
        # The camera recorded this, so it has been awake (the weak Wi-Fi
        # issue's reading of a battery camera's signal waits for that).
        self._wifi_awake_seen = True
        for cb in list(self._motion_listeners):
            try:
                cb(event)
            except Exception:
                _LOGGER.exception("Aidot motion listener raised")

    @property
    def camera_info(self) -> CameraDeviceInformation:
        """Return camera-specific device information."""
        return camera_info_of(self.device_client)

    @property
    def camera_data(self) -> CameraStatusData | None:
        """Return camera-specific status data, or None if not yet fetched."""
        return cast(CameraStatusData, self.data) if self.data else None

    async def _async_setup(self) -> None:
        # Camera devices don't push status via TCP - skip set_status_fresh_cb.
        # Streaming is lazy for all models: the camera entity's stream_source()
        # starts the HTTP-listen serve (go2rtc pulls it) only when a viewer
        # connects, so we don't hold a WebRTC session / decode open 24/7 (Pi
        # friendly). Here we only start cloud motion-event polling.
        await self.device_client.async_start_motion_polling(self._handle_motion_event)
        # A standard camera whose certificate no longer matches its learned
        # pin is refused; say so in Settings with a way to trust the new one.
        self._start_pin_issue_watch()
        # A camera that keeps refusing its stream as busy looks broken; say
        # in Settings that something else is watching it.
        self._start_busy_issue_watch()
        # A camera removed from the account is announced over MQTT
        # (devUnbindNotif); the app acts on it at once. Without this it
        # lingers until the manager's next device-list refresh.
        try:
            await self.device_client.async_watch_unbind(self._on_device_unbound)
        except Exception:
            _LOGGER.debug("unbind watch unavailable", exc_info=True)
        # An event notice on the account's topics makes the motion poll run
        # now instead of at its next interval.
        try:
            await self.device_client.async_watch_events(
                self.device_client.poke_motion_poll
            )
        except Exception:
            _LOGGER.debug("event watch unavailable", exc_info=True)
        # What the camera reports by itself (a setting changed in the app, the
        # siren ending) shows at once instead of with the next poll.
        try:
            await self.device_client.async_watch_attributes(self.async_update_listeners)
        except Exception:
            _LOGGER.debug("attribute watch unavailable", exc_info=True)

    def _start_pin_issue_watch(self) -> None:
        """Follow stream health for the DTLS certificate issue (pin_issue.py).

        Replaces a watch an earlier setup started. Never fails setup: without
        the watch a refused certificate still shows in the stream status
        sensor, just not in Settings.
        """
        self.stop_pin_issue_watch()
        try:
            dc = self.device_client
            entry = getattr(self, "config_entry", None)
            self._pin_issue_unsub = pin_issue.watch(
                self.hass,
                dc,
                dev_id=str(dc.device_id),
                name=device_name(dc),
                entry_id=str(getattr(entry, "entry_id", "") or ""),
            )
        except Exception:
            _LOGGER.debug("DTLS certificate issue watch unavailable", exc_info=True)

    def stop_pin_issue_watch(self) -> None:
        """Stop following stream health for the certificate issue (unload)."""
        unsub, self._pin_issue_unsub = self._pin_issue_unsub, None
        if unsub is not None:
            unsub()

    def _start_busy_issue_watch(self) -> None:
        """Follow stream health for the busy camera issue (busy_issue.py).

        Replaces a watch an earlier setup started. Never fails setup: without
        the watch a busy camera still shows in the stream status sensor, just
        not in Settings.
        """
        self.stop_busy_issue_watch()
        try:
            dc = self.device_client
            self._busy_issue_watch = busy_issue.watch(
                self.hass, dc, dev_id=str(dc.device_id), name=device_name(dc)
            )
        except Exception:
            _LOGGER.debug("busy camera issue watch unavailable", exc_info=True)

    def stop_busy_issue_watch(self) -> None:
        """Stop following stream health for the busy camera issue (unload)."""
        watch, self._busy_issue_watch = self._busy_issue_watch, None
        if watch is not None:
            watch.stop()

    def _note_busy_issue(self) -> None:
        """Let the busy camera issue see this poll's status.

        Stream health listeners are not told of a power switch or an offline
        report that arrives in a status update, and a camera that is off or
        offline must not keep the issue. Best-effort: an issue must never
        fail a refresh.
        """
        try:
            watch = self._busy_issue_watch
            if watch is not None:
                watch.changed()
        except Exception:
            _LOGGER.debug("could not update the busy camera state", exc_info=True)

    def _note_battery_issues(self) -> None:
        """Let the battery notices see this poll's status (battery_issue.py).

        Best-effort: an issue must never fail a refresh.
        """
        dc = self.device_client
        if not getattr(dc, "is_battery_camera", False):
            return
        try:
            if self._battery_issues is None:
                self._battery_issues = battery_issue.BatteryIssueWatch(
                    self.hass, str(dc.device_id), device_name(dc)
                )
            self._battery_issues.note(dc.status)
        except Exception:
            _LOGGER.debug("could not update the battery notices", exc_info=True)

    def _on_device_unbound(self) -> None:
        """The cloud says this camera left the account: re-sync the device
        list now, which removes it (see _sync_camera_coordinators)."""
        _LOGGER.info(
            "%s: removed from the account - refreshing the device list",
            self.device_client.device_id,
        )
        self.hass.async_create_task(self._manager.async_request_refresh())

    async def _async_sd_thumbnails(
        self,
        dc: Any,
        records: list[Any],
        *,
        held: Container[str] = (),
        cap: int = SD_THUMBNAIL_CAP_SHORT,
    ) -> dict[str, bytes]:
        """Pictures for the newest ``cap`` card recordings but those ``held``
        (sd_record_key), over the session the listing just used; empty when the
        library cannot (an older library) or the camera gives none."""
        fetch = getattr(dc, "async_get_sd_thumbnails", None)
        if fetch is None or not records:
            return {}
        if self.sd_playback_active:
            # A playback started during the listing; its traffic owns the
            # channel now (checked again here, after the listing's awaits).
            return {}
        newest = sorted(records, key=sd_record_stamp)[-cap:]
        records = [r for r in newest if sd_record_key(r) not in held]
        if not records:
            return {}
        try:
            # Bounded: a camera with no pictures answers nothing, and a
            # listing must not hold its lock for the full silence timeout.
            pictures = await fetch(
                records,
                timeout=SD_THUMBNAIL_TIMEOUT_S,
                more_timeout=SD_THUMBNAIL_MORE_TIMEOUT_S,
            )
        except Exception as exc:
            _LOGGER.debug("card thumbnails unavailable for %s: %s", dc.device_id, exc)
            return {}
        return {sd_record_key(r): data for r, data in pictures.items()}

    async def _async_fetch_device(self) -> dict[str, Any] | None:
        """This camera's cloud device record, signing in again once if needed
        (_async_signed_in), as the account refresh does: a refused token is
        not a missed poll that makes the camera unavailable, and not yet a
        reason to ask the user to sign in.
        """
        dev_id = self.device_client.device_id
        return await _async_signed_in(
            lambda: self._manager.async_get_camera_device(dev_id),
            lambda: self._manager.client.async_ensure_token(),
        )

    async def _async_update_data(self) -> "DeviceStatusData":
        # Refresh sensors + control-entity states from the cloud device payload
        # (battery, SD-card, occupancy, motion/night-vision, ...).  This is the
        # reliable source the official app reads. What the camera reports by
        # itself in between comes through the attribute watch (_async_setup).
        #
        # A refresh that keeps failing has to surface. This used to swallow
        # everything and hand back the last known status, which meant
        # last_update_success could never go False: through a cloud outage every
        # sensor and the occupancy binary_sensor kept serving frozen values and
        # stayed green, with nothing anywhere saying otherwise.
        #
        # It is deliberately not a hair trigger. These cameras sit behind a
        # cloud that blips, and dropping the whole fleet on one failed request
        # would be worse than a slightly stale battery reading, so it takes
        # CONSECUTIVE_FAILURES_BEFORE_UNAVAILABLE in a row and any success
        # resets the count.
        try:
            device = await self._async_fetch_device()
        except ConfigEntryAuthFailed:
            raise
        except Exception as exc:
            return self._refresh_failed(f"{exc}")

        # A falsy device is a failure too. It used to fall through to the same
        # "return the old status" line and freeze just as silently as a raise.
        if not device:
            return self._refresh_failed("the cloud returned no device record")

        self.device_client.update_status_from_device(device)
        self._consecutive_failures = 0
        self._schedule_camera_extras()
        self._note_wifi_reading()
        self._note_busy_issue()
        self._note_battery_issues()
        return self.device_client.status

    def _wifi_reading_is_new(self, rssi: Any, now: float) -> bool:
        """Whether this poll's signal value is a reading not counted before.

        The cloud's device record carries the signal as a bare number, with
        no time of measurement and no sequence, so a refresh cannot tell a
        value the camera has just reported from the one it reported an hour
        ago. Counting every refresh would let a forced refresh, or a camera
        that reported once and went quiet, fill the "weak for a whole
        window" rule from one measurement. Two rules stand in for the
        missing timestamp:

        - counted readings are at least WIFI_ISSUE_RSSI_MIN_SPACING_S apart,
          so refreshes closer together than the regular poll are one reading;
        - a battery camera reports only while it is awake, so its value
          counts only when it differs from the last one counted (it did
          report) or the camera is known to have been awake since: a session
          of ours is up, a view was opened, or it recorded an event.

        A mains camera is connected all the time and its value is taken as
        current. An offline or switched-off camera never gets here (see
        _note_wifi_reading).
        """
        counted_at = self._wifi_counted_at
        if counted_at is not None and now - counted_at < WIFI_ISSUE_RSSI_MIN_SPACING_S:
            return False
        dc = self.device_client
        if not getattr(dc, "is_battery_camera", False):
            return True
        return (
            counted_at is None
            or rssi != self._wifi_counted_rssi
            or self._wifi_awake_seen
            or bool(getattr(dc, "has_live_session", False))
        )

    def _note_wifi_reading(self) -> None:
        """Feed this poll's signal reading to the weak Wi-Fi issue.

        Best-effort: an issue must never fail a refresh.
        """
        try:
            dc = self.device_client
            status = dc.status
            tracker = self._weak_wifi
            now = time.monotonic()
            if not wifi_issue.camera_is_up(dc, status):
                tracker.note_unavailable()
                # What it reports once it is back is a new reading.
                self._wifi_counted_at = None
            else:
                rssi = getattr(status, "wifi_rssi", None)
                if self._wifi_reading_is_new(rssi, now):
                    tracker.note_rssi(rssi, now)
                    self._wifi_counted_at = now
                    self._wifi_counted_rssi = rssi
                    self._wifi_awake_seen = False
            self._publish_wifi_issue()
        except Exception:
            _LOGGER.debug("could not update the weak Wi-Fi state", exc_info=True)

    def note_stream_open(self, elapsed_s: float, attached: bool) -> None:
        """A cold view waited ``elapsed_s`` for the camera's publisher, which
        came (``attached``) or did not. Called by the camera entity; feeds the
        weak Wi-Fi issue. Best-effort: never raises into a view.
        """
        try:
            if attached:
                # It streamed, so it was awake (see _wifi_reading_is_new).
                self._wifi_awake_seen = True
            stalled = wifi_issue.open_outcome(elapsed_s, attached)
            if stalled is None:
                return
            self._weak_wifi.note_open(stalled, time.monotonic())
            self._publish_wifi_issue()
        except Exception:
            _LOGGER.debug("could not note the stream open", exc_info=True)

    def _publish_wifi_issue(self) -> None:
        """Raise, refresh or clear the weak Wi-Fi issue from the tracker."""
        tracker = self._weak_wifi
        now_raised = tracker.evaluate(time.monotonic())
        was = self._weak_wifi_shown
        stalled = tracker.stalled_opens()
        shown = (tracker.last_rssi, stalled) if now_raised else None
        if shown == was:
            return
        self._weak_wifi_shown = shown
        dc = self.device_client
        dev_id = dc.device_id
        if now_raised != (was is not None):
            _LOGGER.info(
                "%s: weak Wi-Fi repair issue %s (signal %s dBm, %d stalled views)",
                dev_id,
                "raised" if now_raised else "cleared",
                tracker.last_rssi,
                stalled,
            )
        wifi_issue.note_weak_wifi(
            self.hass,
            dev_id,
            name=device_name(dc, dev_id),
            rssi=tracker.last_rssi,
            stalled_opens=stalled,
            raise_it=now_raised,
        )

    #: The extras are fetched one at a time, round-robin, so a poll never
    #: waits on more than one request. The order is the order a fresh start
    #: fills them in, so it is by how much hangs on the answer:
    #: "detect" gates the detection switches and the per-kind "detected"
    #: binary sensors, so it is asked first. Moving a key costs
    #: nothing: the number of requests is the same in any order.
    _EXTRAS_GETTERS: ClassVar[dict[str, str]] = {
        "detect": "async_get_detection_types",
        "sound": "async_get_sound_detection",
        "wifi": "async_get_wifi_info",
        "sd": "async_get_sd_card_info",
        "alarm": "async_get_auto_alarm",
    }
    _EXTRAS_KEYS = tuple(_EXTRAS_GETTERS)
    #: Whether the first ask after a start has had its one second chance.
    _extras_cold_retried: bool = False

    def _schedule_camera_extras(self) -> None:
        """Never let scheduling break the poll (see _schedule_camera_extras_inner)."""
        try:
            self._schedule_camera_extras_inner()
        except Exception:
            _LOGGER.debug(
                "scheduling camera extras failed for %s",
                getattr(self.device_client, "device_id", "?"),
                exc_info=True,
            )

    def _schedule_camera_extras_inner(self) -> None:
        """Kick off an extras fetch WITHOUT blocking the poll.

        The first version awaited three MQTT round trips inline. Each has an
        8 s timeout, so a single poll could sit for 24 s per camera on the
        critical path -- and in practice it never completed at all: the fetch
        was entered on every mains camera and no result was ever recorded.

        So it runs as a background task now, one action per cycle, with a hard
        timeout. A fetch that hangs can no longer stall the coordinator, and a
        hang is visible as a timeout rather than as silence.
        """
        dev = self.device_client.device_id
        if self.device_client.is_battery_camera:
            _LOGGER.debug("extras[%s]: skipped, battery camera", dev)
            return  # asleep; do not wake it
        if self._extras_inflight:
            _LOGGER.debug("extras[%s]: skipped, one already in flight", dev)
            return
        now = time.monotonic()
        if now < self._extras_due:
            _LOGGER.debug(
                "extras[%s]: skipped, not due for %.0fs",
                dev,
                self._extras_due - now,
            )
            return
        hass = getattr(self, "hass", None)
        if hass is None:
            _LOGGER.debug("extras[%s]: skipped, no hass", dev)
            return
        # Only claim the slot once we are certain we can act on it. Setting the
        # due time before the hass check would silently skip the next 30 min on
        # a coordinator that could never schedule in the first place.
        # One action is fetched per window, so on the slow cadence alone a fresh
        # start would take two and a half hours to show a full set. Until every
        # key has been asked for, make the next poll due immediately instead.
        #
        # The first set does not wait for the polls (5 minutes apart, so five
        # keys took about 25 minutes after every restart): the task started
        # here goes on to the next key by itself, EXTRAS_FILL_SECONDS later,
        # until each has been asked for.
        # A key counts as covered once it has been ASKED FOR, not once it has a
        # value: a camera that answers None to one action stores nothing, and
        # counting stored values left it at the fill rate forever - six times the
        # intended request rate, permanently, on the models least able to serve it.
        due_in = (
            EXTRAS_REFRESH_SECONDS if self._extras_covered() else EXTRAS_FILL_SECONDS
        )
        self._extras_due = now + due_in
        _LOGGER.debug("extras[%s]: scheduling a fetch (next in %ds)", dev, due_in)
        # Claim the slot BEFORE creating the task, and never write the guard
        # afterwards. `async_create_background_task` eager-starts the coroutine,
        # so a fetch that returns without suspending -- an older wheel with no
        # such getter, no live session -- runs its whole body, and its `finally`,
        # inside the call below. Guarding on the task handle instead meant that
        # `finally` cleared the slot first and the finished Task was assigned
        # back over it, leaving a permanent "one already in flight" that no
        # later poll could clear.
        self._extras_inflight = True
        try:
            task = hass.async_create_background_task(
                self._async_fetch_one_extra_task(), name=f"aidot_extras_{id(self)}"
            )
        except Exception:
            self._extras_inflight = False
            raise
        # Only a still-running task is worth a handle; a finished one is not.
        self._extras_task = None if task.done() else task

    def extras_ride_is_due(self) -> bool:
        """Whether the next view of a battery camera should fetch the extras."""
        return (
            self.device_client.is_battery_camera
            and not self._extras_inflight
            and time.monotonic() >= self._extras_due
        )

    async def async_ride_extras(self) -> None:
        """Ask a battery camera for its extras while a view has it awake.

        The camera entity calls this each time a view is served. Like the
        listing that rides one (async_ride_sd_listing) it opens and wakes
        nothing: it waits for the session that view asked for, asks once for
        each, and stops when the session is gone. What was not answered stays
        as it was, and is asked for again by the next view.
        """
        if not self.extras_ride_is_due():
            return
        self._extras_inflight = True
        try:
            if not await self._async_view_session_is_up():
                return
            await asyncio.sleep(SD_RIDE_SETTLE_S)
            for key in self._EXTRAS_KEYS:
                if not self.device_client.has_live_session:
                    return
                await self._async_fetch_one_extra(key)
            if all(key in self.camera_extras for key in self._EXTRAS_KEYS):
                self._extras_due = time.monotonic() + EXTRAS_REFRESH_SECONDS
            else:
                self._extras_due = time.monotonic() + SD_RIDE_MIN_INTERVAL_S
        finally:
            self._extras_inflight = False

    async def _async_view_session_is_up(self) -> bool:
        """Wait for the session a view has asked for. False when none came of
        it: this never asks for one."""
        dc = self.device_client
        deadline = time.monotonic() + SD_SESSION_WAIT_S
        while not dc.has_live_session:
            # The view was closed, or its open failed, before a session came
            # of it: nothing is on its way.
            if dc.stream_rtsp_url is None or dc.cloud_reports_offline:
                return False
            if time.monotonic() >= deadline:
                _LOGGER.debug("No session of a view of %s appeared", dc.device_id)
                return False
            await asyncio.sleep(SD_SESSION_POLL_S)
        return True

    def _extras_state(self) -> tuple[dict[str, Any], set[str]]:
        """``camera_extras`` and ``_extras_tried``, made first where missing.

        The one place that makes them outside __init__ (tests build
        coordinators with __new__): a mutable must not be shared through a
        class-level default.
        """
        if not isinstance(getattr(self, "camera_extras", None), dict):
            self.camera_extras = {}
        if not isinstance(getattr(self, "_extras_tried", None), set):
            self._extras_tried = set()
        return self.camera_extras, self._extras_tried

    def _extras_covered(self) -> bool:
        """Whether every key has been asked for since the start."""
        extras, tried = self._extras_state()
        return len(tried | set(extras)) >= len(self._EXTRAS_KEYS)

    def cancel_camera_extras(self) -> None:
        """Stop an in-flight extras fetch. Called on config-entry unload.

        ``hass.async_create_background_task`` is only auto-cancelled at Home
        Assistant shutdown, so on a reload -- options change, reauth, a HACS
        update -- a fetch inside its 25 s wait kept running against a torn-down
        coordinator, held it and its device client alive past unload, and then
        wrote to ``camera_extras`` and notified listeners on a dead object.
        """
        task = self._extras_task
        if task is not None and not task.done():
            task.cancel()
        self._extras_task = None
        self._extras_inflight = False

    async def _async_fetch_one_extra_task(self) -> None:
        """Scheduler entry point: owns the in-flight slot.

        The slot is released here and not inside the fetch itself, because
        ``async_refresh_camera_extras`` awaits the fetch inline -- releasing it
        there would hand the next poll a free slot while a background fetch was
        still running.

        After a start it asks for the rest of the set too, one key at a time
        with a pause between, and once more for each that got no answer: the
        first minutes are when an answer is most easily lost, and the slow
        cadence comes round to a key only after hours."""
        try:
            filling = not self._extras_covered()
            await self._async_fetch_one_extra()
            if not filling:
                return
            while not self._extras_covered():
                await asyncio.sleep(EXTRAS_FILL_SECONDS)
                await self._async_fetch_one_extra()
            for key in self._EXTRAS_KEYS:
                if key not in self.camera_extras:
                    await asyncio.sleep(EXTRAS_FILL_SECONDS)
                    await self._async_fetch_one_extra(key)
            self._extras_due = time.monotonic() + EXTRAS_REFRESH_SECONDS
        finally:
            self._extras_inflight = False
            self._extras_task = None

    async def _async_fetch_one_extra(self, key: str | None = None) -> None:
        """Fetch one extra, then let entities know.

        With no key, takes the next in the rotation and advances it. With a key,
        fetches just that one and leaves the rotation alone, so a write can read
        back what it changed without disturbing the background cadence.
        """
        extras, tried = self._extras_state()
        idx = None
        if key is None:
            idx = self._extras_index % len(self._EXTRAS_KEYS)
            self._extras_index = idx + 1
            key = self._EXTRAS_KEYS[idx]
        # Record the attempt, not just the result. A camera that answers None to
        # one action would otherwise never complete the set, so the cadence would
        # stay at the fill rate forever on exactly the models that cannot serve it.
        tried.add(key)
        value = await self._async_ask_extra(key)
        if value is None:
            # Unknown, not empty. Leave any previous value in place -- one
            # unanswered request must not blank an entity that was reading.
            if idx is not None and not extras and not self._extras_cold_retried:
                # The very first ask after a start goes out while the camera's
                # connection is still being opened, and is the one most likely
                # to be lost. Its key would otherwise wait a whole rotation, so
                # ask for it once more on the next poll. Once only: a camera
                # that cannot answer must not hold the rotation back.
                self._extras_cold_retried = True
                self._extras_index = idx
                tried.discard(key)
            return
        first = key not in self.camera_extras
        self.camera_extras[key] = value
        if first:
            _LOGGER.info(
                "camera %s reported %s details", self.device_client.device_id, key
            )
        # Entities for these are created lazily when the value first
        # appears, so the platforms have to be told. Guarded because this
        # also runs against a coordinator built without the base class's
        # listener machinery.
        notify = getattr(self, "async_update_listeners", None)
        if notify is not None:
            # Deliberately NOT wrapped in try/except AttributeError: that also
            # caught anything the listener callbacks raised, so a platform whose
            # entity-creation hook hit an unexpected shape failed silently and
            # the entities were simply never created.
            notify()

    async def _async_ask_extra(self, key: str) -> Any:
        """One extra's value from the camera, None when it gave none."""
        getter = getattr(self.device_client, self._EXTRAS_GETTERS[key])
        try:
            return await asyncio.wait_for(getter(), timeout=25)
        except TimeoutError:
            _LOGGER.debug(
                "camera extras (%s) timed out for %s", key, self.device_client.device_id
            )
        except Exception as exc:
            _LOGGER.debug(
                "camera extras (%s) failed for %s: %s",
                key,
                self.device_client.device_id,
                exc,
            )
        return None

    async def async_refresh_camera_extras(self, *, only: str | None = None) -> None:
        """Fetch extras now and wait for them. Used to read back after a write.

        ``only`` narrows it to a single key. A write changes one thing, and this
        runs inside the service call on a platform declaring
        ``PARALLEL_UPDATES = 1``: re-reading all three at 25 s each could block
        every other switch on the account for over a minute to confirm one flag.
        """
        self._extras_state()
        if only is not None:
            # After a write, which woke a battery camera.
            await self._async_fetch_one_extra(only)
            return
        if self.device_client.is_battery_camera:
            return
        for key in self._EXTRAS_KEYS:
            await self._async_fetch_one_extra(key)

    def _refresh_failed(self, reason: str) -> "DeviceStatusData":
        """Count a failed refresh, and give up once there have been enough."""
        self._consecutive_failures += 1
        if self._consecutive_failures >= CONSECUTIVE_FAILURES_BEFORE_UNAVAILABLE:
            raise UpdateFailed(
                f"camera {self.device_client.device_id} status refresh failed "
                f"{self._consecutive_failures} times in a row: {reason}"
            )
        _LOGGER.debug(
            "Camera status refresh failed for %s (%d/%d, will retry): %s",
            self.device_client.device_id,
            self._consecutive_failures,
            CONSECUTIVE_FAILURES_BEFORE_UNAVAILABLE,
            reason,
        )
        return self.device_client.status


def _no_op() -> None:
    """A step a test double or an older coordinator does not have."""


async def _async_stop_camera(dev_id: str, coord: Any) -> None:
    """Stop one camera's background work, in order.

    One camera failing to stop must not leave the others streaming or
    skip the client's own cleanup, so each step is guarded on its own: a
    failed motion-poll stop still stops that camera's stream.
    """
    client = coord.device_client
    steps: tuple[tuple[str, Callable[[], Any]], ...] = (
        ("cancel_camera_extras", lambda: coord.cancel_camera_extras()),
        *(
            (name, lambda name=name: getattr(coord, name, _no_op)())
            for name in _STOP_ISSUE_WATCHES
        ),
        ("async_stop_motion_polling", lambda: client.async_stop_motion_polling()),
        (
            "async_let_go_of_sd_session",
            lambda: coord.async_let_go_of_sd_session(rewarm=False),
        ),
        ("async_stop_streaming", lambda: client.async_stop_streaming()),
        *(
            (name, lambda name=name: getattr(client, name)())
            for name in _STOP_WATCH_METHODS
        ),
    )
    for name, step in steps:
        # The lookup happens inside the guard too: a client without one of
        # these must not keep the steps after it from running.
        try:
            result = step()
            if inspect.isawaitable(result):
                await result
        except Exception:  # logged; the rest still runs
            _LOGGER.warning(
                "camera %s: %s failed during unload", dev_id, name, exc_info=True
            )


async def async_stop_cameras(
    camera_coordinators: dict[str, Any], timeout: float | None = None
) -> tuple[int, int]:
    """Stop every camera's background work side by side.

    Each camera's steps keep their order (_async_stop_camera) and none waits
    for another camera's teardown. With a timeout, a camera still stopping
    when it runs out is cancelled and logged, so one hung camera cannot hold
    up the caller past it. Returns (cameras stopped, cameras there were).
    Never raises.
    """
    cameras = list(camera_coordinators.items())
    if not cameras:
        return 0, 0
    tasks = {
        asyncio.ensure_future(_async_stop_camera(dev_id, coord)): dev_id
        for dev_id, coord in cameras
    }
    done, pending = await asyncio.wait(tasks, timeout=timeout)
    for task in pending:
        # Not awaited: a stop that ignores its cancellation must not hold the
        # caller either. It finishes cancelling on its own.
        task.cancel()
        _LOGGER.warning(
            "camera %s: did not stop within %.0f s; left to finish on its own",
            tasks[task],
            timeout,
        )
    stopped = 0
    for task in done:
        exc = None if task.cancelled() else task.exception()
        if task.cancelled() or exc is not None:
            _LOGGER.warning(
                "camera %s: stop failed during unload", tasks[task], exc_info=exc
            )
        else:
            stopped += 1
    return stopped, len(cameras)


class AidotDeviceManagerCoordinator(_EntryTasks, DataUpdateCoordinator[None]):
    """Manage the full AiDot device list and spawn per-device coordinators."""

    config_entry: AidotConfigEntry
    #: The account hub's device registry id, stashed by setup (see
    #: entity.device_info_for); None until then.
    hub_device_id: str | None = None

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: AidotConfigEntry,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=UPDATE_DEVICE_LIST_INTERVAL,
        )
        # The entry's stream options go to this client, and through it to
        # each of its cameras: never the process environment, which a second
        # entry would overwrite (library_settings).
        # The DTLS pin store (dtls_pins.py) keeps each standard camera's
        # learned certificate pin across restarts; a library without
        # per-camera pinning gets no such keyword.
        self.client = AidotClient(
            session=async_get_clientsession(hass),
            token=dict(config_entry.data),
            stream_settings=library_settings.stream_settings(config_entry.options),
            **dtls_pins.client_kwargs(hass),
        )
        self.client.set_token_fresh_cb(self.token_fresh_cb)
        self.device_coordinators: dict[str, AidotDeviceUpdateCoordinator] = {}
        self.camera_coordinators: dict[str, AidotCameraUpdateCoordinator] = {}
        #: Device ids the account had at the last refresh (None until one).
        self.account_device_ids: set[str] | None = None
        # Short-TTL cache of the device list, so the per-camera attribute polls
        # (every 5 min, up to one per camera) share a single cloud fetch instead
        # of each re-pulling the whole list.
        self._dev_cache: dict[str, dict[str, Any]] = {}
        self._dev_cache_ts: float = 0.0
        self._dev_fetch_lock = asyncio.Lock()
        # Device ids a camera poll's list has already asked an account refresh
        # for (_note_new_devices), so a device that stays without a
        # coordinator (a light the owner disabled) asks only once.
        self._new_devices_asked: set[str] = set()
        # Opt-in LAN control. ``_lan_attempted`` is every devId the one-shot
        # subnet sweep has already considered (attached OR found ineligible/
        # offline); it gates re-sweeping so battery cameras - which never answer
        # unicast - don't retrigger a full /24 sweep on every device-list refresh.
        # ``_lan_attached`` is the subset that actually got a CameraLanClient.
        self._lan_attempted: set[str] = set()
        self._lan_attached: set[str] = set()
        self._lan_lock = asyncio.Lock()
        # Home Assistant's own enabled IPv4 networks, for the off-subnet repair
        # issue (lan_issue.py). Populated at setup; empty until then, which
        # lan_issue.address_is_off_subnet treats as "cannot tell" rather than
        # "off subnet" - no issue is ever raised on a guess.
        self.lan_networks: list[IPv4Network] = []
        self.unclaimed: list[dict[str, Any]] = []
        self._unclaimed_seen: set[Any] = set()

    async def _async_setup(self) -> None:
        self.lan_networks = await _ha_ipv4_networks(self.hass)
        try:
            await self.async_auto_login()
        except AidotUserOrPassIncorrect as error:
            raise ConfigEntryAuthFailed from error

    async def _async_update_data(self) -> None:
        data = await _async_signed_in(
            lambda: self.client.async_get_all_device(),
            lambda: self.client.async_ensure_token(),
        )

        all_devices = data[CONF_DEVICE_LIST]
        # What the account has, disabled devices included: the device-removal
        # hook (async_remove_config_entry_device) refuses anything in it.
        self.account_device_ids = {
            str(d[CONF_ID]) for d in all_devices if d.get(CONF_ID) is not None
        }

        current_lights = {d[CONF_ID]: d for d in all_devices if _is_light_device(d)}
        # Anything the cloud returned that became neither a camera nor a light is
        # reported once per refresh.  Without this the drop was silent, so a bulb
        # that is online in the app but missing in Home Assistant gave nothing to
        # go on.
        unclaimed = [
            d
            for d in all_devices
            if not _is_camera_device(d) and d[CONF_ID] not in current_lights
        ]
        self._note_unclaimed(unclaimed)
        self._sync_light_coordinators(current_lights)

        current_cameras = {d[CONF_ID]: d for d in all_devices if _is_camera_device(d)}
        self._sync_camera_coordinators(current_cameras)
        self._follow_firmware_updates(all_devices)

        # Refresh camera sensors / control-entity states from the just-fetched
        # cloud "properties" (battery, SD-card, occupancy, motion, night-vision,
        # ...) - the reliable source the app reads; cameras don't push these over
        # MQTT.  Also seeds the short-TTL cache the per-camera polls reuse.
        self._dev_cache = current_cameras
        self._dev_cache_ts = self.hass.loop.time()
        self._refresh_camera_attributes(current_cameras)
        # The camera polls find new devices on an account with a camera; on
        # one without, this refresh is the only thing that can.
        self.update_interval = (
            UPDATE_DEVICE_LIST_INTERVAL
            if self.camera_coordinators
            else UPDATE_DEVICE_LIST_INTERVAL_NO_CAMERAS
        )

    def _follow_firmware_updates(self, devices: list[dict[str, Any]]) -> None:
        """Write each device's current firmware version to the device registry.

        A camera's entities take sw_version from the library's device info
        (``firmware_version``) when they are made, but that info is parsed once,
        so a later over-the-air update is followed here: onto the camera's info,
        for diagnostics, and into the registry. A bulb's info has no such field,
        so the registry is its only record.
        """
        dev_reg = dr.async_get(self.hass)
        entry_id = getattr(getattr(self, "config_entry", None), "entry_id", None)
        for d in devices:
            dev_id = d.get(CONF_ID)
            version = d.get("firmwareVersion")
            if not dev_id or not isinstance(version, str) or not version.strip():
                continue
            version = version.strip()
            if (cam := self.camera_coordinators.get(dev_id)) is not None:
                camera_info_of(cam.device_client).firmware_version = version
            device = _registry_device(dev_reg, entry_id, dev_id)
            if device is not None and device.sw_version != version:
                dev_reg.async_update_device(device.id, sw_version=version)

    def _note_unclaimed(self, unclaimed: list[dict[str, Any]]) -> None:
        """Keep the diagnostics list current; say so in the log only when the set changes."""
        self.unclaimed = _summarise_unclaimed(unclaimed)
        had_unclaimed = bool(self._unclaimed_seen)
        if not _unclaimed_changed(self._unclaimed_seen, unclaimed):
            return
        if not unclaimed:
            if had_unclaimed:
                _LOGGER.info("all cloud devices are now claimed")
            return
        _LOGGER.info(
            "%d cloud device(s) are neither camera nor light and have no "
            "entities: %s (listed under Diagnostics)",
            len(unclaimed),
            ", ".join(
                f"{d.get(CONF_MODEL_ID) or '?'}"
                f"(type={d.get(_CONF_TYPE)},"
                f"aesKey={'ok' if _has_usable_aes_key(d) else 'missing'})"
                for d in unclaimed
            ),
        )

    def _refresh_camera_attributes(
        self, current_cameras: dict[str, dict[str, Any]]
    ) -> None:
        """Push fresh cloud attributes onto each camera, and stop any stream whose
        camera has just gone offline."""
        for dev_id, device in current_cameras.items():
            coord = self.camera_coordinators.get(dev_id)
            if coord is None:
                continue
            dc = coord.device_client
            was_online = bool(dc.status.online)
            dc.update_status_from_device(device)
            now_online = bool(dc.status.online)
            # A camera that has gone offline must stop streaming. Nothing else
            # does this: the entities simply go unavailable, which is presentation
            # only, while the keepalive stays latched on - a renew POST every 20s
            # and an HTTP wake every 10 minutes at a camera nobody can view. Seen
            # live on a battery camera already down to 5%.
            # There is no public "is streaming" flag; diagnostics uses
            # stream_rtsp_url, which is None unless a serve is up, and the
            # underlying latch covers the window before the URL is assigned.
            streaming = dc.stream_rtsp_url is not None or bool(
                dc._streaming_active  # pyright: ignore[reportPrivateUsage]  # no public flag
            )
            if was_online and not now_online and streaming:
                _LOGGER.info(
                    "Camera %s went offline while streaming; stopping the stream",
                    dev_id,
                )
                self.config_entry.async_create_background_task(
                    self.hass,
                    dc.async_stop_streaming(),
                    name=f"aidot-stop-offline-{dev_id}",
                )

    async def async_get_camera_device(self, device_id: str) -> dict[str, Any] | None:
        """Return a camera's current cloud device dict (60s-cached list fetch).

        Shared by the per-camera coordinators so they don't each re-pull the
        full device list every 5 minutes.
        """
        now = self.hass.loop.time()
        fetched: list[dict[str, Any]] | None = None
        async with self._dev_fetch_lock:
            if not self._dev_cache or (now - self._dev_cache_ts) > 60:
                data = await self.client.async_get_all_device()
                devices: list[dict[str, Any]] = data[CONF_DEVICE_LIST]
                self._dev_cache = {
                    d[CONF_ID]: d for d in devices if _is_camera_device(d)
                }
                fetched = devices
                self._dev_cache_ts = now
        if fetched is not None:
            self._note_new_devices(fetched)
        return self._dev_cache.get(device_id)

    def _note_new_devices(self, devices: list[dict[str, Any]]) -> None:
        """Refresh the account now if a camera poll's list has a new device.

        The list a camera poll fetches is the account's full list, so a
        camera or light in it with no coordinator yet was added to the account
        since the last account refresh. Refreshing now brings it in within
        about 5 minutes rather than up to 6 hours, and costs one more list
        fetch only when there is something new. Each new id asks once: a
        device that stays without a coordinator on purpose (a light the owner
        disabled) must not refresh the account on every poll. An id is
        forgotten once it leaves the list, so one removed and added back asks
        again. Best-effort: never fails the camera poll.
        """
        try:
            ids = {
                d[CONF_ID]
                for d in devices
                if d.get(CONF_ID) and (_is_camera_device(d) or _is_light_device(d))
            }
            self._new_devices_asked &= ids
            new = (
                ids
                - set(self.camera_coordinators)
                - set(self.device_coordinators)
                - self._new_devices_asked
            )
            if not new:
                return
            self._new_devices_asked |= new
            _LOGGER.info(
                "%d new device(s) in the AiDot account; refreshing the device list",
                len(new),
            )
            self.spawn_entry_task(self.async_request_refresh(), "aidot-new-devices")
        except Exception:
            _LOGGER.debug("could not check the list for new devices", exc_info=True)

    def _sync_light_coordinators(self, current: dict[str, dict[str, Any]]) -> None:
        self._sync_coordinators(self.device_coordinators, current, is_camera=False)
        # Carry the cloud's reachability flag onto non-camera clients.  Upstream's
        # device client only sets ``status.online`` after a successful LAN login,
        # so a bulb that is powered and reachable through the cloud - but whose
        # LAN control port has not been reached (not yet discovered, different
        # VLAN, sleeping) - would otherwise stay unavailable in Home Assistant
        # forever.  The camera path gets the same flag via
        # ``update_status_from_device``.
        for dev_id, device in current.items():
            coord = self.device_coordinators.get(dev_id)
            if coord is None:
                continue
            online = device.get("online")
            if online is None:
                continue
            status = coord.device_client.status
            if status.online != bool(online):
                status.online = bool(online)
                coord.async_set_updated_data(status)

    def _sync_camera_coordinators(self, current: dict[str, dict[str, Any]]) -> None:
        self._sync_coordinators(
            cast(dict[str, AidotDeviceUpdateCoordinator], self.camera_coordinators),
            current,
            is_camera=True,
        )
        # Size the library's concurrent-serve cap to the fleet. Its default of 3
        # is a host-protection guard, and a camera holds its slot for the life of
        # its serve - so on an account with more cameras than the cap, the extras
        # do not merely queue, they never stream at all and nothing reports why.
        # Confirmed on a 4-camera fleet: the library logged "waiting for a stream
        # slot (cap reached)" for the fourth every time, and that was exactly the
        # camera that would not play here. AIDOT_MAX_CONCURRENT_STREAMS still
        # wins, so an operator who capped a small host keeps their cap.
        if current:
            try:
                configure_stream_limits(len(current))
            except Exception:  # never let a tuning call break a refresh
                _LOGGER.debug("could not size the stream cap", exc_info=True)
        # Opt-in: attach LAN control to eligible cameras not yet attached.
        if self.config_entry.options.get(
            CONF_ENABLE_LOCAL_CONTROL, DEFAULT_ENABLE_LOCAL_CONTROL
        ) and (set(current) - self._lan_attempted):
            self.spawn_entry_task(
                self._async_attach_local_control(dict(current)),
                "aidot-lan-attach",
            )

    async def _async_attach_local_control(
        self, current: dict[str, dict[str, Any]]
    ) -> None:
        """Resolve camera LAN IPs (one unicast sweep) and attach a CameraLanClient
        to each eligible mains-powered camera so its attribute writes go local-first.

        Idempotent and one-shot per camera: a camera is attached at most once.
        Battery cameras don't answer unicast discovery and are skipped naturally.
        """
        pending = [d for d in current if d not in self._lan_attempted]
        if not pending:
            return
        async with self._lan_lock:
            pending = [d for d in pending if d not in self._lan_attempted]
            if not pending:
                return
            try:
                ip_map = await discover_subnet()
            except Exception as exc:
                # Discovery itself failed (transient network error): leave these
                # cameras un-attempted so the next refresh retries the sweep.
                _LOGGER.debug("Aidot local control: subnet sweep failed: %s", exc)
                return
            # The sweep ran: mark every camera considered this pass so an
            # ineligible/offline one never retriggers another full sweep.
            self._lan_attempted.update(pending)
            for dev_id in pending:
                coord = self.camera_coordinators.get(dev_id)
                ip = ip_map.get(dev_id)
                if coord is None or ip is None:
                    continue  # camera not on this subnet / didn't answer unicast
                device = current.get(dev_id) or {}
                try:
                    lan = CameraLanClient(device, self.client.login_info, ip=ip)
                    if not await lan.async_resolve():
                        continue  # doesn't advertise local control
                    attrs = await lan.async_get_attributes()
                    if not CameraLanClient.is_mains_powered(attrs):
                        continue  # never hold/poll battery models
                    coord.device_client.attach_lan_client(lan)
                    self._lan_attached.add(dev_id)
                    _LOGGER.info(
                        "Aidot local control: attached for %s at %s", dev_id, ip
                    )
                except CameraLanError as exc:
                    _LOGGER.debug(
                        "Aidot local control: %s not eligible (%s)", dev_id, exc
                    )
                except Exception as exc:
                    _LOGGER.debug(
                        "Aidot local control: attach failed for %s: %s", dev_id, exc
                    )

    def _sync_coordinators(
        self,
        coord_dict: dict[str, AidotDeviceUpdateCoordinator],
        current: dict[str, dict[str, Any]],
        *,
        is_camera: bool,
    ) -> None:
        removed = set(coord_dict) - set(current)
        for dev_id in removed:
            coord = coord_dict.pop(dev_id)
            _set_status_callback(coord.device_client, None)
            # Stop its polling, as an unload does. Listeners hooked on it for
            # the entry's lifetime (entity.async_add_when_discovered) keep its
            # refresh scheduled otherwise, so a device that left the account
            # was still polled every few minutes and logged UpdateFailed.
            self.config_entry.async_create_background_task(
                self.hass,
                coord.async_shutdown(),
                name=f"aidot-shutdown-coordinator-{dev_id}",
            )
            if not is_camera:
                from . import lan_issue

                lan_issue.note_light_off_subnet(
                    self.hass,
                    dev_id,
                    name="",
                    address=None,
                    networks=[],
                    raise_it=False,
                )
            if is_camera:
                # is_camera says coord_dict is camera_coordinators.
                cam = cast(AidotCameraUpdateCoordinator, coord)
                wifi_issue.clear_for(self.hass, [dev_id])
                pin_issue.clear_for(self.hass, [dev_id])
                pin_issue.forget_refusals(self.hass, [dev_id])
                busy_issue.clear_for(self.hass, [dev_id])
                battery_issue.clear_for(self.hass, [dev_id])
                for stop_name in _STOP_ISSUE_WATCHES:
                    getattr(cam, stop_name, _no_op)()
                self.config_entry.async_create_background_task(
                    self.hass,
                    cam.device_client.async_stop_streaming(),
                    name=f"aidot-stop-streaming-{dev_id}",
                )
                self.config_entry.async_create_background_task(
                    self.hass,
                    cam.device_client.async_stop_motion_polling(),
                    name=f"aidot-stop-motion-{dev_id}",
                )
                # One removed camera that cannot be stopped cleanly must not
                # keep the others, or the registry purge below, from running.
                try:
                    for attr in _STOP_WATCH_METHODS:
                        self.config_entry.async_create_background_task(
                            self.hass,
                            getattr(cam.device_client, attr)(),
                            name=f"aidot-{attr}-{dev_id}",
                        )
                    # An in-flight extras fetch or card rewarm must not write
                    # state to entities that are being removed.
                    cam.cancel_camera_extras()
                except Exception:
                    _LOGGER.warning(
                        "camera %s: teardown after removal failed",
                        dev_id,
                        exc_info=True,
                    )
        if removed:
            self._purge_deleted_entries()
        for dev_id, device in current.items():
            if dev_id not in coord_dict:
                if not is_camera and _device_disabled(
                    self.hass, self.config_entry.entry_id, dev_id
                ):
                    # No device client at all for a light the owner disabled:
                    # python-aidot 0.3.59 starts a LAN login the moment one is
                    # built (from the cloud's last-known address). Enabling the
                    # device reloads the entry, which builds it then.
                    continue
                dc = self.client.get_device_client(device)
                # The library decides which class it hands back, so it - not our
                # own guess at what a camera is - decides which coordinator may
                # drive it.  The two predicates are not identical (ours also
                # accepts a camera-ish service module on a non-IPC model), and a
                # camera coordinator over a plain device client fails on the
                # first camera-only call, which takes a whole platform's setup
                # down rather than just that device.
                coord: AidotDeviceUpdateCoordinator
                if is_camera:
                    if not isinstance(dc, CameraDeviceClient):
                        _LOGGER.warning(
                            "Device %s looks like a camera but the library built "
                            "a plain device client for it; skipping it rather "
                            "than driving it with camera calls it cannot answer",
                            dev_id,
                        )
                        continue
                    coord = AidotCameraUpdateCoordinator(
                        self.hass, self.config_entry, dc, self
                    )
                else:
                    coord = AidotDeviceUpdateCoordinator(
                        self.hass, self.config_entry, dc
                    )
                self.spawn_entry_task(
                    self._async_init_coordinator(coord),
                    f"aidot-init-coordinator-{dev_id}",
                )
                coord_dict[dev_id] = coord

    async def _async_init_coordinator(
        self, coord: AidotDeviceUpdateCoordinator
    ) -> None:
        """Bring a per-device coordinator up, at setup or at runtime.

        ``async_config_entry_first_refresh`` may only run while the entry is
        SETUP_IN_PROGRESS; on the periodic device-list refresh (entry LOADED) it
        raises. A device added to the account after setup is discovered there, so
        for that path we run the setup hook (which starts camera motion polling -
        ``async_refresh`` skips it) and a plain refresh. Wrapped so this
        fire-and-forget task never surfaces an unhandled exception.
        """
        try:
            if self.config_entry.state is ConfigEntryState.SETUP_IN_PROGRESS:
                await coord.async_config_entry_first_refresh()
            else:
                await coord._async_setup()  # pyright: ignore[reportPrivateUsage]
                await coord.async_refresh()
        except Exception as exc:
            _LOGGER.warning(
                "Aidot: failed to initialise coordinator for %s: %s",
                _device_id(coord.device_client),
                exc,
            )

    async def async_cleanup(self) -> None:
        for coord in self.device_coordinators.values():
            _set_status_callback(coord.device_client, None)
        # The cameras stop side by side (async_stop_cameras); the client's
        # own cleanup (the shared connection) comes after all of them.
        await async_stop_cameras(self.camera_coordinators)
        await self.client.async_cleanup()

    def token_fresh_cb(self) -> None:
        # login_info doubles as the account-shared cache for the persistent-
        # MQTT connection and its guarding asyncio.Lock (persistent MQTT is on
        # by default - see python-aidot-cameras' AIDOT_PERSISTENT_MQTT docs).
        # A plain .copy() is shallow: the same live Lock ends up in
        # config_entry.data, which HA later serializes to JSON when it
        # persists config entries to disk - the exact crash
        # python-aidot-cameras 0.11.2 fixed for its own standalone CLI.
        # serializable_login_info() (added in that release) is the
        # JSON-safe view; requires >=0.11.2 (see manifest.json).
        #
        # Merged into the stored data, not written over it: a headless
        # re-login rebuilds login_info from the login reply, which has no
        # country_code (the config flow stores it), and replacing the data
        # wholesale dropped it, so the next reauth failed with a KeyError.
        # Keys the library keeps at runtime only (the MQTT password) are not
        # carried over from what was stored.
        kept = {
            k: v
            for k, v in self.config_entry.data.items()
            if k not in RUNTIME_ONLY_LOGIN_INFO_KEYS
        }
        self.hass.config_entries.async_update_entry(
            self.config_entry,
            data={**kept, **self.client.serializable_login_info()},
        )

    async def async_auto_login(self) -> None:
        if self.client.login_info.get(CONF_ACCESS_TOKEN) is None:
            await self.client.async_post_login()

    def _purge_deleted_entries(self) -> None:
        device_reg = dr.async_get(self.hass)
        all_ids = {
            (DOMAIN, c.device_client.info.dev_id)
            for c in list(self.device_coordinators.values())
            + list(self.camera_coordinators.values())
        }
        # The hub device (the account) is keyed by the entry id, not a dev_id -
        # keep it so it isn't pruned as an "obsolete" device.
        all_ids.add((DOMAIN, self.config_entry.entry_id))
        for device in dr.async_entries_for_config_entry(
            device_reg, self.config_entry.entry_id
        ):
            if device.disabled_by is not None:
                # A device the owner disabled has no coordinator on purpose
                # (_sync_coordinators skips it); it is not obsolete.
                continue
            if set(device.identifiers) & all_ids:
                continue
            _LOGGER.debug("Removing obsolete device entry %s", device.name)
            if _shared_with_another_entry(device, self.config_entry.entry_id):
                # Another integration is on this device too (it registered
                # the same MAC address, say): the device and what that
                # integration put on it stay, without this entry.
                device_reg.async_update_device(
                    device.id, remove_config_entry_id=self.config_entry.entry_id
                )
            else:
                # The device is this entry's alone, so removing it is what
                # detaching the entry did; HA retires the detach parameter
                # (remove_config_entry_id) in 2027.8.
                device_reg.async_remove_device(device.id)


def _shared_with_another_entry(device: dr.DeviceEntry, entry_id: str) -> bool:
    """Whether a config entry other than ``entry_id`` also has this device.

    Never on a Home Assistant that gives each device a single config entry
    (``config_entry_id``); there the old ``config_entries`` set is a
    deprecated shim whose every read is reported, so it is not read.
    """
    if getattr(device, "config_entry_id", None) is not None:
        return False
    return bool(set(device.config_entries) - {entry_id})


def get_camera_coordinators(
    hass: HomeAssistant,
) -> dict[str, "AidotCameraUpdateCoordinator"]:
    """Return all loaded camera coordinators across all config entries, keyed by device ID."""
    result: dict[str, AidotCameraUpdateCoordinator] = {}
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        coord = getattr(entry, "runtime_data", None)
        if coord is None:
            continue
        result.update(getattr(coord, "camera_coordinators", None) or {})
    return result
