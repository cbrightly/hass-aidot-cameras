"""Constants for the aidot integration."""

from collections.abc import Mapping
from typing import Any

DOMAIN = "aidot"

# Options
CONF_SERVE_PORT_BASE = "serve_port_base"
DEFAULT_SERVE_PORT_BASE = 18600

# Connection mode: how a camera's WebRTC path is chosen.
#   - relay (default): app-parity. Keep the cloud TURN relay in the ICE config
#     (with credentials) and let ICE pick the best path - host/srflx on the LAN,
#     relay when the camera is remote / on another VLAN / behind strict NAT.
#     Works on every topology (this is exactly what the official app does:
#     iceTransportPolicy=all + credentialed TURN). Costs ~2-3s of relay
#     pre-allocation on cold start because the gather is not yet trickled.
#   - lan_direct: skip the relay pre-alloc (the old "fast connect") - connects in
#     ~1s on the LAN, but a camera NOT on the Home Assistant network cannot
#     connect at all (no relay fallback). Use only if every camera shares the HA
#     LAN and you want the faster start.
CONF_CONNECTION_MODE = "connection_mode"
CONNECTION_MODE_RELAY = "relay"
CONNECTION_MODE_LAN_DIRECT = "lan_direct"
# There is deliberately NO relay-only mode here. It was built and measured
# 2026-08-24: with only the relay candidate on offer - and even with c=/m=
# moved to the relay allocation and the WAN permission pre-installed - both
# camera families still dialed our host address directly, because the
# firmware learns it from our own ICE probes and replies to wherever packets
# came from. An option that says "relay only" while sessions run direct is a
# control that lies. The library keeps the mode as an env-only experimental
# knob (AIDOT_SDES_CONNECTION_MODE=relay) with the limitation documented.
CONNECTION_MODES = [CONNECTION_MODE_RELAY, CONNECTION_MODE_LAN_DIRECT]
DEFAULT_CONNECTION_MODE = CONNECTION_MODE_RELAY

# Legacy boolean (pre-connection_mode), read only by async_migrate_entry:
# True -> lan_direct, False -> relay.
CONF_FAST_CONNECT = "fast_connect"

# The per-camera "Camera audio (in HA stream)" switch starts here on a camera
# it has never been set for. Not on the options form: it replaced the global
# "SDES camera audio" option (sdes_audio), and is written only by the options
# migration, so an entry that had that option off seeds new switches off too.
CONF_CAMERA_AUDIO_DEFAULT = "camera_audio_default"
DEFAULT_CAMERA_AUDIO = True

# Trim (dB) on the served SDES camera audio, applied after the library's level
# normalizer (1.0.0rc52 runs the same one on SDES as on the M3 Pros), so 0 is
# "the same loudness as an M3 Pro". Raise if a camera is too quiet, lower if it
# clips. Passed to the library per camera (HA OS can't set env vars). Was -8
# through 2.37.9, sized for raw A-law before the normalizer existed on this
# path; measured 2026-10-14, that floored both SDES models to digital zero.
CONF_SDES_AUDIO_GAIN_DB = "sdes_audio_gain_db"
DEFAULT_SDES_AUDIO_GAIN_DB = 0

# On by default: skip the livePlayResp wait for SDES cameras on connect and go
# straight to the video handshake (the full ICE/TURN/SCTP handshake is kept).
# This is what the official app does, and it starts SDES cameras about 4.5 s
# sooner. The PTZ camera is excluded automatically (its handshake needs the
# slower path). The option stays on the form so a camera whose live view drops
# to a snapshot can be put back on the slower path. It is the
# sdes_fast_liveplay argument of python-aidot-cameras' start_keepalive.
CONF_SDES_FAST_LIVEPLAY = "sdes_fast_liveplay"
DEFAULT_SDES_FAST_LIVEPLAY = True

# Warm-hold window (seconds) for MAINS cameras: how long the live session is
# kept after the last viewer leaves, so a quick re-view is instant instead of
# paying the cold handshake. A viewer is a consumer go2rtc reports for the
# camera's stream (the library asks go2rtc's API), so Frigate or an NVR reading
# from go2rtc keeps the camera warm for as long as it reads.
# Battery cameras ignore this: they are never pre-warmed and stream only while
# someone is watching, releasing after BATTERY_IDLE_S below.
CONF_MAINS_IDLE_S = "mains_idle_s"
# 30 s, so an unwatched mains camera is let go.
#
# This was 0 (never release), on the reasoning that a mains camera costs
# nothing to keep warm. It does cost something: the camera serves a limited
# number of viewers at once, across every client, and a session this
# integration holds is one of them. With the start-up warm-up on (the default)
# every mains camera was opened at each restart and held around the clock with
# nobody watching, and a client that asked for the camera later - the AiDot
# app, an Alexa screen such as a Fire TV or an Echo Show - could be refused
# (-50002 SESSION_EXCEED) for as long as Home Assistant held it.
#
# Releasing is cheap: measured 2026-09-07 across 11 real cold opens on the live
# fleet, the serve binds in 2.6-3.6s (median 2.9s), SDES and DTLS alike. A
# positive window also suits a camera that stops sending media when unwatched
# (the A001064 PTZ: its ICE agent drops the transport), which a 0 window left
# the watchdog restarting indefinitely, each teardown emitting a burst of
# non-monotonic DTS that a strict consumer such as HA's mp4 recorder rejects.
#
# 0 still means never release, for an owner who wants instant views and has no
# other client on the camera. An entry whose options were saved while the
# default was 0 keeps 0: nothing can tell that apart from a deliberate choice.
DEFAULT_MAINS_IDLE_S = 30

# Per-camera warm-hold windows, {device id: seconds}, set by each mains
# camera's "Warm-hold" number entity. A camera with no entry here follows
# CONF_MAINS_IDLE_S; setting a camera's number to that value removes its entry,
# so it follows the integration-wide option again. Read when the camera opens
# a session, so a change needs no reload (it is in __init__._LIVE_OPTIONS).
CONF_MAINS_IDLE_S_BY_CAMERA = "mains_idle_s_by_camera"

# How long (s) a battery camera keeps streaming after its last viewer leaves.
# Short so a closed view stops the camera instead of draining it: with the
# library's 120 s default, a manual view kept a battery camera streaming 129 s
# (HLS dialog) to 159 s (WebRTC card) after it closed - the 120 s window plus
# Home Assistant's own 30 s stream linger and a 10 s viewer-check interval.
# Long enough that switching from a dashboard card to the more-info dialog
# finds the session still warm.
BATTERY_IDLE_S = 15.0

# How each camera's media is published, and how Home Assistant's HLS dialog and
# recordings get its audio. One choice in place of three interdependent
# switches (direct_publish, hls_audio, hls_direct_ts; see async_migrate_entry),
# so a combination where one switch silently disables another can no longer
# be saved. Each mode is its (direct publish, AAC track, in-sync TS) triple,
# which library_settings hands to the library's StreamSettings.
#
#   direct publish  every camera's media goes straight into go2rtc from the
#                   library, with no ffmpeg in the path (library
#                   AIDOT_DIRECT_PUBLISH). DTLS cameras publish only when this
#                   integration can reach go2rtc's API; with Home Assistant's
#                   bundled go2rtc they keep the serve (camera._push_mode).
#                   SDES cameras publish whatever the mode.
#   AAC track       an AAC copy of each published camera's audio next to its
#                   G.711 (library AIDOT_PUBLISH_AAC), so the HLS dialog and
#                   recordings, which drop G.711, have sound.
#   in-sync TS      the HLS dialog and recordings of standard cameras read a
#                   library-muxed MPEG-TS on one clock instead of go2rtc's RTSP,
#                   where a recording that joined a running stream had its
#                   sound 0.1-0.75 s late (library AIDOT_HLS_DIRECT_TS). Needs
#                   the other two.
#
# All three on by default since 2.35.0, validated on every camera model.
CONF_PUBLISH_MODE = "publish_mode"
#: How many of a card's newest recordings have their thumbnail asked for when the
#: Refresh button lists it. Measured 2026-12-27: of the newest 60, 48 had one on an
#: A001064 (12 s for all) and 32 on an A001513 (18 s). Only what is not held already is
#: asked for, so later listings take a moment.
SD_THUMBNAIL_CAP = 60
#: The same over a session somebody watches, or on a camera that runs on a battery.
SD_THUMBNAIL_CAP_SHORT = 15
#: How long a listing waits for the first thumbnail, and then for each one
#: after it. Short: a camera with no pictures answers nothing, and the wait is
#: spent under the listing's lock.
SD_THUMBNAIL_TIMEOUT_S = 4.0
SD_THUMBNAIL_MORE_TIMEOUT_S = 2.0
#: How long the session of a played card recording waits for the next one: that
#: one then starts in about 0.4 s, where a new session takes 3 to 6 s. Short on a
#: battery camera, which it keeps awake. A live view never waits for it.
SD_NEXT_HOLD_S = 20.0
SD_NEXT_HOLD_BATTERY_S = 8.0
PUBLISH_MODE_IN_SYNC = "in_sync"
PUBLISH_MODE_GO2RTC = "go2rtc"
PUBLISH_MODE_NO_HLS_AUDIO = "no_hls_audio"
PUBLISH_MODE_FFMPEG = "ffmpeg"
PUBLISH_MODE_FFMPEG_NO_HLS_AUDIO = "ffmpeg_no_hls_audio"
#: mode -> (direct publish, AAC track, in-sync TS). The form lists them in
#: this order.
PUBLISH_MODES: dict[str, tuple[bool, bool, bool]] = {
    PUBLISH_MODE_IN_SYNC: (True, True, True),
    PUBLISH_MODE_GO2RTC: (True, True, False),
    PUBLISH_MODE_NO_HLS_AUDIO: (True, False, False),
    # Off direct publish an SDES camera still publishes, so whether it carries
    # the AAC track is still a choice there.
    PUBLISH_MODE_FFMPEG: (False, True, False),
    PUBLISH_MODE_FFMPEG_NO_HLS_AUDIO: (False, False, False),
}
DEFAULT_PUBLISH_MODE = PUBLISH_MODE_IN_SYNC

# Opt-in local control: route camera attribute writes (LED, motion detection,
# night vision, sensitivity, volume, PTZ tracking ...) over the LAN instead of the
# cloud, for eligible mains-powered cameras. Local-first with automatic cloud
# fallback; video is unaffected. Opt-in (off by default). Battery cameras
# are excluded automatically (they don't answer unicast discovery).
CONF_ENABLE_LOCAL_CONTROL = "enable_local_control"
DEFAULT_ENABLE_LOCAL_CONTROL = False

# Motion push notifications. Everything lives under ONE options key so the
# dispatcher (notify_dispatch.py) can read it as a unit and the reload-on-options
# listener can ignore it: a notification edit must never reload the entry, since
# a reload tears down every camera session.
#
#   options["notifications"] = {
#       "targets":    ["mobile_app_phone"],   # notify.* service names, no prefix
#       "cooldown_s": 60,                     # 0 = no cooldown
#       "title":      "{camera}: {event_title}",
#       "message":    "{event_title} detected at {time}",
#       "cameras":    {"<dev_id>": {"events": "off"|"all"|"person",
#                                   "targets": [...]}},   # [] = use global
#   }
CONF_NOTIFICATIONS = "notifications"
CONF_NOTIFY_TARGETS = "targets"
CONF_NOTIFY_COOLDOWN_S = "cooldown_s"
CONF_NOTIFY_TITLE = "title"
CONF_NOTIFY_MESSAGE = "message"
CONF_NOTIFY_CAMERAS = "cameras"
CONF_NOTIFY_EVENTS = "events"
#: Experimental: a tap opens the clip in the app's own clip panel instead of
#: the clip's direct link (which the iPhone app hands to Safari).
CONF_NOTIFY_OPEN_IN_APP = "open_in_app"
CLIP_PANEL_URL_PATH = "aidot-clip"
#: Where a camera's zones are drawn (zones_panel.py).
ZONES_PANEL_URL_PATH = "aidot-zones"
NOTIFY_EVENTS_OFF = "off"
NOTIFY_EVENTS_ALL = "all"
NOTIFY_EVENTS_PERSON = "person"
NOTIFY_EVENT_CHOICES = [NOTIFY_EVENTS_OFF, NOTIFY_EVENTS_ALL, NOTIFY_EVENTS_PERSON]
DEFAULT_NOTIFY_COOLDOWN_S = 60
# Placeholders: {camera} {event} {event_title} {time} {device_id}. An unknown
# placeholder renders as its own name rather than failing the notification.
DEFAULT_NOTIFY_TITLE = "{camera}: {event_title}"
DEFAULT_NOTIFY_MESSAGE = "{event_title} detected at {time}"


def resolve_connection_mode(options: Mapping[str, Any]) -> str:
    """The effective connection mode from a config entry's options.

    A stored ``fast_connect`` was converted by async_migrate_entry."""
    mode = options.get(CONF_CONNECTION_MODE)
    return mode if mode in CONNECTION_MODES else DEFAULT_CONNECTION_MODE


# Warm every mains camera's WebRTC session at startup so the first live view is
# instant.  ON by default since 2.9.12: mains cameras cost no battery, and a
# cold first view is the complaint users actually have.  The cost is real
# though - it opens a session on every mains camera at every restart and
# reload with no viewer present, each holding a concurrency slot and keeping
# the camera decrypting - so it is in the options form to turn off.  (This
# comment said "OFF by default" for eight releases after the default flipped.)
# With a positive warm-hold window (the default since it stopped being 0) a
# warmed session nobody opens is released again once the library's start-up
# grace (AIDOT_STREAM_STARTUP_GRACE_S, 60 s) has passed, so the warm-up holds
# each camera for about a minute after a restart rather than for good.
CONF_STARTUP_PREWARM = "startup_prewarm"
DEFAULT_STARTUP_PREWARM = True

# Open a mains camera's session when it reports motion, so a live view opened
# soon after starts warm. OFF by default. What it was for - a
# notification tap - opens the cloud clip, not a live view, and a cold open on a
# mains camera is about 3 s (2.6-3.6 s, 2026-09-07). Over 27 hours on the
# reference installation (2026-11-03 to -04) nobody opened a live view by hand,
# and each mains camera streamed 10-20 minutes to nobody, holding its one
# stream slot each time. The card list it also refreshed (the piggyback after a
# pre-warm) still rides the other pre-warms - the start-up warm-up, the re-warm
# after a card playback - and the pre-connect when it is on; a session the
# warm-hold keeps open opens no new pre-warm, so the button refreshes it then.
CONF_MOTION_PREWARM = "motion_prewarm"
DEFAULT_MOTION_PREWARM = False

# Cloud recording browser.
#
# The server caps a page at 10 items whatever pageSize asks for - measured
# 2026-08-11 across seven cameras, and the vendor's own client hard-overwrites
# the field. Asking for more does not get more; it only hides the truncation.
CLOUD_PAGE_SIZE = 10
# How far back the browser offers day folders.
CLOUD_LOOKBACK_DAYS = 7
# A busy camera holds hundreds of events a day (1517 in a 30-day window on the
# reference fleet), and each page is a request. Cap the work per day folder -
# and say so in the folder title, because a silent cap reads as "this is
# everything" when it is not.
MAX_EVENTS_PER_DAY = 200
# How many of those requests may be under way at once, for all cameras together.
# One takes 0.2 s, and up to 2.5 s when the cloud is slow (2026-12-28). The app
# asks one at a time, but shows a page and gets the next when it is scrolled to,
# which Home Assistant's browser cannot do.
CLOUD_REQUESTS_AT_ONCE = 4

# How long an on-device listing stays good enough to serve a browse from.
# Listing costs a WebRTC session (15-21 s DTLS, 25-70 s SDES cold) and wakes the
# camera, so browsing NEVER refreshes - a piggyback refresh rides a session
# opened for some other reason once the cache is older than this.
SD_CACHE_TTL_S = 900

# How long an UNANSWERED listing stays good enough. Much shorter, because
# silence is not a reading: it is the same "we learned nothing" as having no
# session at all, and that case leaves the cache untouched so the next session
# retries. Caching silence for the full TTL made the least informative answer
# the most durable one - measured 2026-08-13, a camera holding 108 recordings
# read "the camera did not answer" for eight minutes after a restart caught it
# mid-something, and answered on the very next attempt.
#
# Deliberately not zero. A listing on a camera that never answers costs two AVIO
# requests and up to 23 s of timeouts, and pre-warms (the start-up warm-up, the
# re-warm after a card playback, the motion pre-connect when it is on) open
# sessions that each ask for a stale-only listing, so "always stale" would
# re-interrogate a genuinely mute camera on every open - exactly what
# only_if_stale exists to prevent.
SD_UNANSWERED_TTL_S = 120

# The window an on-device listing asks for, matching CLOUD_LOOKBACK_DAYS so the
# two halves of a camera's folder cover the same stretch of time.
SD_LOOKBACK_DAYS = 7
#: How far back the button also asks for the recordings a camera makes round the
#: clock, which are about 1440 a day.
SD_CONTINUOUS_DAYS = 1

# How long the refresh button waits for the session it asked for before giving
# up.  Opening a session schedules the handshake and returns immediately - the
# session itself lands 15-21 s later on DTLS and 25-70 s later on a cold SDES
# camera - so a listing taken the instant the open call returns is taken with no
# session at all.  Anything shorter than the slowest cold open is the same as
# not waiting for the battery cameras, which are never warm to begin with.
SD_SESSION_WAIT_S = 75.0

# How often that wait re-asks.  Asking with no session costs nothing: the
# library answers "no session" before it sends anything, so this is a poll and
# not a request per second.
SD_SESSION_POLL_S = 1.0

# List the card of a BATTERY camera over a session a view opened.
#
# A battery camera is never pre-warmed, so the listing that rides a pre-warm
# never reaches it and its "On device" folder stays empty until somebody
# presses the refresh button, which wakes the camera for that alone. With this
# option on, a live view of a battery camera (a dashboard card, the more-info
# dialog, camera.record - anything that asks for the stream) also takes the
# card listing over the session that view holds: no wake of its own, no session
# of its own, and nothing that keeps the session open once the viewer is gone.
#
# Off by default. The listing shares the camera's link with the live picture
# it rides - up to three list requests, the occupancy map and SD_THUMBNAIL_CAP
# pictures - and on a battery camera that link is Wi-Fi out of power save, with
# no measurement yet of what the extra traffic does to the first seconds of a
# view. Read live (see _LIVE_OPTIONS), so changing it needs no reload.
CONF_SD_LIST_ON_VIEW = "sd_list_on_view"
DEFAULT_SD_LIST_ON_VIEW = False

# The least time between two such listings of one camera, counted from the
# moment a listing was last SENT, whatever came of it. A listing that worked
# is already kept for SD_CACHE_TTL_S; this is what bounds the ones that did
# not - a view closed before the camera had answered, a camera that stayed
# silent - which leave the old list in place and would otherwise be retried
# on every view.
SD_RIDE_MIN_INTERVAL_S = 300.0

# How long a session is left alone after it appears before the listing is
# sent down it. The session exists from the end of the handshake, which is
# before the first picture; the viewer is waiting on that picture and nobody
# is waiting on the list.
SD_RIDE_SETTLE_S = 3.0

# --- Playing a recording off the card ----------------------------------------
#
# The models a recording may be played from. Each has played end to end
# (2026-10-27): the A001064 and the A001513 over SDES, the A000088 over DTLS. A
# model nobody has played stays off - its card listing is still shown - until
# one has.
SD_PLAYBACK_MODELS = ("A001064", "A001513", "A000088")

# A battery camera below this charge is not woken to play a recording: a play
# holds it awake for the whole clip (the A001513's are 15 s plus 5 s of
# pre-roll). Unknown charge is allowed - most of the fleet reports none.
SD_PLAYBACK_BATTERY_FLOOR_PCT = 20

# The longest a play may hold a camera, whatever the clip says. The camera's
# reply gives the clip's length (60 s on an A001064, 15 s on an A001513); this
# is the backstop for a reply that never comes or a clip end that is missed.
SD_PLAYBACK_CAP_S = 120.0

# Captured beyond the clip length the camera reports: its pre-roll (1-5 s
# measured) plus slack for a camera that delivers a little slower than real
# time.
SD_PLAYBACK_MARGIN_S = 8.0

# A capture ends this long after the recording stops growing, once anything
# has arrived: the clip ended, or the camera stopped, and waiting longer only
# keeps it awake.
SD_PLAYBACK_IDLE_S = 5.0

# Short of the clip's reported length, a stall is waited out this long
# instead: over the cloud relay an A000088 play stopped arriving twice at the
# same point, ~19 s into a 60 s clip (2026-10-28), and the next play of the
# same clip ran through. Ending on the short idle cut those plays in three.
SD_PLAYBACK_STALL_S = 20.0

# How long a played recording stays in the clip cache. Longer than a cloud
# clip's day: replaying a card recording costs a session and, on a battery
# camera, a wake, where a cloud clip costs one HTTP fetch.
SD_CLIP_MAX_AGE_S = 7 * 24 * 3600

# --- Weak Wi-Fi repair issue (wifi_issue.py) ----------------------------------
#
# Raised per camera when its reported Wi-Fi signal has stayed weak AND its
# live views keep stalling; cleared when either recovers.

# Below this (dBm) a reading counts as weak. Around -75 dBm is where a 2.4 GHz
# link starts dropping the bursts a stream open needs; the usual "poor" line.
WIFI_ISSUE_RSSI_RAISE_DBM = -75

# At or above this (dBm) a reading counts toward clearing. 5 dB over the raise
# threshold, so a signal hovering at the line does not flap the issue.
WIFI_ISSUE_RSSI_CLEAR_DBM = -70

# How long every reading has to have been weak before the issue may be raised.
# The signal is read on the 5-minute attribute poll, so this is about seven
# readings in a row.
WIFI_ISSUE_RSSI_WINDOW_S = 30 * 60

# ... and over at least this many readings, so a poll that was skipped or a
# burst of refreshes cannot stand in for the window.
WIFI_ISSUE_RSSI_MIN_READINGS = 3

# Two refreshes closer together than this (s) are one reading. The cloud's
# signal value carries no time of measurement, so the spacing of the regular
# 5-minute poll is what keeps a forced refresh from counting twice; a minute
# under it, so a poll that runs a little early still counts.
WIFI_ISSUE_RSSI_MIN_SPACING_S = 240.0

# Readings in a row at or above the clear threshold that clear the issue.
WIFI_ISSUE_RSSI_CLEAR_READINGS = 2

# A cold view that waited this long (s) for the camera's publisher counts as
# stalled, whether or not it arrived in the end. A prompt battery open reaches
# go2rtc in 5-13 s; one whose first attempt was abandoned to the retry arrives
# past 45 s (the library's no-media grace alone is 20 s). Only a view whose
# budget is longer than this can be judged, which today is a battery camera's
# 75 s view budget.
WIFI_ISSUE_SLOW_OPEN_S = 30.0

# Stalled views are counted inside this window. A day, because a battery
# camera is opened a few times a day at most.
WIFI_ISSUE_OPEN_WINDOW_S = 24 * 3600

# Stalled views inside the window before the issue may be raised.
WIFI_ISSUE_STALLED_OPENS = 3

# This many prompt views in a row clear the issue (and hold it off).
WIFI_ISSUE_GOOD_OPENS_TO_CLEAR = 3

# --- Busy camera repair issue (busy_issue.py) ---------------------------------
#
# Raised per camera when its stream keeps being refused as busy (the camera's
# viewers are all taken by something else); cleared when it streams again.

# How long a camera keeps a viewer's place after that viewer leaves (s). The
# library's figure, not one measured here: its README says a camera "holds a
# slot for about 120 s after one leaves" and its docs/CI-RUNNER.md that it
# "holds its viewer slot for ~120 s". The same documents also record a PTZ
# A001064 that reopened 8 s after a close (docs/ENVIRONMENT.md,
# AIDOT_BUSY_BACKOFF_S), so this is the wait the issue's text names, the
# longer of the two, and not a promise.
BUSY_ISSUE_SLOT_HOLD_S = 120.0

# The first refusal of an unbroken run has to be this much older than the
# newest before the issue may be raised. Two and a half times the slot hold
# above: a camera can go on refusing for that long after the app that was
# watching it is closed, and that resolves by itself. It is also several of
# the 45 s waits the library gives a camera that still holds a session of the
# library's own that never connected, the other documented cause of a refusal
# (AIDOT_BUSY_RETRY_S in the library's docs/ENVIRONMENT.md).
BUSY_ISSUE_MIN_SPAN_S = 300.0

# ... and the run has to hold at least this many refusals, so that two views
# minutes apart that were each refused once are not a run: one refusal is the
# kind that resolves by itself. After a refusal the library waits 45 s
# (standard models) or 20 s (battery and PTZ models) before it asks again,
# "so the camera can release the sessions it holds" (its docs/CAMERAS.md), so
# a camera somebody is watching here passes this count well before the span.
# With nobody watching, the library lets a busy camera go at its first
# refusal after a 60 s start-up grace, and the count is then reached over two
# or more views. Four is the first refusal and three more, each after such a
# wait or on a later view.
BUSY_ISSUE_MIN_REFUSALS = 4
