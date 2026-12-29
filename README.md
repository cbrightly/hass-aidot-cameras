# AiDot Cameras for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![Release](https://img.shields.io/github/v/release/cbrightly/hass-aidot-cameras)](https://github.com/cbrightly/hass-aidot-cameras/releases)
[![License: MIT](https://img.shields.io/github/license/cbrightly/hass-aidot-cameras)](LICENSE)

A Home Assistant custom integration for **AiDot / Leedarson** Wi-Fi lights **and
cameras** (marketed under the **Winees** brand): live WebRTC video, two-way audio,
PTZ, motion events and notifications, cloud and SD-card recordings in the media
browser, camera controls, and the usual light controls. It is a camera-capable fork
of the upstream lights-only
[AiDot-Development-Team/hass-AiDot](https://github.com/AiDot-Development-Team/hass-AiDot).

The integration is the Home Assistant front end; all device communication lives
in the [`python-aidot-cameras`](https://github.com/cbrightly/python-aidot-cameras)
library, which Home Assistant installs automatically. The library versions a
release accepts are its `requirements` entry in
[`manifest.json`](custom_components/aidot/manifest.json), and each release in
the [changelog](CHANGELOG.md) names the library it requires.

<!--
Hero screenshot slot -- add a PNG at docs/hero.png in this repo, then replace this
whole comment with the line below (it publishes with the repo and renders here):
<p align="center"><img src="docs/hero.png" alt="AiDot cameras on a Home Assistant dashboard" width="760"></p>
-->

## At a glance

**Which cameras.** The model table is kept in one place, the library's
[CAMERAS.md](https://github.com/cbrightly/python-aidot-cameras/blob/main/docs/CAMERAS.md#supported-cameras),
which also has each model's notes; this is its summary.

| Camera | Model id | Power, transport | How well tested |
| --- | --- | --- | --- |
| M3 Pro | `LK.IPC.A000088` (and `A000088-1`) | mains, standard (DTLS) | Live, daily: three units, and every release is validated against them |
| L2 battery camera | `LK.IPC.A001513` | battery, SDES | Live, daily: one unit, including wake and release |
| PTZ | `LK.IPC.A001064` | mains, SDES | Live, daily: one unit |
| Battery cameras | `LK.IPC.A001108`, `LK.IPC.A001360` | battery, SDES | Recognised only: handled as the A001513 is, with no unit to test on |
| Any other camera | other `LK.IPC.*` | SDES | Untested: takes the generic SDES path |

Lights are confirmed on AiDot / Leedarson Wi-Fi bulbs; see
[Supported devices](#supported-devices). Once installed, a camera's model id is
on its device page. If yours is not one of the first three rows, a
[camera report](https://github.com/cbrightly/hass-aidot-cameras/issues/new?template=camera_report.yml)
saying what works and what does not is how the table gets filled in.

**What you need.**

- **Home Assistant 2026.2.3 or newer** (the minimum in [`hacs.json`](hacs.json),
  and the oldest release the tests run against), with HACS: this installs as a
  custom repository. See [Installation](#installation-hacs).
- **An AiDot account** with the devices on it (email address, password,
  country), and a connection to the AiDot cloud: it brokers the handshake of
  every stream.
- **ffmpeg and go2rtc.** Both ship with Home Assistant OS and Container, and
  nothing more needs installing there. On Home Assistant Core with no go2rtc
  program on the `PATH`, the battery and PTZ (SDES) cameras get no live view;
  see [go2rtc: which one the cameras use](#go2rtc-which-one-the-cameras-use).
- **A WebRTC dashboard card** for the live view. The default Picture cards play
  through Home Assistant's HLS dialog and start seconds late; see
  [A fast live view](#a-fast-live-view).
- **For the live view's microphone button** (experimental): Home Assistant
  2026.12 or newer, its **Two-way audio** preview feature switched on, and Home
  Assistant opened over HTTPS. See [Audio](#audio).

**Known limits.**

- **It replaces Home Assistant's built-in AiDot integration**, which is
  lights-only: both claim the `aidot` domain.
- **Nothing streams without the cloud.** The cameras have no RTSP, ONVIF or
  local HTTP endpoint, and opening a stream needs the cloud's signalling. The
  video itself goes over the LAN when the camera is on the same network.
- **A camera serves a limited number of viewers at once**, across every app and
  device, and a session Home Assistant holds is one of them.
- **Battery cameras are woken for every view** and never held warm. A cold
  open is mostly about 3 - 6 s, a wake can take 40 s or more, and the first
  view after a long sleep can show nothing and then work on the next try.
  Sound detection is for mains cameras only.
- **The go2rtc the integration runs itself answers this machine only.** To read
  the cameras from Frigate, an NVR or VLC, install the go2rtc add-on or the
  WebRTC Camera integration; see
  [Your cameras are reachable through go2rtc](#your-cameras-are-reachable-through-go2rtc).
- **Local (LAN) control works only from the account that owns the devices.**
  A member of a shared home is served through the cloud. Live video does not
  use this path; see
  [Local control and which account you sign in as](#local-control-and-which-account-you-sign-in-as).
- **The PTZ (A001064) advertises pan only**, and the move buttons are limited
  to the directions a camera advertises.
- **Firmware updates are reported, not installed**: install them from the AiDot
  app.
- **The microphone button has been measured with test tones and one recorded
  sentence only**; nobody has yet stood at a camera and listened.
- **A BLE hub on the account gets no device**, and the lights behind it are not
  reachable.

The rest are on the wiki's
[Known limitations](https://github.com/cbrightly/hass-aidot-cameras/wiki/Known-limitations)
page, and things that look like faults and are not are under
[Troubleshooting](#troubleshooting).

## Installation (HACS)

> **This replaces the core AiDot integration.** Home Assistant ships a built-in,
> lights-only `aidot` integration. This one claims the same `aidot` domain to add
> cameras, so it overrides the core one, which is why it installs as a HACS
> **custom repository** rather than from the HACS default store.

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=cbrightly&repository=hass-aidot-cameras&category=integration)
[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=aidot)

The first button adds this repository to HACS as a custom repository; the
second starts adding the integration once it is installed and Home Assistant
has restarted. Or do both by hand:

1. In HACS -> (menu) -> **Custom repositories**, add
   `https://github.com/cbrightly/hass-aidot-cameras` with category **Integration**.
2. Search for **AiDot**, **Download** it, then restart Home Assistant.
3. **Settings -> Devices & Services -> Add Integration -> AiDot Cameras**, and
   sign in with your AiDot account (email address, password, country).

Camera streaming needs **ffmpeg** and **go2rtc**. Both ship with Home Assistant
OS and Container, and nothing more needs installing there. The battery and PTZ
cameras need a go2rtc they can publish into, which Home Assistant's own is not,
so the integration runs a second, private one from the same program: see
[go2rtc: which one the cameras use](#go2rtc-which-one-the-cameras-use).

Sign in with the account that **owns** the devices if you want local (LAN)
control: see [Local control and which account you sign in
as](#local-control-and-which-account-you-sign-in-as). Full steps and
prerequisites:
**[Installation](https://github.com/cbrightly/hass-aidot-cameras/wiki/Installation)**.

## Configuration

Everything is under **Settings -> Devices & Services -> AiDot Cameras ->
Configure**, on four pages. The defaults suit most installs.

The interface is available in English, German, Spanish, French, Italian, Dutch
and Portuguese; the option names below are the English ones.

**Live view and connection**

| Option | Default | What it does |
| --- | --- | --- |
| Camera stream port base | 18600 | First local port for standard (DTLS) cameras that do not publish into go2rtc; each camera uses a port in base..base+399. Change only on a conflict. |
| Connection mode | Automatic | **Automatic** offers every path, prefers the LAN and keeps the cloud relay as a fallback. **LAN only** skips the relay for a faster start, but a camera that cannot reach Home Assistant directly will not connect (battery cameras keep the relay regardless). |
| SDES fast connect | on | Skips one handshake wait so SDES cameras start about 4.5 s sooner; the PTZ is excluded automatically. Turn off if a live view drops to a snapshot on a specific camera. |
| Mains camera warm-hold (seconds) | 30 | How long a mains camera's session stays open after the last viewer, so a quick re-view is instant. After that the camera is let go and reconnects on view in about 2.4-3.3 s. `0` never lets go, which keeps one of the camera's viewers in use around the clock (see below). Battery cameras ignore it. |
| Local camera control | off | Sends camera settings over the LAN instead of the cloud for eligible mains cameras, with cloud fallback. Does not affect video. |
| Warm camera sessions at startup | on | Opens each mains camera's session in the background after a restart, so a view in the first minute is warm. With a warm-hold window, a camera nobody opens is let go again after about a minute. |
| Pre-connect on motion | **off** | Opens a mains camera's session when it reports motion, so a live view opened soon after starts warm. Off because a motion notification opens the cloud clip, not a live view, so these sessions mostly streamed to nobody. Mains cameras only. Takes effect without a reload. |

**Audio and recordings**

<p align="center"><img src="docs/images/options-audio.png" alt="The Audio and recordings options page" width="520"></p>

| Option | Default | What it does |
| --- | --- | --- |
| Camera audio gain (dB) | 0 | Volume trim after the library's level normalizer; `0` serves battery and PTZ cameras at the same loudness as an M3 Pro. Installs that saved the old -8 dB default keep it. |
| Publishing, and audio in HLS and recordings | Direct publish, in sync | How each camera reaches go2rtc and how Home Assistant's own HLS dialog (the Picture cards) and `camera.record` get its sound. **Direct publish, in sync** (the default) publishes each camera into go2rtc from the integration's own process, with no ffmpeg process per camera, adds an AAC track for HLS and recordings, and has them read mains cameras' streams straight from this integration with sound and picture on one clock. **...through go2rtc** keeps the AAC track but reads go2rtc's stream; **...no audio in HLS and recordings** drops the AAC track (it costs about 2-3% of one CPU core per streaming camera). The two **ffmpeg** modes go back to an ffmpeg process per standard camera; SDES cameras still publish. See [Audio](#audio) and [go2rtc](#go2rtc-which-one-the-cameras-use). |

**Motion notifications - targets and wording** and **Motion notifications - per
camera**

<p align="center"><img src="docs/images/options-notifications.png" alt="The Motion notifications options page" width="520"></p>

| Option | Default | What it does |
| --- | --- | --- |
| Default notification targets | none | The notify services to send to (for example a phone with the companion app). |
| Cooldown per camera (seconds) | 60 | Further motion from a camera is not sent for this long after a notification; a person detection still gets through a cooldown plain motion started, and a smoke, alarm or glass-break event through any other. `0` disables it. |
| Notification title / message | `{camera}: {event_title}` / `{event_title} detected at {time}` | Placeholders: `camera`, `event`, `event_title`, `time`, `device_id`. |
| Open the clip inside the Home Assistant app (experimental) | off | A tapped notification plays the clip on a page in the app. Off, the tap opens the clip's own link (on an iPhone, in Safari). |
| Send a notification for (per camera) | Off | Off, All, or Person only. Smoke, alarm and glass-break events are sent with either. |
| Targets for this camera | empty | Overrides the default targets for one camera. |

More detail: **[Configuration options](https://github.com/cbrightly/hass-aidot-cameras/wiki/Configuration-options)**.

### go2rtc: which one the cameras use

In the direct-publish modes of **Publishing, and audio in HLS and recordings**
(the default), each camera's video and audio go straight into a go2rtc, H.264 sessions only (an H.265 session keeps
the ffmpeg path). Where they go depends on what is installed:

- **`AIDOT_GO2RTC_API`** names a go2rtc to publish into (see
  [Environment overrides](#environment-overrides)). It comes first.
- **A go2rtc answering on port 1984** (the WebRTC Camera integration or the
  go2rtc add-on) is published into.
- **Otherwise the integration runs its own.** It starts the go2rtc program
  Home Assistant ships (nothing is downloaded) as a second server that
  listens on this machine's loopback only, on two free ports; the cameras
  publish into it and Home Assistant's go2rtc pulls each camera from it. It
  is started once Home Assistant is running, restarted if it exits, and
  stopped with Home Assistant. The log line `go2rtc: publishing to ...` says
  which of the three is in use.
- **Home Assistant's bundled go2rtc is never published into**: its client cannot
  read a published stream, and every WebRTC offer would fail.

An install that has had a go2rtc on port 1984 keeps to it: after a restart
the integration waits five minutes for it before starting its own, so an
add-on that is slow to come up does not lose the cameras. If one appears on
1984 while the integration's own is in use, the cameras move to it at the next
restart of Home Assistant. On its first start after the update that brought
this, the integration does not yet know which kind of install it is on and
waits about a minute, once, from when Home Assistant has started.

The integration's own server cannot be reached from another machine. To read
the cameras from Frigate, an NVR or VLC (see
[Your cameras are reachable through go2rtc](#your-cameras-are-reachable-through-go2rtc)),
install the **go2rtc** add-on or the **WebRTC Camera** integration.

Other programs on the same machine cannot use it either. Its API asks for a
user name and password that the integration makes up at each start, serves
only the two paths the integration calls, and takes no stream that runs a
program; its files are under the configuration directory (`.cache/aidot/`).
go2rtc 1.9.14, 1.9.15 and 1.10.0 enforce those settings (checked with
`scripts/own_go2rtc_check.py`). A go2rtc ignores settings it does not know,
so after each start the integration tests the lock; one that does not hold
is stopped again, said once in the log, and not used.

**With no go2rtc program on the machine** (Home Assistant Core, unless you
installed one on the `PATH`) and nothing on port 1984, standard (DTLS) cameras
keep a local serve that Home Assistant pulls; **SDES cameras (the battery and
PTZ models) get no live view** and open no session, and **Settings ->
Repairs** says so. Put a go2rtc on the `PATH`, or set `AIDOT_GO2RTC_API` to
one you run.

> **Do not point Home Assistant's `go2rtc:` `url:` at the go2rtc the cameras
> publish into** (the go2rtc add-on, Frigate's, or a standalone 1.9.13 or newer).
> Home Assistant cannot read a published stream and reads the whole stream list
> on every WebRTC offer, so every camera's live view would fail. The integration
> detects this and does not publish there: standard cameras are pulled instead
> (without the in-sync HLS audio and the AAC track), SDES cameras are not
> streamed, and **Settings -> Repairs** says so. The WebRTC Camera integration's
> own go2rtc (1.9.9) is older than Home Assistant accepts, so pointing `url:` at
> it makes Home Assistant fall back to HLS for every camera instead.
>
> **Fix on OS or Container:** remove the `url:` line from the `go2rtc:` section
> of `configuration.yaml` and restart; Home Assistant then uses its built-in
> go2rtc and pulls each AiDot camera from the other server. **On Core**, where
> `url:` is required, run a second go2rtc for the cameras and point
> `AIDOT_GO2RTC_API` at it.

## A fast live view

1. **Use a WebRTC dashboard card**, not the default Picture / Picture Glance
   card, which plays through Home Assistant's HLS dialog and its ~20 s buffer so
   every view starts seconds late. See
   [Dashboard cards](https://github.com/cbrightly/hass-aidot-cameras/wiki/Dashboard-cards).
2. **An idle camera takes a moment on its first view** while the handshake
   runs; later views are quick. A slow *first* frame is expected; a slow
   *every* frame almost always means the wrong card.

Time for the camera to start sending video on a **cold** open (the middle 80%
of about 300 cold opens on a live install):

| Camera | Cold open |
| --- | --- |
| mains, standard (DTLS) models | ~2.4 - 3.3 s |
| mains, SDES models (PTZ / spotlight) | ~2.3 - 2.8 s |
| battery (L2) models | ~3 - 6 s, mostly the camera waking |

A **warm** view starts immediately. A mains camera stays warm for the
**Mains camera warm-hold** window (30 s by default) after its last viewer
leaves, then is let go. A camera serves a limited number of viewers at once,
across every app and device, and a session Home Assistant holds is one of them:
held with nobody watching, it can keep the AiDot app or an Alexa screen (Fire
TV, Echo Show) from connecting. Set the window to `0` to hold a camera warm
around the clock anyway; a model that stops sending when unwatched will then
keep reconnecting while idle.

Each mains camera also has a **Warm-hold** setting (a number on its device
page, in seconds) that overrides the window for that camera alone, for example
`0` to keep one camera always warm while the others are let go. It shows the
window the camera uses; until it is changed, and again once it is set back to
the integration-wide value, the camera follows the integration-wide option
(its `follows_integration_option` attribute says which). A change applies from
the camera's next session and does not reload the integration.

**Battery cameras are never held warm** (a held session drains them), so every
view pays the wake, which varies; the view waits it out and gives up after about
a minute if the camera is unreachable. Nothing wakes a battery camera just to
poll it: thumbnails come from the cloud, the periodic sensor refresh skips them,
and they are excluded from the startup warm-up and from pre-connect on motion.
A battery camera streams only while someone is viewing it and stops within
about half a minute of the last viewer leaving (plus Home Assistant's own 30 s
for the HLS dialog).

**Preload camera stream**, in a camera's own settings in Home Assistant, is a
viewer that never leaves. A mains camera with it on is opened after a restart
and stays open around the clock, whatever its warm-hold, so it also keeps one
of the viewers the camera serves in use. A battery camera would
be awake until its battery is empty: the integration switches the option back
off there and says so in the log, though the dialog shows it on until it is
opened again.

## Features

- **Lights**: on/off, brightness, colour (RGBW) and colour temperature.
- **Live video**: WebRTC (via go2rtc) and snapshots, LAN-direct when the camera
  is on the same network.
- **Motion events**: a **Motion** `event` entity (event types motion,
  person, vehicle, package and pet, and for what a camera hears: sound, glass
  break, smoke, alarm and baby cry) for automations, and an **Occupancy**
  binary sensor, which sounds do not turn on. `smoke` is a smoke alarm's T3
  pattern; `alarm` is what the PTZ sends for the T4 pattern of a carbon monoxide
  alarm. A camera listening for alarms is no substitute for one. Binary sensors for **Person detected**, **Vehicle
  detected**, **Package detected** and **Pet detected** (disabled by default)
  turn on for two minutes after an event of that kind. A camera gets the ones
  it has the matching detection switch for, and a battery camera all four until
  its first view, which is when it is asked.
- **Last event picture**: a **Last event** `image` entity per camera with the
  cloud's still of the most recent detection (needs events in the cloud list,
  as the Motion entity does). Showing it does not wake the camera.
- **Motion notifications**: per camera, motion or person only, to the notify
  services you choose, with the camera's picture of what triggered it; a tap
  opens the clip. This path is independent of the AiDot app's own
  notifications: Home Assistant polls the camera's cloud event list, the app
  has its own push channel, and neither turns the other on or off.
- **Recordings in the media browser**, grouped by day:
  - Recordings play as MP4 with AAC audio, in whatever each device decodes
    fastest: Apple devices get the camera's own HEVC (a cold clip starts in
    about 2 s), everything else an H.264 transcode. To keep a clip, use
    **Download** on the clip page (the page a notification opens with "Open
    the clip inside the Home Assistant app" on): it is always an **H.264
    MP4**, which plays on practically any phone, computer or player,
    including Windows, which does not play HEVC without a paid extension.
    A saved clip is named after the camera and the time it was recorded,
    for example `Test_Cam_2026-11-28_09-05-12.mp4`.
  - **Cloud clips** (with a cloud plan).
  - **SD card recordings** on the PTZ (A001064), L2 (A001513) and M3 Pro
    (A000088), listed and playable. The camera sends a clip about as fast as
    it plays, so the first play takes the clip's own length to fetch (capped
    at 2 minutes) and stops the live view meanwhile ("Playing a recording
    from the SD card"). It plays while it is fetched: the picture starts about
    10 s after the camera does, and you can go back to any part that has
    arrived. A cast device, and the clip page in a browser that does not play
    HLS itself (Firefox, for one), get the finished file instead and wait for
    all of it. Replays are instant and card clips stay cached for
    7 days. A fetch can be stopped from the clip page's **Stop fetching**
    button or with `aidot.stop_sd_playback`. A battery camera below 20% charge
    is not woken for one.
  - **Search** finds recordings by camera, kind of event, time and day (a date
    as 2026-12-27, a weekday, "today" or "yesterday"), below the folder it is
    started in: `person yesterday`, `garden 07:`. Every word has to fit; `07:` is
    the hour. The card is searched in the list last fetched, so a search wakes no
    camera. The newest 100 that fit are shown. A search stops after 20 seconds, and
    after the newest 200 cloud events for a word that names no camera or kind of
    event. It needs a Home Assistant whose media browser has a search box.
  - Listing the card needs a camera session, so browsing never opens one. The
    list is refreshed when a pre-warm opens a session (the startup warm-up, the
    re-warm after a card playback, and pre-connect on motion when that is on)
    and by the camera's **Refresh on-device recordings** button. A camera held
    warm opens no new pre-warm, so press the button to see recordings made
    since startup. A camera never listed says "Not listed yet".
  - A battery camera is never pre-warmed, so only the button lists its card,
    unless "List the SD card when a battery camera is viewed" is on (options,
    Live view and connection; off by default): a live view or `camera.record`
    of the camera then also lists its card over the session the view holds,
    without a wake of its own, at most once every 5 minutes.
  - Details: [On-device recordings](https://github.com/cbrightly/hass-aidot-cameras/wiki/On-device-recordings).
- **Wake and sleep**: `aidot.wake` wakes a battery camera ahead of a view or a
  `camera.record` (its wake can take 40 s or more, which a 60 s recording
  otherwise spends waiting; call it about 45 s before). The wake keeps the
  camera awake for `hold` seconds (default 60) with the keep-alive renewals
  the app sends until its live view opens. A later `aidot.wake` replaces the
  hold of an earlier one, and `aidot.sleep` ends it. `aidot.sleep` sends the app's sleep
  request, which the cloud accepts but which, measured on the A001513, does
  not make the camera sleep any sooner: it sleeps on its own about 28 s after
  its last keep-alive either way. To save battery, wake less often. Both are
  refused on a mains camera, and sleep while the camera is streaming.
- **Card recordings in the media browser** with thumbnails for the newest 40,
  fetched from the camera on each listing taken over a live session, and
  `aidot.delete_sd_recording` to delete one (by its media-browser key or its
  start time; the camera must be streaming; cannot be undone). An
  administrator can also delete the recording open in the clip panel
  (`/aidot-clip/<device id>/sd-...`) with its **Delete from card** button.
- **Two-way audio**: `aidot.talk` plays a media clip or URL through the camera
  speaker; no live view needed.
- **Talk from the live view** (experimental): with Home Assistant's
  **Two-way audio** preview feature switched on, the live view's microphone
  button speaks through the camera. See [Audio](#audio).
- **PTZ**: **Move left / right / up / down**, **Zoom in / out** and **Stop**
  buttons, limited to the directions the camera advertises (the PTZ A001064
  advertises pan only), plus the `aidot.ptz` service. The camera must be
  streaming.
- **Detection types**: **Person**, **Vehicle**, **Package** and **Pet detection**
  switches. Those of a battery camera, like its siren, sound, Wi-Fi and SD card
  details, are read while a live view has it awake, so they appear after the first
  view since Home Assistant started. Changing one wakes it.
- **Privacy zones and detection zones**: press **Visit** on the camera's device page
  (administrators) and draw them on its picture, at most four of each. The camera
  itself blacks out a privacy zone, in the live view and in what it records, and
  with a detection zone it looks for people, pets and vehicles only there. The
  camera uncovers its privacy zones for a moment each time the page is opened, as it
  does for the AiDot app. On a PTZ camera a zone stays with the picture when the
  camera turns. Event pictures of an M3 Pro (A000088) may keep showing a new
  privacy zone until the camera restarts. For automations there are `aidot.set_privacy_zones` and
  `aidot.set_detection_zones`, and `aidot.get_zones`, which is not for calling on a
  schedule. Like every action on an entity, they are open to each user who may control
  the camera. If the camera does not confirm its privacy zones, the page says so and the
  log warns that the picture may be uncovered: save them again.
- **Sound detection**: **Sound detection**, **All sound detection**, and one
  switch per detector the camera reports (**Glass break**, **Smoke alarm (T3 /
  T4)**, **Baby cry**, **Dog bark detection**).
- **Siren**: the **Siren** entity sounds it now, for 30 s; **Auto alarm**, **...on
  motion**, **...on person** and **...on glass break** set when the camera
  sounds it itself (each trigger only where the camera reports it).
- **Floodlight**: the **Floodlight** light, **Light when someone appears**,
  **Light brightness** and **Light behavior** (constant or flash), each only
  where it works.
- **Linger duration** (20-50 s): how long a person must stay before the camera
  triggers, to cut false triggers. The app files it under person detection and
  greys it out unless that is on. Earlier releases called it "Light stays on
  for"; it is not the light's on-time.
- **Controls**: **Motion detection**, **Status LED**, **Microphone (audio
  privacy)**, **Auto-tracking**, **Night vision**, **Motion sensitivity**,
  **Speaker volume**, **Watermark** (the timestamp overlay; not on the L2 (A001513), whose
  firmware shows it regardless), **WDR**, **Voice
  prompts**, a per-camera **Camera audio (in HA stream)** switch for SDES
  cameras, and a **Reboot** button. The camera's firmware version shows on its
  device page, and a **Firmware** update entity shows when the AiDot cloud
  has a newer version on offer, and "up to date" when it has none. It only
  reports: install the update from the AiDot app. It stays available while
  the camera is offline or asleep, since the cloud answers for it. Each camera
  but the L2 (A001513), whose firmware ignores it, also takes `camera.turn_off` / `camera.turn_on`,
  the app's live-screen switch: off, it stops streaming and recording until
  turned on. The camera entity itself keeps reading idle, because Home
  Assistant's camera state has no "off"; the camera's **Stream status** sensor
  and its speaker media player read off, so use one of those in an automation
  or a dashboard condition.
- **Battery** on battery cameras, and the **Battery mode** of an L2 (A001513): **Saves
  battery**, as it is shipped, switches the camera's motion detection off below 20 %
  and on again from 51 %; **Always watching** never does; **Custom** also keeps the
  **Clip length** (a person or other detection; motion is always 15 s) and **Pause between
  clips** you set, both disabled by default. A notice in Settings says when a camera
  has paused its detection, or when its battery is flat and only charging wakes it.
- **Card recording** (mains cameras, disabled by default): **Events**, or **All day**, which
  records in files of a minute, records no events on the card, and wears it.
- **Stream status** (diagnostic): why a camera's card is blank. It reads
  streaming, connecting, waking (a battery camera being woken), retrying (an
  open failed or a session ended and the next try is being waited for),
  dormant (given up after repeated sessions without media, until the next
  view), off (the camera's own switch) or idle (nobody is watching). Its
  attributes give why the last session ended and how many attempts have
  failed in a row. **Last connect time** (diagnostic, disabled by default) is
  how long the last successful open took to deliver its first media, in
  seconds. Both stay available while the camera is offline or asleep, which
  is when they are read. Both need a library release newer than 1.3.4.
- **Online** (diagnostic): connected while the AiDot cloud reports the
  camera online, disconnected while it reports it offline (when the camera's
  other entities read unavailable). It reads the flag the camera's regular
  5-minute cloud poll already fetches, so it adds no requests, and it stays
  available while the camera is offline.
- **Diagnostics** (disabled by default): **SD card**, **SD card
  total / used**, **Wi-Fi signal**, **Wi-Fi network**. The SD figures carry no
  unit because the camera does not say what they are. **Download diagnostics**
  also lists any device the integration does not claim (a hub, a plug) under
  `unclaimed`, the library versions in use, and each camera's firmware version
  and the properties its model's profile declares.

Controls appear only where the value can be read back from the device, because
this firmware acknowledges writes it then ignores. Status LED, Voice prompts,
WDR, Watermark, Microphone, Light when someone appears and the Floodlight also
appear only on a model whose cloud profile declares them, as the app's do (so
the L2 has no WDR and the M3 Pro no Voice prompts); a camera whose profile
cannot be read keeps them all.

## Blueprints

Two automation blueprints ship in this repository under
`blueprints/automation/aidot/`. HACS installs the integration only, not
blueprints, so import the ones you want by URL: **Settings -> Automations &
scenes -> Blueprints -> Import blueprint**, paste the URL, **Preview**, then
**Import blueprint**. They need Home Assistant 2024.10 or newer. An imported
blueprint is not updated with the integration; use **Re-import blueprint** in
its menu after an update that changes it.

- **Wake a battery camera, then record**:
  `https://github.com/cbrightly/hass-aidot-cameras/blob/main/blueprints/automation/aidot/prewake_record.yaml`

  On a trigger of your choice (a time by default) it calls `aidot.wake`, waits
  a lead time (45 s by default), records with `camera.record` for a set length
  to a set file, and then optionally calls `aidot.sleep` (which, as above, does
  not shorten the camera's own 28 s wind-down). For battery cameras;
  on a mains camera the wake and the sleep are refused and logged, and the
  recording is still made. The folder of the file must be one Home Assistant
  may write to (the media folder, or one under `allowlist_external_dirs`).
- **Notify with a snapshot on detection**:
  `https://github.com/cbrightly/hass-aidot-cameras/blob/main/blueprints/automation/aidot/detection_snapshot_notify.yaml`

  When a camera's **Motion** event entity fires for a kind you chose (motion,
  person, vehicle, package, pet), it saves a `camera.snapshot` and sends it to
  a notify action with your title and message, with a cooldown and optional
  extra conditions. The built-in **Motion notifications** (see
  [Features](#features)) need no automation, carry the camera's own picture of
  the event and open the clip on a tap, so prefer them unless you need a
  condition (only when away, only at night), a kind they do not offer, or
  extra notification data. Use one or the other per camera, or each detection
  is announced twice. The snapshot is a live frame only while the camera is
  streaming; otherwise it is the camera's latest cloud event picture,
  refreshed at most every 5 minutes.

- **Notify when a battery camera runs low**:
  `https://github.com/cbrightly/hass-aidot-cameras/blob/main/blueprints/automation/aidot/battery_low_notify.yaml`

  When a camera's **Battery** sensor falls below a threshold (20% by default)
  and stays there for a delay (10 minutes by default), it sends a notification
  with your title and message. Choose the camera's **Charging** sensor as well
  and nothing is sent while it is charging. It fires once per crossing; a low
  reading after the sensor was unavailable notifies again only after a day. The
  level comes from the AiDot cloud, updated when the camera wakes, so it moves
  in steps; no camera is woken for it.

## Audio

- **Live WebRTC views** carry the camera's own G.711 audio, untranscoded.
- **Home Assistant's HLS dialog** (opened by the Picture and Picture Glance
  cards) **and `camera.record`** accept only AAC. In every mode of
  **Publishing, and audio in HLS and recordings** except the "no audio" ones
  (the default included), the library publishes its own AAC track, timed from
  the camera's audio clock and lined up with the picture from the first
  seconds, for cameras that publish directly (every SDES camera, and standard
  cameras in the direct-publish modes). Without it, that dialog is silent but
  at the right speed, as it is for a camera whose audio is mu-law.
- **In sync** (the default mode) has the HLS dialog and recordings read the
  stream straight from this integration. Through go2rtc, a
  recording that joins a running stream can have its sound up to about 0.75 s
  behind the picture; in sync, measured offsets were within 0.1 s. The stream
  is served only on the Home Assistant host, with a fresh secret each start
  that Home Assistant masks in its logs. Battery cameras are not in sync
  (they read go2rtc's stream, as their lossy link rarely gives the clean
  keyframe the in-sync stream needs).
- **Two-way audio** (talking to the camera) works regardless of the card.
- **The microphone button on the live view** (experimental; Home Assistant
  2026.12 or newer). Home Assistant has two-way audio as a preview feature:
  switch on **Two-way audio** under **Settings -> System -> Labs**, reload
  this integration or restart Home Assistant, and open Home Assistant over
  HTTPS (a browser gives a plain `http://` page no microphone). A camera's
  WebRTC live view then has a microphone button, and what you say plays
  through the camera's speaker over the session you are watching, the way a
  clip does. The button is a switch: press it to talk, and again to stop.
  - It goes through the integration's own go2rtc (see
    [go2rtc: which one the cameras use](#go2rtc-which-one-the-cameras-use)),
    so it takes the go2rtc program Home Assistant OS and Container ship.
    Where the cameras publish into another go2rtc (the add-on's, the WebRTC
    Camera integration's), the integration starts its own beside it just for
    this: whoever can open a stream that takes a microphone can speak
    through the camera, and those servers usually answer the whole network,
    so the part that takes the audio is kept on a server only this machine
    can reach. Nothing changes on the other server.
  - The button is shown and plays nothing where that cannot be done: no
    go2rtc program on the machine (Home Assistant Core),
    `AIDOT_GO2RTC_MANAGED=0`, a camera with an **orientation** set in its
    settings, a standard camera that Home Assistant pulls with no go2rtc in
    between, or Home Assistant's `go2rtc:` `url:` pointing at the server
    the cameras use.
  - The HLS dialog has no button; Home Assistant offers it over WebRTC only.
  - What has been measured so far is test tones and one recorded sentence.
    An A000088 plays the tones, as picked up by its own microphone. With a
    second camera in earshot as the listener, a battery A001513 plays every
    tone in one piece and the PTZ A001064 with breaks of about 0.1 s, and
    the sentence, spoken through the button in Chromium, was heard whole
    from both, 1.7 to 2.7 s late. A battery camera can send a steady tone
    back to the viewer; the sentence did not come back. Nobody has yet
    stood at a camera and listened.
  - With the preview feature off, nothing about a camera's stream changes.
    `AIDOT_CARD_TALK=0` keeps the cameras out of it with the feature on.
- **Each camera's speaker is a media player** (`media_player.<camera>_speaker`).
  `tts.speak`, Assist announcements and the media browser (audio only) play
  through it, by the same path as `aidot.talk`; it reads Playing while it
  speaks. Its volume is the camera's speaker volume, on cameras that report
  one.
- **Clips over `https`**: a clip from Home Assistant itself plays whatever
  certificate Home Assistant has, as long as the address is the one under
  **Settings -> System -> Network**. From ffmpeg 9 on, a clip from any other
  `https` address needs a certificate the machine trusts.

## Your cameras are reachable through go2rtc

The cameras themselves do not speak RTSP. Each is registered as a go2rtc stream
named `aidot_` plus the first twelve characters of its device id (the exact
list is in go2rtc's `/api/streams`):

```
rtsp://<the host running go2rtc>:8554/aidot_<id12>
```

This needs a go2rtc other machines can reach: the go2rtc add-on, the WebRTC
Camera integration's, or one named by `AIDOT_GO2RTC_API`. The server the
integration runs itself when there is none listens on loopback only (see
[go2rtc: which one the cameras use](#go2rtc-which-one-the-cameras-use)).

Point Frigate, an NVR or VLC at it and you get the camera without a second cloud
connection or a second session on the camera: everything pulling from go2rtc
shares the integration's one session. A stream carries media only while the
camera has a live session: while something reads it (Frigate or an NVR
pulling from go2rtc counts as a viewer, so it keeps the camera streaming for as
long as it reads) and for the warm-hold window after, or around the clock for a
mains camera with a warm-hold of `0`.

**By default go2rtc serves it to anyone who can reach it, with no password.**
go2rtc can require credentials; in `go2rtc.yaml`:

```yaml
rtsp:
  listen: ":8554"
  username: "someone"
  password: "something-long"
api:
  listen: ":1984"
  username: "someone"
  password: "something-long"
```

The URL is then `rtsp://someone:something-long@<host>:8554/aidot_<id12>`.
Verified against go2rtc 1.9.14 (the version Home Assistant 2026.9 and 2026.10
ship; 2026.11 and later ship 1.9.15, not re-checked here): no or wrong
credentials from another machine get `401`. **go2rtc exempts loopback**, so
test from a different machine. Alternatively bind go2rtc to loopback or
firewall the port. The integration's own local serve is loopback only, and the
library warns if decrypted media is ever served on another address.

## Standard cameras' certificates

Standard cameras (M3 Pro, A000088) encrypt their media with DTLS, and nothing
the cloud sends says which certificate the camera should present. With a
camera library that pins per camera (the release after 1.4.x), each standard
camera's certificate is learned instead: the first one it presents is
recorded, and once the same certificate has come back on 3 connections in a
row it is pinned. From then on a connection that presents any other
certificate is refused. A camera whose certificate changes from one session to
the next is never pinned, keeps streaming as before, and logs a warning that
its certificate cannot be pinned.

The pins are kept in Home Assistant's storage (`.storage/aidot_dtls_pins`), so
a restart does not start the learning again. **Download diagnostics** shows
each camera's pin as `dtls_pin`: the first 8 hex digits of the fingerprint,
how many connections in a row presented it, and whether it is enforced.

When a pinned camera presents a different certificate, its live view stays
dark and **Settings -> Repairs** names the camera. A factory reset, a firmware
update or a replacement camera is the usual cause; another device on the
network answering in the camera's place is the one to rule out. If you reset,
updated or replaced the camera, choose **Submit** on the repair to trust the
new certificate: the pin is dropped, and the camera's next connection learns
the certificate again. The repair clears by itself once the camera streams.
**Download diagnostics** still shows the last refusal afterwards, as
`dtls_pin_last_refusal`: when it happened (UTC), how many refusals there have
been and when the camera streamed again. It holds no certificate and no
address, and is kept until Home Assistant restarts or the camera leaves the
account.

With the 1.4.x library none of this applies: the certificate is accepted with
a warning in the log, as before.

## Troubleshooting

**Always update first**: many past reports were bugs already fixed; the
[CHANGELOG](CHANGELOG.md) says which. The full list is on the
**[Troubleshooting](https://github.com/cbrightly/hass-aidot-cameras/wiki/Troubleshooting)**
wiki page.

- **A battery camera's first view after a long sleep shows nothing, then works
  on the next try.** Expected: a deeply asleep camera sometimes acknowledges and
  never starts the stream. The attempt is abandoned and retried (after about
  20 s if the camera has gone quiet). Repeated failures are worth a bug report,
  unless a repair says the camera has a weak Wi-Fi signal: then the camera or
  its access point needs moving.
- **SDES cameras (battery, PTZ) have no live view; standard cameras work.**
  There is no go2rtc they can publish into: nothing answers on port 1984 and
  the integration could not run its own (the log says why, in a line
  starting `go2rtc: this integration's own server`); see
  [go2rtc: which one the cameras use](#go2rtc-which-one-the-cameras-use).
- **Every camera's live view fails, and the log shows `Field "url"` /
  `Producer` from `go2rtc_client`, or a repair says Home Assistant's go2rtc
  reads the server the cameras publish into.** Your `go2rtc:` `url:` points at
  that server; see the note under
  [go2rtc](#go2rtc-which-one-the-cameras-use).
- **Live view buffers like HLS.** Use a WebRTC card, and check a go2rtc is
  reachable (above). Without one a standard camera falls back to HLS.
- **Every live view dropped to HLS at once, and the log shows `go2rtc: add
  stream 'aidot_...' failed http=400` for every camera.** go2rtc's
  `go2rtc.yaml` lists a stream twice (`mapping key ... already defined`), which
  makes go2rtc 1.9.9 reject every registration; a repair issue names it. Stop
  go2rtc, delete the second copy of the duplicated `aidot_...:` block, start
  go2rtc. This integration never writes two registrations at once, which is
  what tears the file.
- **Live view plays in slow motion.** Update to 2.30.4 or later. An AAC copy of
  the camera audio with stretched timestamps made players crawl; do not add an
  `ffmpeg:...#audio=aac` source to the streams yourself
  ([why](https://github.com/cbrightly/python-aidot-cameras/blob/main/docs/CAMERAS.md#an-aac-transcoding-source-makes-every-player-crawl)).
- **A camera's live view stays blank, and a repair says the camera is busy.**
  Every viewer the camera serves at once is taken by something else, usually
  the AiDot app or an Alexa screen. Close its live view there, wait about two
  minutes, then open it here again; the repair clears once the camera streams.
- **A camera connects but the picture stays blank.** Its media is usually not
  reaching Home Assistant, most often because of network isolation (a separate
  VLAN, or AP/client isolation). If it shares the Home Assistant LAN, set
  **Connection mode** to **LAN only**. See
  [Troubleshooting](https://github.com/cbrightly/hass-aidot-cameras/wiki/Troubleshooting#camera-connects-but-the-picture-stays-blank-no-video).
- **The PTZ's HLS view or recording is blank in the in-sync mode, while the
  live view works.** The camera answered in H.265 despite the H.264 pin (about
  one open in seven); such a session is re-opened up to twice (log: `sent video
  payload type 97 against an offer pinned to 96 ... re-opening`). The next
  session is normally fine.
- **The SD card list is old or says "Not listed yet".** Press the camera's
  **Refresh on-device recordings** button.
- **A light cannot be controlled locally.** If its address is outside every
  network Home Assistant is on (another subnet or VLAN), local login cannot
  reach it; after enough failures **Settings -> Repairs** names the light and
  address. It clears once a local login succeeds or the light is removed. Also
  check [which account you sign in as](#local-control-and-which-account-you-sign-in-as).

### Reading the health line

Every live session logs one INFO line a minute under
`aidot_cameras.camera.health`:

```
camera <id>: health 20s: packets=1686 (84.1/s) lost=0 (0.0%) stall=0.0s path=direct viewers=present
```

- **The link is lossy**: `lost` climbs (DTLS cameras; SDES cameras recover loss
  by retransmission and report `bytes` instead).
- **The picture froze**: `stall` climbs while `lost` stays 0; the camera stopped
  sending. A DTLS session with no video for 30 s is re-opened on its own; an
  SDES camera gets a nudge first.
- **Nobody was watching**: `viewers=absent` past the idle window, after which
  the session is released. `unknown` means the go2rtc could not be asked.
- `path=relay` means the media rides the vendor's relay, normal for a camera on
  another subnet. DTLS cameras' lines also carry `frames`, `resent`,
  `keyframes` and `max_keyframe_gap`. The interval is `AIDOT_HEALTH_LINE_S`
  (`0` turns it off). Field details are in the
  [library README](https://github.com/cbrightly/python-aidot-cameras#reading-the-health-line).

### Environment overrides

Rarely needed, and off the supported path:

| Variable | Effect |
| --- | --- |
| `AIDOT_GO2RTC_API` | The API URL of a go2rtc to publish into (e.g. `http://<host>:1984`), instead of the one on port 1984. Home Assistant's bundled go2rtc is never published into. |
| `AIDOT_GO2RTC_RTSP_PORT` | The RTSP port of that server. Default 8554; a malformed value logs a warning and falls back to 8554. |
| `AIDOT_GO2RTC_MANAGED` | `0`: never run the integration's own go2rtc (the live view's microphone button then plays nothing). `1`: publish into it even when a go2rtc answers on port 1984. Unset: publish into it only when none does. |
| `AIDOT_CARD_TALK=0` | No microphone button on the cameras' live views, even with Home Assistant's two-way audio preview feature on. |
| `AIDOT_VIDEO_DECODER` | Force a decoder by name, or `hwaccel:<method>` (e.g. `hwaccel:videotoolbox`). Otherwise each candidate must decode a sample on your machine, and the fastest measured wins. |
| `AIDOT_DISABLE_HWACCEL=1` | Keep to software decoding. |
| `AIDOT_SERVE_PORT_BASE` | The first local serve port, for an entry that has not saved the option of the same name. The option wins. |
| `AIDOT_DTLS_PIN_LEARN=0` | Do not learn or pin standard cameras' certificates (see [Standard cameras' certificates](#standard-cameras-certificates)); each is accepted with a warning, as with the 1.4.x library. |
| `AIDOT_DTLS_PINNED_FP` | Pin every standard camera to this one `sha-256` fingerprint instead of each camera's learned one. Suits only cameras that share a certificate. |

The publish mode and the H.264 pin (always on) are not environment variables: each entry hands its
own to the library client it creates, so two accounts keep their own settings
and nothing is written to Home Assistant's environment. The library's
variables for them (`AIDOT_DIRECT_PUBLISH`, `AIDOT_PUBLISH_AAC`,
`AIDOT_HLS_DIRECT_TS`, `AIDOT_SDES_VIDEO_PT`) have no effect here; use the
option.

## Supported devices

Confirmed on AiDot / Leedarson Wi-Fi bulbs and the **M3 Pro (A000088)**, **L2
battery (A001513)** and **PTZ (A001064)** cameras; other models should work.
A BLE hub on the account (a B1 Plus, say) gets no device or entities, and the
lights behind it are not reachable through this integration. Full entity list:
**[Supported devices](https://github.com/cbrightly/hass-aidot-cameras/wiki/Supported-devices)**.
Camera models, transports and test status are in one table in the library's
[CAMERAS.md](https://github.com/cbrightly/python-aidot-cameras/blob/main/docs/CAMERAS.md#supported-cameras),
summarised [at the top of this page](#at-a-glance).

A device added to the AiDot account appears in Home Assistant within about 5
minutes when the account has a camera (each camera's regular cloud poll fetches
the account's device list and notices it) and within 30 minutes when it has
none. A device removed from the account goes at the next full device-list
refresh: every 6 hours with a camera, every 30 minutes without, or at once on
a reload.

## Local control and which account you sign in as

Devices accept local (LAN) control **only from the account that owns them**.
Signed in as a member of a shared home, everything still works through the
cloud, but local control never engages: the cloud hands a shared member a
complete device list, credentials included, and the device then refuses the
login. **So if "Local camera control" is on and nothing happens, check the
account first.** A secondary login (made so the integration does not contend
with the phone app over a rotating token) controls everything through the cloud
and never logs in locally. Live video does not use this path. Per-model refusal
codes: [Known limitations](https://github.com/cbrightly/hass-aidot-cameras/wiki/Known-limitations).

## Documentation

The **[Wiki](https://github.com/cbrightly/hass-aidot-cameras/wiki)** is the full reference:

- **Getting started**:
  [Installation](https://github.com/cbrightly/hass-aidot-cameras/wiki/Installation) |
  [Configuration options](https://github.com/cbrightly/hass-aidot-cameras/wiki/Configuration-options) |
  [Supported devices](https://github.com/cbrightly/hass-aidot-cameras/wiki/Supported-devices)
- **Cameras**:
  [Overview](https://github.com/cbrightly/hass-aidot-cameras/wiki/Cameras) |
  [Dashboard cards](https://github.com/cbrightly/hass-aidot-cameras/wiki/Dashboard-cards) |
  [PTZ control](https://github.com/cbrightly/hass-aidot-cameras/wiki/PTZ-control) |
  [Two-way audio](https://github.com/cbrightly/hass-aidot-cameras/wiki/Two-way-audio) |
  [Cloud recordings](https://github.com/cbrightly/hass-aidot-cameras/wiki/Cloud-recordings) |
  [On-device recordings](https://github.com/cbrightly/hass-aidot-cameras/wiki/On-device-recordings)
- **Using it**:
  [Automation examples](https://github.com/cbrightly/hass-aidot-cameras/wiki/Automation-examples) |
  [Services reference](https://github.com/cbrightly/hass-aidot-cameras/wiki/Services)
- **Help**:
  [Troubleshooting](https://github.com/cbrightly/hass-aidot-cameras/wiki/Troubleshooting) |
  [Known limitations](https://github.com/cbrightly/hass-aidot-cameras/wiki/Known-limitations) |
  [FAQ](https://github.com/cbrightly/hass-aidot-cameras/wiki/FAQ)

## License

MIT -- see [LICENSE](LICENSE). This integration is not affiliated with or endorsed
by AiDot or Leedarson; it is community-maintained and provided as-is.
