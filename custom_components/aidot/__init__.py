"""The aidot integration."""

import asyncio
import logging
import os
import time
from collections.abc import Mapping
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.helpers.typing import ConfigType

from . import upstream_log
from .camera import async_setup_services
from .const import (
    CONF_CAMERA_AUDIO_DEFAULT,
    CONF_CONNECTION_MODE,
    CONF_FAST_CONNECT,
    CONF_MAINS_IDLE_S_BY_CAMERA,
    CONF_MOTION_PREWARM,
    CONF_SD_LIST_ON_VIEW,
    CONF_NOTIFICATIONS,
    CONF_PUBLISH_MODE,
    CONNECTION_MODE_LAN_DIRECT,
    CONNECTION_MODE_RELAY,
    CONNECTION_MODES,
    DOMAIN,
    PUBLISH_MODES,
)
from .coordinator import (
    AidotConfigEntry,
    AidotDeviceManagerCoordinator,
    async_stop_cameras,
)
from .notify_dispatch import AidotMotionNotifier

_LOGGER = logging.getLogger(__name__)

# Set up from config entries only; async_setup exists for the actions.
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CAMERA,
    Platform.EVENT,
    Platform.IMAGE,
    Platform.LIGHT,
    Platform.MEDIA_PLAYER,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SIREN,
    Platform.SWITCH,
    Platform.UPDATE,
]


# How long Home Assistant's shutdown may wait for the cameras to stop, all of
# them together. A camera still stopping then is left to it: a restart must
# never be held up by a camera that does not answer.
SHUTDOWN_STOP_TIMEOUT_S = 10.0


async def _async_stop_cameras_at_shutdown(coordinator: Any) -> None:
    """Stop every camera the way an unload does, bounded, never raising.

    Home Assistant does not unload config entries when it stops, so without
    this a restart left each camera's session open and the camera kept a
    viewer slot until its own timeout ran out.
    """
    started = time.monotonic()
    try:
        stopped, total = await async_stop_cameras(
            getattr(coordinator, "camera_coordinators", None) or {},
            timeout=SHUTDOWN_STOP_TIMEOUT_S,
        )
    except Exception:
        _LOGGER.warning("could not stop the cameras at shutdown", exc_info=True)
        return
    if total:
        _LOGGER.info(
            "Stopped %d of %d cameras for shutdown in %.1f s",
            stopped,
            total,
            time.monotonic() - started,
        )


def _remove_withdrawn_entities(hass: HomeAssistant) -> None:
    """Drop registry rows for entities 2.11.x stopped creating.

    ``switch.*_siren`` / ``switch.*_floodlight`` moved to the ``siren`` and
    ``light`` platforms; ``select.*_resolution`` was removed in 2.11.9. Only
    this integration's own rows are touched.
    """
    reg = er.async_get(hass)
    for ent in list(reg.entities.values()):
        if ent.platform != DOMAIN:
            continue
        relocated = ent.domain == "switch" and (
            ent.unique_id.endswith("_siren") or ent.unique_id.endswith("_floodlight")
        )
        withdrawn = ent.domain == "select" and ent.unique_id.endswith("_resolution")
        if relocated or withdrawn:
            reg.async_remove(ent.entity_id)


# The stream options the options form no longer offers, as they were stored.
# Their defaults were all True.
_RETIRED_PUBLISH_KEYS = ("direct_publish", "hls_audio", "hls_direct_ts")
_RETIRED_SDES_AUDIO = "sdes_audio"
_RETIRED_SDES_PIN_H264 = "sdes_pin_h264"
_PUBLISH_MODE_FOR = {triple: mode for mode, triple in PUBLISH_MODES.items()}


def _retire_stream_options(options: dict[str, Any]) -> None:
    """Rewrite the retired stream options into what replaced them, in place.

    - ``direct_publish``, ``hls_audio`` and ``hls_direct_ts`` become one
      ``publish_mode``. Every effective combination has a mode of its own;
      in-sync audio without both of the others never ran (the library turns it
      off), so those combinations map to the mode that ran.
    - ``sdes_audio`` (the global "SDES camera audio") goes. A stored False
      becomes ``camera_audio_default``, so a camera whose "Camera audio" switch
      has never been set starts off, as it did under the global option.
    - ``sdes_pin_h264`` goes: the pin is always on.
    """
    if any(k in options for k in _RETIRED_PUBLISH_KEYS):
        dp, aac, ts = (bool(options.pop(k, True)) for k in _RETIRED_PUBLISH_KEYS)
        options.setdefault(
            CONF_PUBLISH_MODE, _PUBLISH_MODE_FOR[(dp, aac, ts and dp and aac)]
        )
    if _RETIRED_SDES_AUDIO in options and not options.pop(_RETIRED_SDES_AUDIO):
        options.setdefault(CONF_CAMERA_AUDIO_DEFAULT, False)
    options.pop(_RETIRED_SDES_PIN_H264, None)


async def async_migrate_entry(hass: HomeAssistant, entry: AidotConfigEntry) -> bool:
    """Migrate an entry to the current config entry version.

    1.1 -> 1.2: the ``fast_connect`` boolean becomes ``connection_mode``
    (true -> lan_direct, false -> relay) unless a mode is already stored, and
    the entities 2.11.x withdrew are removed from the registry.

    1.2 -> 1.3: the retired stream options become what replaced them
    (_retire_stream_options).
    """
    if entry.version > 1:
        return False  # a downgrade: this version cannot read it
    if entry.minor_version < 2:
        options = dict(entry.options)
        if CONF_FAST_CONNECT in options:
            fast = options.pop(CONF_FAST_CONNECT)
            if options.get(CONF_CONNECTION_MODE) not in CONNECTION_MODES:
                options[CONF_CONNECTION_MODE] = (
                    CONNECTION_MODE_LAN_DIRECT if fast else CONNECTION_MODE_RELAY
                )
        _remove_withdrawn_entities(hass)
        hass.config_entries.async_update_entry(entry, options=options, minor_version=2)
    if entry.minor_version < 3:
        options = dict(entry.options)
        _retire_stream_options(options)
        hass.config_entries.async_update_entry(entry, options=options, minor_version=3)
    return True


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the integration's actions, once, whatever its entries are doing.

    Registered here rather than by the camera platform, so they stay while an
    entry is retrying its setup or waiting for reauthentication.
    """
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: AidotConfigEntry) -> bool:
    """Set up aidot from a config entry."""
    # Upstream python-aidot 0.3.56 logs routine per-device chatter at WARNING -
    # and the device's password and AES key with it. Filter by message rather
    # than muting the logger, so "connect device error" (the only signal that a
    # light failed to connect) still comes through. Idempotent; see upstream_log.
    upstream_log.install()

    # Point the library's sprop-parameter-sets cache at PERSISTENT storage
    # before any camera client exists. Its default lives under the process
    # home, which in a Home Assistant container is ephemeral - every container
    # recreation (a core update, an update of this integration) wiped it, and
    # each camera's first serve after the restart had to win the in-band-SPS
    # lottery inside ffmpeg's 2 s probe window. On a loss-prone camera that
    # showed up as minutes of "Could not find codec parameters" churn after
    # every update. setdefault: an operator's explicit setting wins.
    if not os.environ.get("AIDOT_SPROP_DIR"):
        sprop_dir = hass.config.path(".aidot_sprop")
        await hass.async_add_executor_job(lambda: os.makedirs(sprop_dir, exist_ok=True))
        os.environ["AIDOT_SPROP_DIR"] = sprop_dir

    # Work out which video decoder this host can actually use, off the event
    # loop. ffmpeg -decoders reports what the binary was compiled with, not what
    # runs here - a Raspberry Pi advertises decoders for hardware it does not
    # have - so each candidate is proven by decoding a sample, which costs a few
    # seconds on a first run and must not block setup.
    #
    # Run on Home Assistant's own executor, as a background task owned by this
    # entry, rather than on a thread this integration starts itself. An
    # untracked thread outliving a config entry is a leak, and one outliving a
    # test is reported as such - which is how this was found.
    async def _warm_decoders() -> None:
        try:
            from aidot_cameras.camera.hwaccel import probe_decoder

            # probe_decoder reads the remembered answer from disk and holds it
            # in memory itself, so this one call both loads and measures. The
            # reader used later on the event loop is memory-only by design.
            await hass.async_add_executor_job(probe_decoder, "h264")
            # Then the clip encoder, on this same task so the two probes' test
            # runs do not share the CPU with each other and with the cameras'
            # cold opens; a clip that comes first starts it itself
            # (proxy._detect_hw), and one that comes later finds the answer.
            # Waited on rather than awaited: this task is cancelled when the
            # entry unloads or its setup fails, and awaiting the probe would
            # pass that cancellation on to the probe every clip shares.
            await asyncio.wait((start_hw_encoder_probe(hass),))
        except Exception:
            _LOGGER.debug("codec detection unavailable", exc_info=True)

    from .proxy import start_hw_encoder_probe

    entry.async_create_background_task(
        hass, _warm_decoders(), "aidot-decoder-probe", eager_start=False
    )

    # add_update_listener fires on ANY entry change - including the library
    # persisting a refreshed token back into the entry via async_update_entry
    # (coordinator.token_fresh_cb). Snapshot the options so the listener reloads
    # ONLY on a real options change and skips those data-only writes: reloading
    # on every token refresh churned all entities, re-primed the motion poll
    # (dropping events), and interrupted active streams. Seeded before the
    # coordinator starts, which is what can trigger a token refresh.
    hass.data.setdefault(DOMAIN, {})[f"options-{entry.entry_id}"] = dict(entry.options)
    entry.async_on_unload(entry.add_update_listener(_async_reload_on_options))

    # Load the persistent clip-link signing secret before anything can mint a
    # signed URL, so links in notifications survive restarts up to their TTL.
    from .proxy import async_load_url_secret

    await async_load_url_secret(hass)

    # Load the persisted camera serve ports before any camera entity exists,
    # so each camera's local stream URL keeps the port it had last run.
    from . import serve_ports

    await serve_ports.async_load(hass)

    # Load the standard cameras' learned DTLS certificate pins before the
    # client exists, so it is handed the store and each camera keeps its pin
    # across restarts. Nothing to load on a library without per-camera pins.
    from . import dtls_pins

    await dtls_pins.async_load(hass)

    coordinator = AidotDeviceManagerCoordinator(hass, entry)
    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception:
        # The client's constructor already started its LAN discovery loop;
        # a setup that fails here (ConfigEntryNotReady, auth) is retried with
        # a fresh client, so this one must not keep broadcasting.
        try:
            await coordinator.client.async_cleanup()
        except Exception:
            _LOGGER.debug("client cleanup after a failed setup", exc_info=True)
        raise
    entry.runtime_data = coordinator

    # A server the last unload stopped stays behind as "stopped", so that a
    # call still in flight then could not start another. This setup may.
    from . import go2rtc_server

    go2rtc_server.forget_stopped(hass)

    # Which go2rtc the cameras use is settled once Home Assistant has started
    # (an add-on's may not be up before), not at the first view: an install
    # with none waits a little for one before this integration starts its
    # own, and that wait should not be a viewer's. Nor should the start of
    # the microphone's relay beside another go2rtc (camera.py
    # _talk_relay_url).
    from homeassistant.helpers.start import async_at_started

    from . import card_talk, go2rtc_target

    async def _settle() -> None:
        target = await go2rtc_target.async_settle(hass)
        relays = target is not None and not (target.private or target.ha_reads)
        # No camera to ask yet: once two-way audio is no longer a preview
        # feature, the first camera opened starts the relay instead.
        if relays and card_talk.wanted(hass):
            await go2rtc_server.async_get_or_start(hass)

    @callback
    def _settle_go2rtc(_hass: HomeAssistant) -> None:
        # Entry-bound: an unload cancels one still waiting.
        entry.async_create_background_task(hass, _settle(), "aidot go2rtc settle")

    entry.async_on_unload(async_at_started(hass, _settle_go2rtc))

    # Home Assistant does not unload entries when it stops, so stop the
    # cameras on its stop event as an unload would. async_listen rather than
    # async_listen_once: removing a one-time listener after it has fired logs
    # an error, and this one is removed on every unload.
    async def _on_stop(_event: Event) -> None:
        await _async_stop_cameras_at_shutdown(coordinator)
        # After the cameras, which publish into it. A child left behind by a
        # Home Assistant that was killed instead is stopped by the next start.
        await go2rtc_server.async_stop(hass)

    entry.async_on_unload(hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, _on_stop))

    # Motion push notifications. Started after the first refresh so every camera
    # coordinator exists; it follows later device-list refreshes on its own.
    notifier = AidotMotionNotifier(hass, entry)
    notifier.start()
    entry.async_on_unload(notifier.detach)

    # Register the AiDot account as a hub device so lights and cameras nest under
    # it (manifest integration_type=hub); each device links back via via_device.
    from homeassistant.helpers import device_registry as dr

    _hub = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        manufacturer="AiDot",
        name="AiDot",
        entry_type=dr.DeviceEntryType.SERVICE,
    )
    # Home Assistant 2026.9 links children by the hub's REGISTRY id rather than
    # by its identifier tuple, and the entities are built before they could look
    # it up themselves. Stash it here, where it is returned for free.
    try:
        entry.runtime_data.hub_device_id = _hub.id
    except Exception:
        _LOGGER.debug("could not stash the hub device id", exc_info=True)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    from .proxy import (
        LEGACY_CACHE_DIRNAME,
        AidotVideoProxyView,
        remove_legacy_clip_cache,
    )

    # The clip cache moved under .cache/, which Supervisor backups skip. Clear
    # out the old copy so it stops riding along in every backup. Idempotent: a
    # later setup (another entry, a reload) finds nothing left to remove.
    removed = await hass.async_add_executor_job(
        remove_legacy_clip_cache, hass.config.path(LEGACY_CACHE_DIRNAME)
    )
    if removed:
        _LOGGER.info("removed %d cached clips from the old clip cache", removed)

    from . import sd_hls
    from .proxy import CACHE_DIRNAME
    from .sd_proxy import (
        AidotSdPlaybackView,
        AidotSdPlaylistView,
        AidotSdSegmentView,
        AidotSdThumbnailView,
    )

    await hass.async_add_executor_job(
        sd_hls.remove_leftovers, hass.config.path(CACHE_DIRNAME)
    )

    for view, label in (
        (AidotVideoProxyView, "clip proxy"),
        (AidotSdPlaybackView, "card playback"),
        (AidotSdPlaylistView, "card playlist"),
        (AidotSdSegmentView, "card segment"),
        (AidotSdThumbnailView, "card thumbnail"),
    ):
        try:
            hass.http.register_view(view(hass))
        except Exception as exc:
            # Expected on a second entry setup (the route exists); anything
            # else would otherwise leave the view silently absent.
            _LOGGER.debug("%s view not registered: %s", label, exc)

    # The hidden panel a notification tap can open to play a clip in the app
    # (the "open in the app" notification option). Never fails setup.
    try:
        from .clip_panel import async_register_clip_panel

        await async_register_clip_panel(hass)
    except Exception:
        _LOGGER.debug("could not register the clip panel", exc_info=True)
    try:
        from .zones_panel import async_register_zones_panel

        await async_register_zones_panel(hass)
    except Exception:
        _LOGGER.debug("could not register the zones panel", exc_info=True)

    # HA 2026.6 async_process_integration_platforms does not auto-discover
    # media_source.py in custom components, so register it explicitly.
    # hass.data["media_source"] is the dict HA's own platform loader writes to.
    if "media_source" in hass.config.components:
        from .media_source import async_get_media_source as _get_media_source

        _ms_key = "media_source"
        if DOMAIN not in hass.data.get(_ms_key, {}):
            source = await _get_media_source(hass)
            hass.data.setdefault(_ms_key, {})[DOMAIN] = source

    return True


# Options read live, on every use, so changing one needs no reload: the
# notifications block (the motion dispatcher reads it per event), pre-connect
# on motion (the camera entity reads it per motion event), the card listing
# on a battery camera's view (read per view) and the per-camera warm-hold
# windows (read per session open; the Warm-hold numbers write them).
_LIVE_OPTIONS = (
    CONF_NOTIFICATIONS,
    CONF_MOTION_PREWARM,
    CONF_SD_LIST_ON_VIEW,
    CONF_MAINS_IDLE_S_BY_CAMERA,
)


def _options_that_reload(options: Mapping[str, Any]) -> dict[str, Any]:
    """The options that require a reload to take effect (all but _LIVE_OPTIONS)."""
    stripped = dict(options)
    for key in _LIVE_OPTIONS:
        stripped.pop(key, None)
    return stripped


async def _async_reload_on_options(
    hass: HomeAssistant, entry: AidotConfigEntry
) -> None:
    """Reload the entry only when its OPTIONS actually change.

    add_update_listener also fires on bare data writes - the library persists a
    refreshed token into the entry via async_update_entry
    (coordinator.token_fresh_cb) - and reloading on those churns every entity,
    re-primes the motion poll (dropping events), and interrupts active streams.
    Compare against the snapshot taken in async_setup_entry and return early on a
    data-only update.

    The options in _LIVE_OPTIONS are excluded from the comparison: each is read
    live where it is used, so an edit there needs no reload and must not pay
    for one (a reload drops every camera session).
    """
    store = hass.data.setdefault(DOMAIN, {})
    key = f"options-{entry.entry_id}"
    current = dict(entry.options)
    previous = store.get(key) or {}
    if current == previous:
        return
    store[key] = current
    if _options_that_reload(current) == _options_that_reload(previous):
        return
    await hass.config_entries.async_reload(entry.entry_id)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: AidotConfigEntry, device: dr.DeviceEntry
) -> bool:
    """Let the user delete a device that is no longer on the account.

    Devices that leave the account are removed on the next refresh
    (_purge_deleted_entries), except one the user had disabled: that one has
    no coordinator and is skipped, so it would stay forever with no way to
    delete it. Refused for the account itself, for anything the account still
    has (it would come straight back), and before the first refresh has said
    what the account has.
    """
    manager = getattr(entry, "runtime_data", None)
    on_account = getattr(manager, "account_device_ids", None)
    if on_account is None:
        return False
    for domain, ident in device.identifiers:
        if domain != DOMAIN:
            continue
        if ident == entry.entry_id or ident in on_account:
            return False
    return True


async def async_unload_entry(hass: HomeAssistant, entry: AidotConfigEntry) -> bool:
    """Unload a config entry."""
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if not ok:
        # A platform refused to unload, so its entities are still live and the
        # entry stays loaded: tearing down the client and the shared state
        # under them would leave entities driving a stopped client.
        return False
    lights = list(getattr(entry.runtime_data, "device_coordinators", {}) or {})
    cameras = list(getattr(entry.runtime_data, "camera_coordinators", {}) or {})
    from . import battery_issue, busy_issue, lan_issue, pin_issue, sd_hls, wifi_issue

    await sd_hls.async_end_plays(device_ids=cameras)
    await entry.runtime_data.async_cleanup()

    lan_issue.clear_for(hass, lights)
    wifi_issue.clear_for(hass, cameras)
    pin_issue.clear_for(hass, cameras)
    busy_issue.clear_for(hass, cameras)
    battery_issue.clear_for(hass, cameras)
    hass.data.get(DOMAIN, {}).pop(f"options-{entry.entry_id}", None)
    if not any(
        e.entry_id != entry.entry_id and e.state is ConfigEntryState.LOADED
        for e in hass.config_entries.async_entries(DOMAIN)
    ):
        # The last entry: clear the go2rtc shared issue (raised process-wide by
        # the resolver), then stop this integration's own go2rtc and the
        # in-sync HLS listener and its mux threads (they are process-wide; a
        # later setup starts fresh ones).
        from aidot_cameras.camera import hls_ts
        from homeassistant.helpers import issue_registry as ir

        from .go2rtc_target import HA_READS_ISSUE, SDES_NO_GO2RTC_ISSUE, invalidate

        ir.async_delete_issue(hass, DOMAIN, HA_READS_ISSUE)
        ir.async_delete_issue(hass, DOMAIN, SDES_NO_GO2RTC_ISSUE)
        # Forget the flags and the cached target together: popping only a flag
        # left a cached target that re-raised it on the next resolve and
        # stopped the sessions a reload had just opened.
        hass.data.get(DOMAIN, {}).pop("go2rtc-target-ha-reads", None)
        hass.data.get(DOMAIN, {}).pop("go2rtc-sdes-no-go2rtc-raised", None)
        invalidate(hass)
        from . import go2rtc_server

        await go2rtc_server.async_stop(hass)
        await hass.async_add_executor_job(hls_ts.shutdown)
    return True
