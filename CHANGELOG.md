# Changelog

## [Unreleased]

## [2.59.2]

**What you will notice:** talking to a camera on weak Wi-Fi has fewer holes.

Requires python-aidot-cameras 1.13.1.

### Changed
- A talk to an L2 (A001513) or an outdoor pan-tilt camera (A001064) sends each packet twice, so
  a lost one is not missed. About 11 kB/s more while talking.

### Fixed
- **A camera that records all day was said to have an empty card** when its card had been looked
  up during a live view, which asks for motion recordings only. The folder now says to press
  "Refresh on-device recordings".

## [2.59.1]

Requires python-aidot-cameras 1.13.0.

### Removed
- **The Watermark switch of an L2 (A001513).** It did nothing: the camera shows the time in the
  picture also when it is off, by a fault of its firmware. Other models keep the switch.

## [2.59.0]

**What you will notice:** the picture of an M3 Pro (A000088) comes 0.6 s sooner.

Requires python-aidot-cameras 1.13.0.

### Changed
- The library connects to an M3 Pro faster, and asks it for the picture at once.
- A camera that go2rtc 1.11.0 pulls has about 9 s to start, not 5. Cameras published to go2rtc,
  the usual way, are not concerned.

### Fixed
- **A search for a time only, like "07:", took 4 s**, as it went through all events of the week.
  It asks for that part of each day now and takes less than a second.

## [2.58.0]

**What you will notice:** a search in the media browser takes about a second.

Requires python-aidot-cameras 1.12.0.

### Fixed
- **A search in the media browser took up to 20 s**, and then left out older recordings. The
  cloud is now asked as the app asks it: all cameras in one list, newest first, and only the
  days, cameras and kind of event that the words name. Most take a second.
- **A search for a person missed those who also tripped a linkage**, as such an event is titled
  "Sensor trigger alarm".
- A busy day of cloud recordings opens sooner: its pages are fetched four at a time.

## [2.57.1]

**What you will notice:** switches and settings of a camera are done as soon as it answers,
where each took 8 s, and a light that is off no longer shines that long when its
brightness is changed.

Requires python-aidot-cameras 1.11.1.

### Fixed
- **With ffmpeg 9 a card recording stopped loading** where its sound begins after silence, as
  that of a night clip does. Home Assistant itself still has ffmpeg 8.
- **Home Assistant stood still for up to a second during a search** of cameras that record
  round the clock on their card.
- **A recording was not converted in software** when the ffmpeg that has the hardware encoder
  had been removed: one off the card was not kept, and a cloud clip did not play.

## [2.57.0]

**What you will notice:** a page to draw privacy and detection zones on, a search in
the media browser, and a notice in Settings when a battery camera has stopped watching.

Requires python-aidot-cameras 1.11.0.

### Added
- **Privacy and detection zones**, drawn on the camera's picture: press **Visit** on the
  camera's device page (administrators). A privacy zone is blacked out by the camera itself.
  With a detection zone it looks for people, pets and vehicles only there. At most four of
  each. For automations: `aidot.get_zones`, `aidot.set_privacy_zones` and
  `aidot.set_detection_zones`.
- **Search in the media browser**, for a camera, a kind of event, a time, and a day by its
  date, its weekday, "today" or "yesterday". The SD card is searched in the list last
  fetched; no camera is woken.
- **A notice when a battery camera has stopped watching**: in its battery saving mode an
  A001513 switches its motion detection off below 20 % and on again from 51 %, while the
  switch goes on reading "on"; with a flat battery only charging wakes it.
- **Battery mode** of an A001513, with "Always watching" for one that does not pause
  its detection. **Clip length** and **Pause between clips** are there disabled.
- **Card recording** of a mains camera, events or all day, disabled: all day records no
  events and wears the card.
- **Detection, automatic siren, sound detection, Wi-Fi and SD card details of a battery
  camera**. They are read while a view has it awake, so they appear after its first
  view, and it is never woken for them.

### Changed
- A battery camera that says its battery is flat is not woken again and again by a view.

### Fixed
- **Light brightness turned the floodlight on**, while it read "off". The light is put out
  again unless it was on. It can be lit for up to about 8 seconds while the level is set.

## [2.56.0]

**What you will notice:** the next recording off a PTZ's or battery camera's card starts
almost at once after one has ended, and many more recordings have their picture.

Requires python-aidot-cameras 1.10.0.

### Changed
- **The next recording off the card starts at once** on the PTZ (A001064) and the battery
  camera (A001513): in about 0.4 s after one has ended, where the camera had to be
  connected to again for each, 3 to 6 s and longer from sleep. The connection is kept for
  20 s after a recording, 8 s on a battery camera. A live view that is opened meanwhile
  takes the camera at once, and it is not kept while somebody is watching live.
- **Refresh on-device recordings** brings the pictures of the newest 60 recordings, not
  15 (still 15 on a battery camera), and the list is there before them. A picture that is
  held is not fetched again.

## [2.55.1]

**What you will notice:** a person seen during an alarm or beside a car is reported, `stop`
stops the PTZ, a light switched on by hand keeps its automation, and an announcement a
camera does not play is an error and not a success.

Requires python-aidot-cameras 1.9.2.

### Changed
- **Person, vehicle, package and pet sensors** turn on for every kind an event names. A
  car with somebody beside it was only a car.
- **Siren, Wi-Fi, SD card and sound detection entities** of a mains camera are back
  about 3 minutes after a restart. They came one kind every 5 minutes, the last after
  about 25.
- **"Preload camera stream" is switched back off on a battery camera**, with the reason
  in the log. It is a viewer that never leaves, and Home Assistant also starts it at
  every restart, so it kept the camera awake until its battery was empty.

### Fixed
- **`aidot.ptz` with `stop` did not stop a pan with a `duration`**: the camera went on
  for the rest of its time.
- **A person during a smoke, alarm or glass-break event did not turn on Person detected
  or Occupancy** (2.55.0).
- **No notification of a person for a minute after a mere sound**, such as a dog's bark
  (2.55.0). A person now gets through that cooldown, as through one a motion started.
- **The full-resolution switch did nothing while a view was still kept warm**, and could
  leave the player without a picture. Switching it ends the session that runs, and the
  next view has the other picture.
- **Refresh on-device recordings** asked the camera for the last day twice, lost the
  hourly folders when the camera did not answer for them, and did not say when their
  list was cut short.
- **Package detection is gone from the M3 Pro (A000088).** The camera answers with the
  setting and accepts a change, and forgets it: the switch went back to off within
  minutes. The PTZ keeps it.
- **Volume up and volume down on a camera's speaker did nothing** (2.55.0). Each now
  goes to the next of its five steps.
- **A light turned on by hand switched `Light when someone appears` off for good.** The
  cameras do not need that. If yours is off and you want it, switch it on once more.
- **After another login on the account**, such as the AiDot app's, a siren or setting
  changed in the app and a battery camera's motion showed only with the next poll, until
  Home Assistant was restarted.
- **A camera could be "busy" right after Home Assistant crashed or was restarted.**
- `AIDOT_SDES_MAIN_STREAM` counts again for a camera whose full-resolution switch was
  never used.
- **A talk or announcement the camera refused was reported as played**, and its first
  words could be lost on the PTZ and the battery camera. On the PTZ it could have short
  breaks.
- **A setting changed just as a battery camera's view closed could be lost.**
- **A battery camera's first view after a login elsewhere could fail.**
- **Home Assistant's "Preload camera stream" did nothing for the live view after a
  restart** of Home Assistant or a reload, and logged `Unexpected error registering
  WebRTC provider`. The option was applied once, before the camera had a stream. It is
  now applied when the start-up warm-up has the camera's stream up, tried again if the
  camera brings no picture, and applied again when go2rtc is reloaded. Mains cameras
  only.
- **The live view's microphone button will keep working when Home Assistant's
  two-way audio leaves Labs.** The integration asked Labs alone, which then answers
  "off", and the button would have played nothing. Nothing changes until then.
- **`aidot.talk` and the camera's speaker will keep working with ffmpeg 9** on a Home
  Assistant opened over `https` with a self-signed certificate, or one for another
  name. ffmpeg 9 refuses those. The check is off for Home Assistant's own address
  alone, the one in its network settings; clips from any other address are checked as
  ffmpeg does by default.
- **The siren read "off" after 32 s** when something else had started it for longer.

## [2.55.0]

**What you will notice:** a smoke or carbon monoxide alarm, breaking glass, a crying
baby or a loud sound that a camera hears is reported as that, not as motion. The
battery camera (A001513) no longer offers an "off" that did nothing.

Requires python-aidot-cameras 1.9.0.

### Added
- **Full-resolution live view** for the PTZ (A001064) and the battery camera (A001513):
  a switch for each camera, off by default. Their live view has always been the
  smaller of the camera's two pictures. The full one is H.265, which many browsers
  cannot play, and it takes effect the next time the view is opened. In Home
  Assistant's own player: 2560x1440 and 2560x1920 (2026-12-27).
- **`aidot.ptz` takes a `duration`** and pans on for that long. One call without it is
  still one small step. Its speed, and every direction but left and right, are ignored
  by the PTZ (A001064) itself; the service says so now.
- **Recordings a camera makes round the clock** are in the media browser: the
  **Refresh on-device recordings** button also asks for the last day's, and each day
  has a folder for every hour of them. A card in a camera that records continuously
  looked almost empty before. Read in the firmware; not yet tried on a camera set to
  record continuously.
- **The SD card sensor** also says when the card needs formatting or cannot be used.
- **Upside-down picture**, a switch for a camera mounted that way.
- **Automatic light duration** (30, 60 or 90 s), where the camera reports one, and night
  vision in **colour** on the PTZ.
- **The siren takes a `duration`**, in steps of 30 s.

### Changed
- **What a camera hears has its own event types**: `sound`, `glass_break`, `smoke`,
  `alarm` and `baby_cry` on the Motion event entity. They were all `motion`. An
  automation that listens for `motion` and wants these too has to name them.
  Smoke, alarm and glass-break notifications are also sent for a camera set to
  "Person only", and are not held back by the cooldown of another kind. Sounds no
  longer turn Occupancy on.
- **Speaker volume has the camera's five steps.** 5 and 100 used to sound the same.
- **A setting the camera refuses is an error** and no longer shown as done.
- **The snapshot blueprint** offers the new kinds, all chosen by default. An
  automation made from it before keeps its own list: open it and add them.

### Removed
- **`camera.turn_off` and `camera.turn_on` on the battery camera (A001513).** Its
  firmware accepts the setting, answers that all is well and does nothing: Home
  Assistant showed the camera off while it went on detecting and recording. Its
  Motion detection switch is what stops it.

### Fixed
- **The siren went on reading "on" after its 30 s.**
- **Signing in again or reconfiguring** no longer leaves a warning about this integration
  in Home Assistant's log.
- **A view closed again while the one before it was winding down** still opened the
  camera, for nobody.
- **Deleting a card recording is checked.** The camera answers the same whether or not
  it deleted anything, and that was taken for success.
- **Night vision "on" and "off" were swapped**, on every camera: "on" held the day
  picture and "off" the black and white one with the infrared light. An automation
  that had been written round it has to be turned about.
- **The All sound detection switch** always read on, and pressing it either way switched
  that detector off and its level to 0. If you used it, set the level again in the
  AiDot app.
- **Closing a view of a PTZ or battery camera ends it in the camera at once**, not up to
  20 s later: the viewer place is free again and a battery camera can sleep.
- **A setting changed in the AiDot app** shows when the camera reports it, not up to
  5 minutes later.

## [2.54.1]

**Check your cameras:** if you ever switched **Motion detection** on from Home
Assistant, the camera may have it off. After this update switch it on once more, and
look at the setting in the AiDot app.

Requires python-aidot-cameras 1.8.1.

### Fixed
- **The Motion detection switch, and `camera.enable_motion_detection`, switched
  detection off when they were to switch it on**, on every model. The switch read
  "on" for up to 5 minutes and then went back to "off". Switching it off always
  worked.
- **Live views with go2rtc 1.11.0.** That version lists a camera that publishes to
  it differently, and the integration no longer saw that the camera was there: by
  its timers a first view takes about 18 s (74 s with a battery camera) to appear,
  and opening a camera that somebody is already watching ends both views. Found by
  reading go2rtc's source and confirmed against 1.11.0 itself with a test
  publisher, not with a camera. It affects installs whose
  cameras publish to a go2rtc of that version: the go2rtc add-on, or a
  version of the WebRTC Camera integration that brings it. 1.10.0 and older are not
  affected. The integration's own go2rtc is also set up for 1.11.0's way of reading
  a camera that is pulled.

## [2.54.0]

**What you will notice:** a recording on a camera's SD card starts to play 10 to
20 s after you open it, not after the minute it takes to fetch, and the rest
arrives while you watch. Its picture no longer stands still for seconds at a time.

Requires python-aidot-cameras >=1.8.0,<1.9.

### Added
- **A card recording plays while it is still being fetched.** The camera sends a
  recording about as fast as it plays, and until now nothing was shown before all
  of it had arrived and was converted. The media browser now plays what there is
  and the rest as it comes, and you can go back to any part that has arrived.
  On a Raspberry Pi 5 with the cameras (2026-12-26) recordings of a PTZ camera
  (A001064) and a battery camera (A001513) began 9 to 13 s after they were opened,
  the battery camera's waking included, and a PTZ camera's night clips in Safari and
  on Apple devices 14 to 21 s; a night clip took 81 s before. Night clips were
  played from Home Assistant in Chrome and by Apple's own player to their end
  without a pause. An M3 Pro's (A000088) has not been tried: none here had one on
  its card.
  - The finished clip is kept for replays (7 days) and downloads as before. In
    browsers other than Apple's it is there as soon as the recording has arrived,
    as it is made of what was played and not converted a second time.
  - If the camera stalls, playing waits for it. If the fetch is stopped or fails
    halfway, what arrived plays to its end.
  - Two people who open the same recording share one fetch.
  - Cast devices get the finished file as before. So does the clip page
    (`/aidot-clip/...`) in a browser that does not play HLS itself; there it
    still waits for the whole recording.
  - What is played this way is kept in `.cache/aidot/clips/hls` and removed 10
    minutes after its last use, when the integration is unloaded and when Home
    Assistant starts.

### Fixed
- **Recordings off a PTZ or battery camera's card lacked pictures.** The library
  asked the camera for keyframes while it played, and each time it left out
  everything up to its next one: a one-minute night clip stood still for up to
  4 s four times, and a battery camera's 15 s clip had half of its pictures and
  sound. It does not ask any more. A clip kept from before the update is fetched
  again when you next open it.

### Changed
- **`AIDOT_SDES_NACK`, one of the library's environment variables, does nothing
  any more.** If it is set, the library logs one warning.

## [2.53.0]

**What you will notice:** night recordings off a PTZ camera's card play with
most of their sound. Battery cameras on weak Wi-Fi start with a whole picture,
and an M3 Pro (A000088) that connects without one is asked again much sooner.

Requires python-aidot-cameras >=1.7.0,<1.8.

### Fixed
- **A night recording off a PTZ camera's card plays with its sound.** The
  camera sends such a recording four times faster than it was made and stops
  the sound with the picture, a quarter of the way in. The library now goes
  back for the rest. Two one-minute clips came with 44 and 49 s of sound, where
  they had about 14 s. The first play of a night clip takes 60 to 70 s to fetch,
  about as long as a daytime one, where it took 15 s; replays come from the kept
  copy as before. A clip played before this update keeps its old copy for up to
  7 days. The first few seconds stay without sound, and there are short gaps
  near the end.
- **A battery or PTZ camera on weak Wi-Fi starts with a whole picture.** Its
  first picture reached the viewer damaged when packets were lost, and on every
  start the first few hundredths of a second were dropped, so the view waited
  for a later picture. On an A001513 with a weak link that was so in 6 of 6
  starts before and in none of 12 now.
- **An M3 Pro that connects and sends nothing costs less time.** Now and then
  one of these cameras does that. It was given 21 s and then 30 s more; now it
  is asked again after 8 s, and the picture should be there about 18 s after the
  view was opened. A start that loses one packet is 1 s late, not 3.

### Changed
- **`AIDOT_SDES_DEDUP`, one of the library's environment variables, does nothing
  any more.** If it is set, the library logs one warning.

## [2.52.0]

**What you will notice:** an M3 Pro (A000088) whose live view stopped for a few
seconds about every 20 s no longer does that. When one of these cameras does
drop its connection, the picture is back in about 3 s, where it took 5.

Requires python-aidot-cameras >=1.6.0,<1.7.

### Fixed
- **An A000088 no longer drops out 20 s into a view.** Some of these cameras
  also offer network addresses that never answer. The library then streamed
  over the one that works without telling the camera so, and the camera gave up
  after 19.5 s, every time. This is the library's 1.6.0: with the old and the
  new behaviour in turn on three cameras, 13 of 48 sessions were cut off before
  and none of 45 now.
- **A camera that reopens its connection keeps its stream in go2rtc.** Home
  Assistant's go2rtc used to wait out 5 s before it asked for the stream again,
  and a view opened directly on the go2rtc the cameras publish into froze until
  it was reopened. On a camera made to drop its connection the picture was away
  for 3.2 to 3.5 s, where it was 5.1 s. A000088 only: battery and PTZ cameras
  reopen as before.

### Changed
- **The log says when another client uses the same AiDot login.** Two programs
  on one login (a second Home Assistant, a script) can push each other off the
  AiDot message service about once a second, and nothing said so. Three lost
  connections within 30 s now log one warning.
- **Fourteen of the library's `AIDOT_*` environment variables do nothing any
  more.** Each still set logs one warning that says what replaced it; the
  library's changelog lists them. No option of this integration is affected.

### Removed
- **`AIDOT_SERVE_RELAY` does nothing any more.** The library's serve relay,
  which this integration kept off since 2.9.14, is gone. Streams are served as
  before. If you had set the variable, unset it: the library logs one warning
  while it is there.

## [2.51.1]

**What you will notice:** nothing on an install that works today. A talk
through a battery or PTZ camera that is cancelled while it starts no longer
plays on, and two rare faults around the integration's own go2rtc are closed.

Requires python-aidot-cameras >=1.5.15,<1.6.

### Fixed
- **A talk cancelled while it is starting is stopped.** With the camera
  already being viewed, the audio could play on after whatever started it had
  gone. This is the library's 1.5.15, which also finishes two of 2.51.0's
  talk fixes: for a camera whose media comes through the library's own relay
  the command that opens the speaker still went astray, so the talk was not
  heard after all, and a command that failed to leave Home Assistant could
  hold back every later one of that view. Those two were found by review and
  tested on loopback; neither has been seen on a camera here.
- **The integration's own go2rtc is never started without its configuration,
  or kept without its check.** If its configuration file had been deleted
  (somebody clearing `.cache`) and the server then exited, it was started
  again with no file, which go2rtc takes as "listen everywhere, no password",
  for up to 15 s at a time. The file is now written again first. And if the
  disk was full when it started, the check that it keeps its API to this
  integration was skipped. Found by review; not seen on an install.
- **The busy-camera repair comes back when another account hides it.** With
  one camera in two AiDot accounts, unloading one account's entry removed the
  repair while the other was still being refused.

### Changed
- **2.50.1's note that a talk does not come back as an echo was wrong.** On
  2026-12-23 one battery A001513 played three test tones in one piece, and
  all three came back through its own microphone, one of them only as an
  overtone; the first test had looked at each tone's own pitch alone. The PTZ
  A001064, measured for the first time, played all three with one or two
  breaks of about 0.1 s and sent none back.
- **The microphone button has been pressed in a real browser.** Chromium 156
  on Home Assistant 2026.12.3, with a recorded sentence as its microphone,
  twice on one battery A001513 and twice on the PTZ A001064: a second camera
  heard the sentence whole each time, 1.7 to 2.7 s after it was spoken, and
  neither camera sent it back. Nobody has yet stood at a camera and listened.

## [2.51.0]

**What you will notice:** a camera that keeps refusing Home Assistant's
stream because all of its viewer places are taken now says so under
Settings -> Repairs. A camera that streams and talks today behaves as before.

Requires python-aidot-cameras >=1.5.14,<1.6.

### Added
- **A camera that stays busy says so in Settings -> Repairs.** A camera serves
  a limited number of viewers at once, and with all of them taken by something
  else (the AiDot app, an Alexa screen, another program connected to the same
  camera) it refuses Home Assistant's stream as busy. The only sign was the
  **Stream status** sensor's "Camera busy" attribute, so the camera looked
  broken. A repair now names the camera and says what to do, once at least 4
  stream requests in a row have been refused as busy with 5 minutes or more
  between the first and the last. One refusal is normal and raises nothing,
  and neither does a battery camera that is asleep or waking, a camera that is
  switched off, or one the cloud reports offline. It clears when the camera
  streams again. The "about 2 minutes" the repair says a camera can keep a
  viewer's place after that viewer leaves is the library's documented figure,
  not something measured for this release.

### Fixed
- **A talk on a battery or PTZ camera that did not start is no longer
  reported as started.** This is the library's 1.5.14 and it covers the
  microphone button, `aidot.talk` and the speaker media player. The command
  that opens the camera's speaker could fail to go out and the talk was
  still reported as started, its audio sent at a speaker that never opened.
  The command is now sent again, and the library reports a talk whose
  command never goes as failed. A talk also reaches a camera
  whose media comes through the library's own relay, where it was sent and
  never heard. Both were found by reading the code and tested on loopback;
  neither has been seen on a camera here, and no talk was played for this
  release.
- **A packet the library could not read no longer ends a battery or PTZ
  camera's stream.** Two malformed packets, from any sender on the network
  that could reach the camera-facing port, each stopped the stream until it
  was reopened. Such a packet is now dropped. Never seen from a camera.

## [2.50.1]

**What you will notice:** speaking through a battery or PTZ camera (microphone
button, `aidot.talk`, the speaker media player) plays in one piece and does not
come back as an echo. Views nobody talks through are unchanged.

Requires python-aidot-cameras >=1.5.13,<1.6.

### Fixed
- **What is said through a battery or PTZ camera plays in one piece, and
  does not come back as an echo.** This is the library's 1.5.13 fix and it
  covers every way of speaking through these cameras: the live view's
  microphone button, `aidot.talk`, and the speaker media player. The camera
  was sent audio only while something was being said; the vendor's app sends
  silence the rest of the time, and the camera turns out to need that. Once
  a view has been talked through, the integration now keeps that silence
  going until the view's session ends. Views nobody talks through are
  unchanged. `AIDOT_SDES_TALK_FILL=0` restores the old stream.
  Measured 2026-12-20 on one battery A001513 through the microphone button's
  path, with a second camera's microphone in earshot as the listener and
  three 2 s tones 3 s apart in one view. Before: every tone was played, each
  as about 1.2 s of tone, a hole of 0.2 to 0.5 s, and then its last half
  second; and two of the three came back to the viewer through the camera's
  own microphone. Now: each tone in one piece and none came back. Not
  measured on the PTZ A001064, which is spoken through the same way.
- **2.50.0's note that a battery A001513 played one of two short talks was
  wrong.** It was read from the camera's own microphone, and that camera
  cancels what its own speaker plays out of what its microphone sends - on
  some talks and, before this release, not on others. Heard by a second
  camera, every talk was played.

## [2.50.0]

**What you will notice:** battery and PTZ cameras get a live view on a stock
Home Assistant OS or Container with no go2rtc add-on (an install that has one
is not changed), and the live view can talk through the camera (experimental).

Requires python-aidot-cameras >=1.5.12,<1.6.

### Added
- **Battery and PTZ cameras stream on a stock Home Assistant, with nothing
  else to install.** These cameras can only publish their stream into a
  go2rtc, and Home Assistant's own cannot take a published stream, so an
  install without the go2rtc add-on or the WebRTC Camera integration had no
  live view for them and a repair saying so. The integration now runs a
  second, private go2rtc from the program Home Assistant OS and Container
  already ship: the cameras publish into it and Home Assistant's go2rtc pulls
  each camera from it. It listens on loopback only, on two free ports, starts
  once Home Assistant is running, is restarted if it exits and stops with
  Home Assistant. Nothing is downloaded. Checked with the go2rtc Home
  Assistant 2026.12 ships (1.10.0) and with 1.9.14 and 1.9.15
  (`scripts/own_go2rtc_check.py`).
  - **An install that has a go2rtc on port 1984 is not changed.** That
    server is still used first, and after a restart the integration waits
    five minutes for it before starting its own, so a slow add-on does not
    lose the cameras. `AIDOT_GO2RTC_API` still comes before both. On the
    first start of this version nothing is known yet about the install, so
    the integration waits about a minute, once, from when Home Assistant
    has started; a battery or PTZ camera viewed in that minute says in the
    log that it is waiting.
  - The integration's own server cannot be reached from another machine; to
    read the cameras from Frigate or an NVR, keep or install a go2rtc add-on.
  - **Its API is the integration's alone.** Loopback is shared with every
    other program on the machine, and go2rtc's API can define a stream that
    runs a program, rewrite the server's configuration and restart it. So
    the server is started with a user name and password made up for each
    run and asked of loopback callers too, with only the two API paths the
    integration calls, and with no program allowed as a stream's source, the
    way Home Assistant locks its own. After each start the integration asks
    without the password and asks for a path that was not allowed; a go2rtc
    that answers either (an old one ignores settings it does not know) is
    stopped and not used, with one warning. 1.9.14, 1.9.15 and 1.10.0 hold
    the lock. Its configuration and pid files
    are under the configuration directory (`.cache/aidot/`), not the shared
    temporary directory.
  - On cameras (2026-12-14, Home Assistant 2026.12.2 on Home Assistant OS,
    go2rtc 1.10.0, six cameras of three models): with the WebRTC Camera
    integration disabled the integration waited its five minutes, started
    its own go2rtc, and all six cameras were then viewed through it over
    WebRTC. One battery camera sent no media on its first attempt and
    streamed on the library's retry. The server listened on 127.0.0.1 only,
    answered 401 without the password, did not serve `/api/config` or
    `/api/exit` with it, and neither credential appeared in Home
    Assistant's log.
  - `AIDOT_GO2RTC_MANAGED=0` switches it off; `=1` uses it even beside a
    go2rtc on port 1984.
- **The live view's microphone button talks through the camera**
  (experimental). Home Assistant 2026.12 has two-way audio for cameras as a
  preview feature. With **Two-way audio** switched on under **Settings ->
  System -> Labs**, every camera's WebRTC live view gets the button, and what
  is said plays through the camera's speaker over the session being watched,
  as an `aidot.talk` clip does. It takes Home Assistant opened over HTTPS
  and the camera on a go2rtc (the add-on's, WebRTC Camera's or the
  integration's own); reload the integration or restart after switching the
  feature on.
  - How it gets there: a camera's stream on the integration's own go2rtc
    has a second source that only takes audio, and Home Assistant's go2rtc
    is given that stream's address with a return channel. With the preview
    feature off neither is done, and a camera's stream is defined as before.
  - **A go2rtc other machines can reach is never given that source.**
    Whoever can open a stream that has it can speak through the camera, and
    an add-on's go2rtc usually answers the whole network with no password.
    Where the cameras publish into such a server (the add-on's, WebRTC
    Camera's, or the one `AIDOT_GO2RTC_API` names), the integration also
    starts its own, loopback-only go2rtc and gives it a stream that reads
    the camera from the other server and has the audio source; Home
    Assistant's go2rtc reads the camera there. The other server, and
    whatever else reads it, sees no change. This takes the go2rtc program
    Home Assistant OS and Container ship: without it, or with
    `AIDOT_GO2RTC_MANAGED=0`, the button is shown and plays nothing.
  - No return channel for a camera with an **orientation** set in its
    settings (Home Assistant reads that one through ffmpeg), nor where Home
    Assistant's `go2rtc:` `url:` points at the server the cameras use.
  - A talk whose audio is no longer being played (the session carrying it
    went away) is ended after 3 s, so the next press starts a new one.
  - Checked without a camera (`scripts/card_talk_check.py`): a browser's
    microphone (headless Firefox), offered the way Home Assistant's player
    offers it, arrives at the integration through go2rtc 1.10.0, the one Home
    Assistant 2026.12 ships, with an A-law and with a mu-law camera; releasing
    the button stops the audio. go2rtc 1.9.14 and 1.9.15 carry it the same
    way as the cameras' go2rtc, and all three carry it through the
    arrangement beside a reachable go2rtc.
  - On cameras (2026-12-14, Home Assistant 2026.12.2, a tone sent the way
    the card sends a microphone: 4 s, a pause of 3 s, 3 s). Two runs: one
    with the audio source on the server the cameras publish into, and one on
    this version through the arrangement beside a reachable go2rtc (the
    WebRTC Camera integration's, 1.10.0), where that server was checked to
    hold nothing that takes audio. In both, Home Assistant offered two-way
    audio and the tone was sent. An A000088's own microphone picked the tone
    up from the camera's speaker at the start of each talk. A battery
    A001513 played one of the two talks in each run, about 2 s late (the
    first in one run, the second in the other); why the other was not heard
    is not known. The PTZ A001064's microphone does not pick up its own
    speaker, as with `aidot.talk`; in the first run it was told to start and
    stop its speaker for each talk. Nobody has yet stood at a camera and
    listened.
  - `AIDOT_CARD_TALK=0` switches it off.
  - Home Assistant Core has no go2rtc program unless you install one: there
    the repair stays, and now also says the integration could not run its
    own.

### Fixed
- **A view opened just as a camera's idle time runs out no longer stops a
  few seconds in (library 1.5.12).** The library asks go2rtc who is watching
  at most every 10 s, and let a camera go on an answer from before the view
  began: the picture stopped and the stream had to be opened again. Measured
  2026-12-14 on an A000088, twice out of twice, with a view opened 8 s before
  the two minutes ran out. It now asks once more, at that moment, before
  letting the camera go.
- **A clip sent to a camera's speaker ends when the session carrying it
  closes (library 1.5.12).** `aidot.talk`, `tts.speak` and an announcement
  waited for the clip to finish, and a closed session plays no more of it, so
  the action sat out its full length, up to 5 minutes, and held the camera's
  speaker for that long.

## [2.49.4]

Requires python-aidot-cameras >=1.5.10,<1.6.

### Fixed
- **A camera that only waited its turn is no longer counted as a stalled
  view for the weak Wi-Fi repair.** The library lets a few cameras open at a
  time, so on a dashboard that opens several cold battery cameras together
  the later ones wait behind the first. That wait was timed as part of the
  camera's own start, and three such "stalls" in a day on a camera with a
  low signal raised the repair. The time a camera spends queued is now left
  out (library 1.5.10 reports it).
- **A session that runs through ffmpeg no longer fails to start because of
  a port clash (library 1.5.10).** That is an SDES camera's (battery, PTZ)
  view in either ffmpeg publishing mode, and the playback of a card recording
  on one. The ports given to ffmpeg were only checked on loopback; when
  another session held the same number on another address, or the next port
  up, ffmpeg exited at once and the session waited for its retry. The default
  publishing mode has no ffmpeg in a live view and was not affected.
- **Stopping a stream while a failed open is still cleaning up takes effect
  at once, and a serve cancelled twice still lets the camera go (library
  1.5.10).**
- **A device another integration also uses is no longer deleted when its
  camera or light leaves the AiDot account.** On Home Assistant before
  2026.10 a device can belong to several integrations (one that registered
  the same MAC address, say). The whole device was removed, and the other
  integration's entities on it with it. This integration is now only detached
  from such a device; one that is its alone is removed as before.
- **Clips and card recordings no longer fail to transcode after a reload or a
  setup that had to be retried.** The hardware encoder check is shared by
  every clip, and unloading the entry (or a first refresh that failed at
  start-up) while it ran cancelled it for all of them, so each clip request
  was dropped until the check had finished by itself, or until Home Assistant
  restarted. The check now runs on, and a check that was cancelled anyway is
  asked again by the next clip, which meanwhile encodes in software.
- **Card recording thumbnails stay when a refresh brings none.** Pressing
  "Refresh on-device recordings" replaced the pictures already shown with
  whatever that listing got, which is nothing when the thumbnail request times
  out. A picture already held for a recording still on the card is now kept,
  as it already was for a listing taken over a live view.
- **A second `aidot.wake` replaces the first one's hold, and `aidot.sleep`
  ends it.** Each wake started its own keep-alive renewals for `hold`
  seconds, so repeated wakes renewed the camera several times over, a shorter
  hold changed nothing, and the renewals went on after a sleep request. One
  hold runs per camera now: the latest wake's.
- **One camera speaking no longer holds up the other cameras' speakers.**
  Playing through a camera's speaker (`tts.speak`, an announcement) made
  every other speaker's actions, and volume changes, wait until the clip
  ended, up to 5 minutes. Cameras now speak at the same time; two clips sent
  to the same camera still play one after the other.
- **The README no longer says a camera that is switched off reads "off".**
  Home Assistant's camera state is only idle, streaming or recording, so the
  camera entity keeps reading idle after `camera.turn_off`. The camera's
  **Stream status** sensor and its speaker media player read off; use one of
  those in an automation or a dashboard condition.

## [2.49.3]

Requires python-aidot-cameras >=1.5.8,<1.6. Documentation only; no code
changes.

### Changed
- **The README has My Home Assistant install buttons.** One adds this
  repository to HACS as a custom repository; the other starts adding the
  integration once it is installed and Home Assistant has restarted. The
  manual steps are still there.

## [2.49.2]

Requires python-aidot-cameras >=1.5.8,<1.6.

### Fixed
- **A camera reached by two routes no longer streams garbage (library
  1.5.8).** A camera behind a second router (a mesh node or extender in router
  mode) can deliver its media twice, over the relay and a NAT path. The second
  copy was passed on still encrypted, which showed as decode errors, broken
  pictures and doubled, clipped audio. It is now dropped.
- **A battery camera's refused keep-alive is noticed (library 1.5.8).** A
  renewal counts as accepted only on a successful reply that says so, and the
  public address the cloud reports is fetched again when the credentials are
  rebuilt.
- **A light login or encoder probe that fails late is no longer logged as an
  ERROR by asyncio.** On Python 3.14 (Home Assistant 2026.10 and later) a
  light's LAN login that failed after the 10 s wait for it had given up, and
  a hardware encoder probe that failed after the clip waiting on it was
  cancelled, were each also logged by asyncio itself as "Error doing job: ...
  exception in shielded future". Neither is shielded any more; both still run
  to the end, and their failures are handled as before.

## [2.49.1]

Requires python-aidot-cameras >=1.5.7,<1.6.

### Fixed
- **M3 Pro cameras no longer send their video twice (library 1.5.6 and
  1.5.7).** The library kept asking the M3 Pro for keyframes, which it never
  makes on request: it keeps its own 3 s rhythm and answers each request by
  re-sending everything since its last keyframe, which was then thrown away.
  That doubled or more the video coming from the camera and was the "resend
  bursts" behind the "no frame to publish" warnings. The library no longer
  asks: periodic, start-of-session, stall and packet-loss requests are all off
  by default on these cameras. Measured on three M3 Pros, re-sent frames went
  from 38-50% to 0, with keyframes still every 3 s.

### Changed
- **CI enforces the quality scale.** Every module must keep at least 95% test
  coverage and pyright strict must report no errors, so the platinum claim
  cannot drift unnoticed.

## [2.49.0]

Requires python-aidot-cameras >=1.5.5,<1.6.

Every module of the integration now has over 95% test coverage and passes
strict type checking, which is what the platinum quality scale it claims asks
for. No behaviour changes come from that work beyond the fix listed below.

### Added
- **A device that left the account can be deleted.** Devices that leave the
  AiDot account are removed on the next refresh - except one you had
  disabled, which was skipped and then stayed with no way to delete it. Its
  device page now offers Delete. Home Assistant refuses it for the account
  itself and for anything the account still has (it would only come back).
- **`camera.enable_motion_detection` and `camera.disable_motion_detection`
  work**, and the camera's `motion_detection` attribute shows the camera's
  real setting. They drive the same setting as the Motion detection switch,
  and a camera that refuses the change says so.
- **Charging sensor on battery cameras.** A binary sensor that is on while
  the camera reports it is charging, as the app's charging icon does. It
  comes from the cloud device list the integration already refreshes, so it
  never wakes the camera. It appears on cameras that report charging (the
  A001513), once they have, and never on mains cameras. Needs
  python-aidot-cameras with `CameraStatusData.charging`; with an older
  library there is simply no sensor.
- **Blueprint: notify when a battery camera runs low.** When a camera's
  Battery sensor stays below a threshold (20%, for 10 minutes by default) it
  sends a notification, once per crossing, and never while the camera's
  Charging sensor (optional) is on. Import URL in the README.
- **Each camera's speaker is a media player.** `tts.speak`, Assist
  announcements and the media browser (filtered to audio) can now play
  through a camera, by the same path as the `aidot.talk` action: the media
  is resolved, transcoded to 8 kHz mono and streamed over the camera's audio
  channel. The player reads Playing while it speaks and Off while the camera
  is switched off; volume is the camera's speaker volume, where the camera
  reports one. `aidot.talk` is unchanged.

### Fixed
- **A card recording that fails after the player has left is logged once.**
  On Python 3.14 (Home Assistant 2026.10 and later) a card fetch that failed
  after the player had gone was logged twice, once as an ERROR by asyncio
  itself. The playback view no longer shields the fetch, and the fetch still
  runs to the end for the next play.
- **A cloud request that cannot connect is logged as a warning.** While the
  internet or DNS was down, the light library logged "async_get ClientError:
  Cannot connect to host ..." as an ERROR on every device-list fetch, so once
  per camera poll for as long as the outage lasted, though the next poll
  retries it. It is now a WARNING. An outage that lasts is still reported as
  before: the camera's or account's refresh fails with an error and its
  entities go unavailable. TLS and certificate failures, and every other
  error from the light library, are still ERRORs.

## [2.48.0]

Requires python-aidot-cameras >=1.5.4,<1.6.

### Fixed
- **A camera is told to close a session the integration gives up on (library
  1.5.4).** An open that was cancelled or failed left the camera holding a
  viewer slot until its own timeout, so the AiDot app or a reopen could be
  refused for a while. The camera is now told to close the session.
- **Battery cameras are released on time across reopened views (library
  1.5.4).** The no-viewer window started again with each reopened session, so
  a battery camera nobody was watching could be kept awake longer than set.
- **Fewer stream start errors on the in-sync HLS path (library 1.5.4).** Home
  Assistant's stream could start on a keyframe it could not decode and log
  "Error muxing first keyframe". It now starts only on one it can.
- **A PTZ or battery view is no longer pulled away by a snapshot (library
  1.5.4).** An older SDES session kept nudging the camera after a newer one
  had taken its media.
- **Camera opens recover better from a cloud blip (library 1.5.4).** A
  cancelled broker lookup counts as a failed one, and the public address a
  fallback misses is fetched again in the background.
- **Cameras are stopped when Home Assistant shuts down.** Home Assistant does
  not unload integrations when it stops, so a restart left every camera's
  session open and each camera kept a viewer slot until its own timeout ran
  out. The cameras are now stopped on Home Assistant's stop event the same
  way an unload stops them, all at once and for at most 10 s in total, so a
  camera that does not answer cannot hold the restart up. One INFO line reports how
  many cameras were stopped and how long it took.

### Added
- **An Online sensor per camera.** A diagnostic connectivity binary sensor
  reads connected while the AiDot cloud reports the camera online and
  disconnected while it reports it offline, so an automation can act on a
  camera dropping off without watching for its other entities going
  unavailable. It reads the flag the camera's 5-minute cloud poll already
  fetches (no new requests) and stays available while the camera is offline.
- **New devices appear within minutes.** A camera or light added to the
  AiDot account only appeared at the next device-list refresh, which runs
  every 6 hours. Each camera's 5-minute cloud poll already fetches the
  account's full device list (shared through a 60 s cache), so a device in it
  that is not set up yet now triggers that refresh at once: on an account with
  a camera a new device appears within about 5 minutes, and the only extra
  traffic is one more device-list fetch when a new device is found. A fetch
  is 3 requests with one home (the homes, each owned home's devices, the
  product details). An account with no camera has no such poll, so its
  device-list refresh runs every 30 minutes instead of every 6 hours: about
  6 requests an hour instead of 3 every 6 hours.
- **A warm-hold window per mains camera.** Each mains camera has a
  **Warm-hold** number (seconds, configuration) that overrides the
  integration-wide "Mains camera warm-hold" option for that camera, for
  example `0` to keep one camera always warm while the others are released.
  Until it is changed, and again once it is set back to the option's value,
  the camera follows the option, which works as before. The windows are kept
  in the integration's options, apply from the camera's next session and do
  not reload the integration. Battery cameras get none: they are never held
  warm.

## [2.47.2]

Requires python-aidot-cameras >=1.5.3,<1.6.

### Fixed
- **Stalled battery cameras no longer hold up the other cameras' streams
  (library 1.5.3).** Two battery cameras that were slow to wake or never sent
  video could hold every other camera's stream open back for over a minute.
  A battery camera now gives its place back after 20 s and carries on.
- **Two routine light-library messages are logged as warnings, not errors.**
  Light discovery logged "Error occurred: [Errno 101] Network unreachable" as
  an ERROR on every broadcast while a network interface was briefly down, for
  example just after the host rebooted, and a cloud request answered "Please
  login again." logged an ERROR though the token refresh that follows fixed
  it. Both are now WARNINGs. Only those messages are changed (the discovery
  one for network or host unreachable or down); every other error from the
  light library is still an ERROR.
- **The clip cache is no longer in Supervisor (Home Assistant OS) backups.**
  Played event clips and card recordings were cached in `aidot_clips` in the
  configuration directory, up to 512 MiB, and every backup included them. The
  cache now lives in `.cache/aidot/clips`, which Supervisor backups skip;
  backups made by a Home Assistant Core install without the Supervisor still
  include `.cache`. On setup the clips left in `aidot_clips` are deleted, and
  the folder with them if nothing else is in it; clips are fetched again when
  next played.
- **A camera's old stream stops when the integration reloads.** With a
  camera's "preload stream" option on, reloading the integration left the old
  camera entity's stream running against the address it was made with. On the
  in-sync HLS path that address goes away with the reload, so Home Assistant's
  stream worker logged "Connection refused" for that camera every few minutes
  until Home Assistant restarted. The stream is now stopped with its entity,
  and a stale stream the integration drops is stopped even when preload is on.

## [2.47.1]

Requires python-aidot-cameras >=1.5.2,<1.6.

### Fixed
- **A cancelled stream no longer breaks the token refresh other cameras are
  waiting on (library 1.5.2).** When several cameras needed a new token at
  once and one of them gave up mid-refresh, the others could fail with an
  error or wait forever, quietly stopping another camera's stream. They now
  carry on, and take the refresh over if the one doing it was cancelled.
- **A battery camera's refused keep-alive is noticed (library 1.5.2).** The
  renewal that keeps a battery camera awake during a view was taken as
  accepted whatever the cloud answered. A stale token is now refreshed and the
  renewal retried once, and a refusal is logged as a WARNING, once per run of
  refusals.
- **A stream that fails to open no longer leaves a handler behind (library
  1.5.2).** An open that failed early left its message handler on the shared
  cloud connection, more likely since a busy camera goes dormant. It is now
  removed whenever an open fails.
- **A light call that sets brightness and a colour applies both.** Only one of
  brightness, colour temperature or RGBW was sent per call, in that order of
  preference, so a scene or an action that set a bulb's brightness and colour
  together changed the brightness and dropped the colour. Each one given is
  now sent, the colour first and the brightness last.
- **A refused token on a camera poll tries the stored login before asking
  you to sign in again.** A camera's five-minute poll that found both tokens
  gone started reauthentication at once, though the account refresh already
  tries the stored login first and usually gets a new token. The camera poll
  now does the same, polls once more, and starts reauthentication only if
  that fails.
- **Reauthentication no longer fails after a background re-login.** When the
  stored login was used to get a new token, the entry's saved data was
  replaced with the login reply, which has no country, so a later
  reauthentication form failed with a KeyError. The new token is now merged
  into the saved data, and the country and other saved settings stay.
- **A camera or light that leaves the account stops being polled.** Its
  coordinator was dropped but never shut down, so a removed camera went on
  being polled every five minutes until Home Assistant restarted, logging an
  update failure each time. It is now shut down when the device goes, as an
  unload does.
- **The camera actions stay available while the integration is retrying or
  waiting for you to sign in.** `aidot.talk`, `aidot.ptz`, `aidot.wake`,
  `aidot.sleep`, `aidot.stop_sd_playback` and `aidot.delete_sd_recording`
  were registered by the camera platform, so they disappeared whenever the
  entry was not loaded - while it retried its setup with the cloud
  unreachable, or waited for reauthentication - and an automation calling
  one failed with "action not found". They are now registered once when the
  integration starts. Names, fields and behaviour are unchanged.

## [2.47.0]

Requires python-aidot-cameras >=1.5.1,<1.6.

### Added
- **Download a clip as an H.264 MP4 that plays anywhere.** The clip page has
  a Download button. A play still gets whatever the device decodes fastest -
  the camera's own HEVC on Safari and the iPhone, iPad and Mac apps, about 2 s
  for a clip not cached yet - but a file saved from an Apple device was that
  HEVC, which Windows does not play without a paid codec extension. Download
  always gets the H.264 transcode (made on demand, as Chrome and Android
  already got it), served as a file to save. Cloud clips and SD card
  recordings alike. The page says while a download is being prepared and
  shows the reason if there is nothing to save yet. A download never fetches
  a recording from the camera's card: one no longer cached answers "play it
  again, then download it". Nothing about playback changes, and no play
  waits for it.

- **Diagnostics keeps the last refused DTLS certificate.** The repair issue
  for a refused certificate clears itself once the camera streams again, and
  after that only a log line showed it had happened. Each camera in the
  diagnostics download now has `dtls_pin_last_refusal`: when the last refusal
  happened (UTC), how many there have been and when the camera streamed
  again. Times and a count only, kept until Home Assistant restarts or the
  camera leaves the account.

### Changed
- **An unwatched mains camera is let go after 30 s instead of held for good.**
  The **Mains camera warm-hold** default was 0 (never release), and the
  start-up warm-up opened every mains camera after each restart, so Home
  Assistant held a session on every mains camera around the clock with nobody
  watching. A camera serves a limited number of viewers at once across every
  app and device, so that session could keep the AiDot app or an Alexa screen
  (Fire TV, Echo Show) from connecting. The default is now 30 s after the last
  viewer leaves, as counted by go2rtc (Frigate or an NVR reading from go2rtc
  counts, and keeps the camera streaming while it reads). A view after that
  reconnects in about 2.4-3.3 s. The start-up warm-up still runs, and a camera
  it warmed that nobody opens is let go after about a minute.
  An installation whose options were saved while the default was 0 keeps 0;
  set **Mains camera warm-hold** under the streaming options to 30 (or any
  positive number of seconds) to get the new behaviour, or leave it at 0 to
  keep cameras warm around the clock.

- **A busy camera nobody is watching is let go (library 1.5.1).** With every
  one of a camera's viewer slots taken (the AiDot app, an Alexa screen), the
  stream kept asking the camera for a session every 20-45 s, and took it back
  the moment the other viewer let go. With **Mains camera warm-hold** above 0
  and nobody watching in Home Assistant, it now stops asking until the next
  view.

- **A saved clip is named after the camera and its time.** Every clip
  downloaded as `clip.mp4`, so a second one overwrote the first or became
  `clip (2).mp4`. A clip is now named like
  `Test_Cam_2026-11-28_09-05-12.mp4`: the camera's name in Home Assistant
  and the time it was recorded, in Home Assistant's time zone. The name is
  built only from the device registry and a time the clip's signed link
  carries, reduced to ASCII letters, digits, `_` and `-`; nothing from the
  cloud or the request reaches the header verbatim. Links issued before this
  (in notifications already sent, or saved media browser shortcuts) still
  play, named after the camera alone.

### Fixed
- **Standard cameras keep connecting with cryptography 51 (library 1.5.1).**
  cryptography 51 is built on OpenSSL 4.1, whose larger DTLS 1.3 hello the
  cameras never answered. A camera session is now kept to DTLS 1.2, the
  version the cameras speak.
- **A brief DNS or connect blip at stream open logs a WARNING (library
  1.5.1).** Each failure was an ERROR, though the open is retried anyway.
  It is now a WARNING, and only an ERROR once the failures have gone on for a
  minute.
- **A second view of an SDES camera no longer makes the first one nudge the
  camera (library 1.5.1).** The camera sends its media to the newer session,
  and the first took the silence for a stall and nudged the camera, pulling
  against the newer view. An SDES open also no longer waits a fixed 1.5 s when
  ffmpeg is slow to start: it goes on as soon as ffmpeg is ready.
- **A device that leaves the AiDot account is removed with the call Home
  Assistant keeps.** The integration removed it by detaching its config
  entry, a parameter Home Assistant warns about now and stops accepting in
  2027.8.0; from then on, a camera or light removed from the account would
  have stayed behind in Home Assistant. It is now removed with
  `async_remove_device`, and the warning is gone.

### Documentation
- **`aidot.sleep` does not make a battery camera sleep sooner.** It was
  described as sending the camera "back to sleep now, instead of about 25
  seconds after". Measured on three A001513 cameras, the camera sleeps on its
  own about 28 s after its last keep-alive whether the sleep is sent or not
  (details in the library's docs/CAMERAS.md). The service, the README and the
  pre-wake recording blueprint now say so. No change in behaviour.

## [2.46.0]

Requires python-aidot-cameras >=1.5.0,<1.6.

### Security
- **Standard cameras' DTLS certificates are now checked.** Library 1.5.0
  learns each standard (DTLS) camera's certificate and pins it once 3
  connections in a row present the same one; after that a different
  certificate is refused, so a device that stands in for the camera on the
  network gets no video and no audio. The pins are kept in Home Assistant's
  storage (added in 2.45.0), so a restart does not start the learning again.
  A refused certificate shows as the stream status's last end reason
  "Certificate not trusted" and raises a repair issue; if the camera was
  reset, updated or replaced, the repair's fix trusts its new certificate. A camera that makes a new
  certificate every session keeps streaming, as before.

## [2.45.0]

Requires python-aidot-cameras >=1.4.1,<1.5, as before. The change below does
nothing on that library: it takes effect once a later integration release
raises the requirement to the first library release that pins DTLS
certificates per camera.

### Added
- **Standard cameras keep their learned certificate pin across restarts.**
  That library learns each standard (DTLS) camera's certificate and pins it
  once 3 connections in a row present the same one; on its own it keeps the
  pins in memory, so every restart started the learning again. The
  integration now keeps them in Home Assistant's storage
  (`.storage/aidot_dtls_pins`). Diagnostics shows each camera's pin as the
  first 8 hex digits of the fingerprint and how far learning has got.
- **A repair when a pinned camera presents a different certificate.** The
  library refuses that connection and the live view stays dark; Settings ->
  Repairs now names the camera, explains the usual causes (a factory reset, a
  firmware update, a replacement camera) and the one to rule out (another
  device answering in the camera's place), and offers to trust the new
  certificate, which drops the pin so the next connection learns it again.
  The repair clears by itself once the camera streams. The stream status
  sensors name the new end reason "Certificate not trusted".

## [2.44.2]

Requires python-aidot-cameras >=1.4.1,<1.5.

### Changed
- **The detection switches and the per-kind "detected" sensors appear right
  after a restart.** A mains camera is asked for one of its five detail sets
  per five-minute poll, and its detection types were fourth in that order, so
  the Person / Vehicle / Package / Pet detection switches and the matching
  "detected" binary sensors only showed up about a quarter of an hour after
  Home Assistant started. The detection types are now asked for first, on the
  poll made at startup, and asked once more on the next poll if that first
  request gets no answer. The number of requests is otherwise unchanged; the
  sound-detection switches and the Wi-Fi and SD-card sensors each fill one
  poll (five minutes) later than before, and the auto-alarm switches when they
  always did. Battery cameras are still never asked.

### Fixed
- **A person who lingers is a person event, not motion.** The cloud lists
  such an event with two codes, a "lingered" marker and then the person code,
  and only the first was read, so the event entity, the Person detected
  sensor and person-only notifications treated it as plain motion. The first
  code that names a kind is used now. Measured on a battery camera, where
  13 of 80 recent person events carried the marker. Such an event now also
  shares the person notification cooldown, so a person who arrives and then
  lingers is one notification rather than a person one and a motion one.

## [2.44.1]

Requires python-aidot-cameras >=1.4.1,<1.5.

### Changed
- **Unload and reload stop the cameras side by side.** Each camera's steps
  keep their order, the cameras no longer wait for one another, and a camera
  that fails to stop is logged without holding up the rest.
- **Every camera gets a Firmware update entity.** The check for a library too
  old to ask is gone, since the required library always can.
- Internal cleanup with no change in behaviour: shared helpers for signed
  playback URLs, thumbnail fetching, repair issues and entity setup, and
  checks for library versions older than the required one removed.

## [2.44.0]

Requires python-aidot-cameras >=1.4.0,<1.5.

### Added
- **A repair issue for a camera whose weak Wi-Fi keeps stalling its live
  view.** Raised per camera, naming it and the signal it reports, when both
  hold: its Wi-Fi signal (the source of the Wi-Fi RSSI sensor) has read below
  -75 dBm on every reading for 30 minutes, over at least three readings, and
  three live views within 24 hours
  took 30 s or more to reach go2rtc or never did. Cleared when the signal
  reads -70 dBm or better twice in a row, when three views in a row start
  promptly, or when the stalled views are a day old; a camera that is offline
  or switched off has none. The view timing can only be judged where the view
  waits longer than 30 s, which is a battery camera's WebRTC view (75 s
  budget); mains cameras and the HLS path give no stall reading, so a mains
  camera does not get this issue. Thresholds are constants in `const.py`
  (`WIFI_ISSUE_*`). The cloud gives the signal with no time of measurement,
  so a value is counted as a reading once: refreshes less than 4 minutes
  apart are one reading, and a battery camera's value counts only when it
  changed or the camera has been awake since the last one (a view, a running
  session or a recorded event). The count is kept in memory and starts again
  after a restart.
- **A battery camera's SD card can be listed while it is being viewed.** New
  option "List the SD card when a battery camera is viewed" (Live view and
  connection), off by default. A battery camera is never pre-warmed, so its
  "On device" folder stayed empty until the Refresh on-device recordings
  button was pressed, which wakes the camera for that alone. With the option
  on, a live view or `camera.record` of a battery camera also takes the card
  listing, and the thumbnails of its newest recordings, over the session that
  view already holds. It opens no session and sends no wake of its own, and
  does not keep the session open after the viewer leaves. At most one listing
  per camera every 5 minutes, none while the list is under 15 minutes old, and
  none while a card recording is being fetched or another listing is running.
  A listing the camera did not answer, or one cut short because the view
  closed, leaves the previous list in place; with no previous list it is
  shown as what it is (the camera did not answer, or a partial list). The
  5 minutes count from a listing that was sent to the camera, not from a view
  that ended before one could be. Changing the option needs no
  reload. Mains cameras are unchanged.
- **Delete a card recording from the clip panel.** The panel that plays a
  recording off the camera's SD card (`/aidot-clip/<device id>/sd-...`) has a
  **Delete from card** button for administrators, with a confirmation that it
  cannot be undone. It calls `aidot.delete_sd_recording` with the recording's
  key and shows the service's own error when the delete is refused (the camera
  must be streaming, and not fetching a recording). Cloud clips have no such
  button. A delete waits for a card listing in flight, and the copy fetched
  for playback is removed once any fetch or conversion of that recording has
  finished, so a play link made before the delete answers "gone".

- **A binary sensor per kind of detection.** Person detected, Vehicle
  detected, Package detected and Pet detected turn on when the camera records
  an event of that kind and off 120 s after the last one, the hold the
  Occupancy sensor uses. They are disabled by default; enable the ones you
  want on the device page. A mains camera gets a kind's sensor when it has
  that kind's detection switch (Person detection, Vehicle detection and so
  on), so one that reports no detection types gets none. A battery camera is
  not asked for its detection types (that would wake it), so it gets all
  four; one for a kind the camera does not detect simply stays off. The
  Motion event entity and the Occupancy sensor are unchanged.
- **Last event image.** Each camera gets a **Last event** `image` entity
  showing the picture the cloud stored for its most recent detection event,
  with the event's time as its state. Home Assistant fetches the picture once
  when the event arrives and serves it from memory through its own image
  proxy; the cloud's expiring link is never given to the browser. After a
  restart the newest event in the cloud list that has a picture is shown. A failed fetch
  keeps the previous picture, and a camera with no event yet shows unknown.
  No camera is woken and no stream is opened for it.
- **Stream status sensor.** A blank camera card could mean the camera was
  being woken, the stream was waiting to retry after a failure, the background
  stream had gone dormant after repeated sessions without media, or the camera
  was switched off, and nothing said which. Each camera now has a diagnostic
  **Stream status** sensor that reads streaming, connecting, waking, retrying,
  dormant, off or idle, with the reason the last session ended and the number
  of failed attempts in a row as attributes. It updates when the stream
  changes state, not on the poll, and stays available while the camera is
  offline or asleep.
- **Last connect time sensor** (diagnostic, disabled by default): the seconds
  the last successful open took from its start to first media, with the last
  end reason as an attribute.
- Both read the library's new public `stream_health` and are created only
  when the installed library has it (a python-aidot-cameras release after
  1.3.4);
  with an older library nothing changes.
- **Firmware** update entity on each camera (diagnostic). It shows the
  installed firmware version and the version the AiDot cloud has on offer,
  checked every 12 hours, and reads "update available" when they differ. It
  is read-only: there is no install button, and firmware is still installed
  from the AiDot app. The cloud answers the check by itself, so a sleeping
  battery camera is checked too and is not woken, an offline camera is
  checked as well, and the entity stays available through both. An answer
  that names no newer version reads "up to date". A check that gets no answer
  shows no update and is tried again an hour later. The entity needs a
  python-aidot-cameras release with `async_get_firmware_info()`; on an older
  library it is not created.
- Translations for German, Spanish, French, Italian, Dutch and Portuguese
  (`translations/de.json`, `es.json`, `fr.json`, `it.json`, `nl.json`,
  `pt.json`), covering everything `en.json` holds: the config and options
  flows, entity names and states, service errors and Repairs issues. Home
  Assistant picks the file from the user's language setting. Service names
  and descriptions in the Actions UI, the media browser folder titles, the
  default notification wording and the clip page are still English only.
- A test that holds every file in `translations/` to `en.json`: valid JSON,
  ASCII bytes, the same keys in the same order, and the same placeholders in
  each string.
- **Two automation blueprints**, under `blueprints/automation/aidot/`. HACS
  does not install blueprints; import them by URL (README, "Blueprints").
  They need Home Assistant 2024.10 or newer.
  - **Wake a battery camera, then record** (`prewake_record.yaml`): on a
    trigger (a time by default) calls `aidot.wake` with a hold that outlasts
    the lead, waits the lead (45 s by default), records with `camera.record`,
    then optionally waits for the stream to close and calls `aidot.sleep`. A
    refused wake or sleep (a mains camera, a camera still being watched) is
    logged and does not stop the run.
  - **Notify with a snapshot on detection**
    (`detection_snapshot_notify.yaml`): on the camera's Motion event entity,
    for chosen kinds, saves a `camera.snapshot` and sends it to a notify
    action, with a cooldown and optional extra conditions. Its description
    says when the built-in Motion notifications are the better choice. The
    event's signed cloud picture link is not used.
- A test loads each blueprint with Home Assistant's YAML loader, holds it to
  the automation blueprint schema, and runs it as an automation against
  recorded actions.

### Fixed
- Deleting a card recording now also removes the copy Home Assistant fetched
  for playback. Before, a play link made before the delete kept serving the
  deleted recording from the cache until the cache's own sweep.

## [2.43.0]

Requires python-aidot-cameras >=1.3.3,<1.4.

### Fixed
- **Card thumbnails are back and now work.** They shipped blank in 2.41.0 and
  were removed in 2.42.0; the cause was a one-value bug in the library (the
  thumbnail request named each recording in epoch milliseconds, but the camera
  matches on epoch seconds), now fixed in library 1.3.3 and measured live. The
  media browser again shows a picture for the newest card recordings on a
  listing taken over a live session. Card listing, playback and deletion are
  unchanged.

## [2.42.0]

### Removed
- Card thumbnails were removed here after they shipped blank in 2.41.0; 2.43.0
  re-adds them with the library fix. This version is the point where they were
  briefly absent.


## [2.41.0]

Requires python-aidot-cameras >=1.3.1,<1.4, up from the 1.1 range. Two
services for scheduled views of battery cameras, and the last of what the app
does with a camera that this integration did not (the library's
docs/PROTOCOL-INVENTORY.md): card thumbnails, card deletion and event notices.

### Added

- **Thumbnails in the On device folder.** A card listing taken over a live
  session (the refresh button, a mains camera's warm session) now also asks
  the camera for the pictures of its newest 40 recordings, as the app does
  from its live screen, and the media browser shows them. A recording the
  camera has no picture for shows none.
- **`aidot.delete_sd_recording`**: delete one recording off the card, named
  by its media-browser key or its start time, as the app's delete does. The
  camera must be streaming. Cannot be undone.
- **Event notices make the motion poll run at once.** When the cloud
  announces a detection for a camera on the account's topics, the next cloud
  event-list poll runs immediately instead of at its interval (at most once
  per 10 s). Measured on the first deploy: the cloud sends a notice for a
  battery camera every 5 s while its live view runs - a heartbeat, which does
  not count - and whether a detection is announced there is still to be seen;
  the library logs each new notice name once so a motion test will show it.

- **`aidot.wake` and `aidot.sleep`.** Wake a battery camera ahead of a view
  or a `camera.record`, and send it back to sleep afterwards: the requests the
  app sends when its live view opens and closes. A battery camera's wake can
  take 40 s or more, which a 60 s recording otherwise spends waiting for the
  first picture; a wake about 45 s before the recording has it streaming when
  the recording starts, and `hold` (default 60 s) keeps it awake with the
  keep-alive renewals the app sends until its live view opens, since the wake
  alone lets it sleep again about 25 s later. Both are refused on a mains
  camera; sleep is refused while the camera is streaming or fetching a card
  recording.

### Fixed
- A device disabled in Home Assistant is no longer deleted from the device
  registry when another camera leaves the AiDot account.
- A setup whose first refresh fails closes the cloud client it opened.
- The pan-only PTZ model (A001064) gets its left, right and stop buttons
  while the camera has not yet reported its directions.
- A card transcode runs its hardware plan on the ffmpeg that passed the probe
  for it, not whichever binary was found first.
- The cloud-clip, card-playback and card-thumbnail URL signatures are in
  three separate namespaces (`cloud:`, `sd:`, `sdthumb:`), so none can stand
  in for another.

## [2.40.0]

Requires python-aidot-cameras >=1.1.1,<1.2, up from 1.1.0. Two things the app
does that the integration did not, and a deprecation Home Assistant warned
about.

### Added

- **Camera on/off.** Each camera entity now supports `camera.turn_off` and
  `camera.turn_on`, the switch the app shows on its live screen. Off, the
  camera stops streaming and recording and the entity reads "off" (it stays
  available); on, it streams again within about 15 s. The library pauses its
  reconnects while a camera is off rather than retrying. Requires
  python-aidot-cameras 1.1.1.
- **A camera removed from the account disappears at once.** The cloud
  announces the removal (`devUnbindNotif`), as the app relies on; the
  integration now listens and re-syncs its device list on the notice instead
  of waiting for the next refresh.

### Fixed

- **No more "async_get_device is deprecated" warning** from the firmware-version
  follow on Home Assistant 2026.10: both registry reads go through one
  entry-scoped lookup where the registry has it.

## [2.39.0]

Requires python-aidot-cameras >=1.1.0,<1.2, up from the 1.0 range. The
consolidation of the camera code against the official app, carried out while
the 1.0.0 soak ran and released now that 1.0.0 is cut. A minor version: new
entities and options, a renumbered options schema (migrated in place, one
way) and a library whose go2rtc API this release is built on. It ran on the
reference installation before this release was cut.

### Added

- **A Reboot button on every camera**, as the app's "Reboot Device". A press
  means the request was sent, not that the camera rebooted: a reboot succeeds
  by taking the camera off the network, so no answer is awaited. It is refused,
  and the press fails, when the cloud reports the camera offline. The camera is
  gone for about a minute afterwards.
- **The firmware version on each device page**, from the version the cloud
  reports (the app's "Firmware Version"). An over-the-air update shows on the
  next device-list refresh. Diagnostics list it too, with the properties each
  camera's model profile declares.
- **Auto alarm on glass break**, beside the motion and person triggers, on a
  camera that reports it (the app's "Glass Break Detected").

### Changed

- **go2rtc stream registration goes through the library.** Defining a camera
  on go2rtc (the DELETE that rebuilds a camera whose parameter sets change,
  the PUT, and the stream-list check after a rejected PUT) is now the
  library's `go2rtc.async_ensure_stream`, under its per-server write lock, and
  removal is `async_remove_stream`. The integration's own lock and copy of
  that code are gone. Choosing the go2rtc, the fallback to the local serve and
  the "go2rtc rejects stream updates" repair are unchanged, and go2rtc sees the
  same requests in the same order. Needs the library release that adds
  `async_ensure_stream`.
- **The On device folder shows recordings only.** A camera that answered the
  occupancy map but listed no recordings used to get day folders of
  "footage on the card" hour rows, which could never be played: the map
  names no recording, and the app only uses it to mark days on a calendar.
  It now gets the same "nothing recorded on its card" note as an empty card.
  The map is still asked for, so a camera that answers only the map still
  counts as having answered.

- **A camera that says nothing to a listing is retried on one short window.**
  Silence used to stay cached 2, then 4, then 8 minutes and up to 15 as it
  repeated, a backoff for a camera that seemed never to answer. That camera
  was the SDES receive-path parser bug fixed in library 1.0.0b34, so every
  silent listing now goes stale after 2 minutes.
- **Per-model controls follow the model's profile, as the app's do.** Status
  LED, Voice prompts, WDR, Watermark, Microphone, Light when someone appears
  and the Floodlight are made only on a model whose cloud profile declares
  the property behind them (`LedOnOff`, `voiceEnable`, `HDRStatus`,
  `OSDEnable`, `micEnable`, `autoLightEnable`, `LightOnOff`). On a model that
  does not, the entity is removed, registry row and all; automations that name
  it need repointing. The L2 (A001513) loses WDR and the M3 Pro (A000088)
  loses Voice prompts, as in the app. A camera whose profile cannot be read
  keeps every control. The Siren is not gated: no model declares it. The
  Linger duration and Light behaviour selects follow the same gate
  (`LingerDuration`, `lightBehavior`) and now have their registry rows removed
  on a model that does not declare them too, including the unavailable
  "Light stays on for" row an installation upgrading from 2.23.0 kept.
- **Names follow the app.** HDR is now **WDR**, Timestamp overlay
  **Watermark**, Human detection **Person detection**, and Automatic siren
  (and its triggers) **Auto alarm**. "Light stays on for" is now **Linger
  duration**: the app files `LingerDuration` under person detection, as how
  long a person must stay before the camera triggers, not as the light's
  on-time. Only the names change; entity IDs stay as they are.
- **The Battery sensor is on by default** on battery cameras. One an earlier
  release created disabled stays disabled; enable it from its entity settings.
- **One "Publishing, and audio in HLS and recordings" choice replaces three
  switches** (Direct publish into go2rtc, Audio in HLS and recordings, In-sync
  audio for recordings). They depended on each other: in-sync audio did
  nothing unless the other two were on. Each saved combination becomes the
  mode that ran it, so nothing changes until the choice is changed.

### Removed

- **Fallbacks for libraries older than the 1.0.0rc71 floor.** The SD listing
  no longer checks that the library can list or report a live session, and
  the capture reads `playback_ended` directly. The check that served a card
  recording silent when its G.711 arrived at more than 8000 bytes a second is
  gone too: library 1.0.0rc64 drops repeated media and 1.0.0rc70 drops
  duplicate SCTP packets, so the audio no longer arrives twice.
- **A stored `fast_connect` setting is converted once, at upgrade.** Entries
  from before the connection mode option kept `fast_connect` and had it read
  as a fallback on every start. The config entry is now migrated to version
  1.2, which writes `connection_mode` in its place (`true` becomes LAN only,
  `false` becomes Relay; a saved connection mode wins) and drops the old key.
  The mode each entry uses is unchanged. A downgrade below this release still
  loads the entry and reads the same mode.
- **The entities 2.11.x withdrew are removed by that same migration** (the
  `switch.*_siren`, `switch.*_floodlight` and `select.*_resolution` registry
  rows), instead of being searched for on every start.
- **A hardware encoder is used for cloud clips only once it has proven it
  works.** It was picked when ffmpeg listed one and a render node existed, but
  a listed encoder is not one that works: in the Home Assistant container a
  listed VAAPI encoder failed to start and cost a failed ffmpeg run on the
  first clip. The choice is now the library's (`hwaccel.probe_encoder`): each
  candidate encodes a few synthetic frames first, off the event loop and
  started in the background at setup so the first clip does not wait on it,
  and is used only if that succeeds, libx264 otherwise. VAAPI is tried first,
  ahead of QSV, with its render node and upload filter in the test encode as
  in the clip; then VideoToolbox, V4L2 M2M, RKMPP and NVENC. The verdict is
  kept on disk, keyed to the ffmpeg build.
- Internal restructuring with no change in behaviour: one setup path for the
  switch, select, number, sensor and button platforms and the floodlight; the
  live view's stream resolution split into setup, running-session and open
  steps, sharing one session opener with the pre-connect; and the fallbacks
  for library versions older than the required 1.0.0rc71 removed.
- **The "Pin camera video to H.264" option.** The pin is always on. It was
  already forced on whenever in-sync audio was, which is the default; an entry
  that had turned it off with in-sync audio off now pins too.
- **The global "SDES camera audio" option.** Each SDES camera's **Camera audio
  (in HA stream)** switch already overrode it and keeps its state. An entry
  that had the option off starts any camera whose switch was never set with
  that switch off, as before.
- **The hub's "Reload" button.** Home Assistant's own entry reload (the
  integration's menu, or the `homeassistant.reload_config_entry` action) does
  the same. Its registry row is removed; automations that pressed it need
  repointing.

### Fixed

- **A clip encoder probe that fails is not remembered.** The hardware encoder
  is proved once per Home Assistant run; had that probe raised (an executor
  refusing the job during a reload), every later clip would have failed
  instead of encoding in software. The failed probe is dropped and the next
  clip asks again. Review finding on this release.
- **A hardware clip encoder runs on the ffmpeg that proved it.** The library
  probes its own ffmpeg (`AIDOT_FFMPEG`, else `ffmpeg` on PATH) while the
  clip transcode used Home Assistant's configured binary; on a host with two
  builds the proven plan could be handed to a build without it. Software
  encoding keeps Home Assistant's binary. Review finding on this release.
- **The encoder probe no longer competes with startup.** It runs after the
  decoder probe on the same background task rather than alongside it and the
  cameras' cold opens. Review finding on this release.

## [2.38.0]

The stable release of the 2.38.0 betas (b1 to b6), unchanged from 2.38.0b6
apart from the library requirement. The headline change since 2.37.18:
recordings on a camera's own SD card play in the media browser. Every fix in
the betas is listed under them below.

### Changed

- **The library requirement is capped below its next minor version:**
  `python-aidot-cameras>=1.0.0rc72,<1.1`. A requirement with only a
  pre-release floor lets pip install any newer pre-release, so a fresh install
  of an older stable release could pull in a library beta it was never tested
  with. Each integration release now names the library range it was tested
  against; a new library minor version arrives with a new integration release.

## [2.38.0b6]

Requires python-aidot-cameras 1.0.0rc72, up from 1.0.0rc71.

### Fixed

- **A DTLS camera that ends a session itself is back in about 8 s, not
  30-45 s.** Viewed from outside its network, an A000088 closes about one
  session in three 20 s after it opens. The library now reopens such a
  session at once instead of pacing it as a failure (python-aidot-cameras
  1.0.0rc72).

## [2.38.0b5]

Requires python-aidot-cameras 1.0.0rc71, up from 1.0.0rc70.

### Fixed

- **A card recording the camera marks ended is kept whole, on DTLS too.**
  The library now reports the camera's PLAY_END on DTLS sessions as well as
  SDES ones, and `sd_capture_done` takes that end as done and complete ahead
  of the cap, the clip-length and idle rules. A DTLS night clip, sent about
  four times faster than it plays, used to sit out the 20 s stall wait short
  of 0.9 of its length, land as partial and never be cached. The cap and the
  idle and stall timers stay as fallbacks for firmware that never marks the
  end.

- **A camera's event reads the code the app reads.** The motion event and its
  notification looked only at `eventCode`, and only `4` (person) meant
  anything. The app reads `eventCodes[0]` first and falls back to
  `eventCode`; so do they now. The codes the app draws as person (`4`),
  vehicle (`15`), package (`18`) and pet (`25`) fire those event types and
  title the notification to match, whichever field carries them; every other
  code is still motion.
  "Person only" notifications still send people only.

### Changed

- **The streaming options no longer touch the process environment.** Direct
  publish, HLS audio, in-sync audio for recordings and the H.264 pin were
  handed to the library by writing `AIDOT_*` variables into Home Assistant's
  environment, which every entry shares: with two accounts the entry set up
  last decided for both, and what a session ran with depended on that order.
  Each entry now gives its options to its own library client
  (python-aidot-cameras `StreamSettings`), so multiple entries no longer
  clobber each other. The options still win over those variables, as before.
  The serve port base is read from the entry's option too; with the option
  unsaved, `AIDOT_SERVE_PORT_BASE` is now honoured instead of being cleared.
  Needs the python-aidot-cameras release that adds `StreamSettings`.

- **Mains cameras no longer pre-connect on motion by default.** Each motion
  event used to open the camera's session so a live view opened soon after
  would start warm. What it was for - a motion notification - opens the cloud
  clip, not a live view, and a cold open on a mains camera takes about 3 s.
  Over 27 hours on the reference installation nobody opened a live view by
  hand and each mains camera streamed 10-20 minutes to nobody, holding its one
  stream slot each time. It is now the "Pre-connect on motion" option, off by
  default. Battery cameras were already never pre-connected.
- **Motion no longer re-lists the card.** With motion pre-connect off by
  default, motion opens no session for the card list to ride. The list is
  still taken, once it is stale, when a pre-warm opens a session (the start-up
  warm-up, the re-warm after a card playback, and the motion pre-connect when
  that option is turned on). A session held open by the default warm-hold
  opens no new pre-warm, so after the start-up listing the card list is
  refreshed by the camera's "Refresh on-device recordings" button. A camera
  never listed now says "Not listed yet - press the 'Refresh on-device
  recordings' button."
- **Changing "Pre-connect on motion" does not reload the integration.** It is
  read on each motion event, so like the notification settings it takes effect
  without dropping every camera session.

## [2.38.0b4]

### Fixed

- **A PTZ or L2's card list is no longer cut off part way.** On an install that
  reaches the camera by two routes, every control message arrived twice, and
  the library joined the copies into listing pages that did not read back:
  the media browser marked the list partial and stopped a few days back. The
  same fault could cost PTZ, talkback and card-playback commands their replies.
  Requires python-aidot-cameras 1.0.0rc70, up from 1.0.0rc69, which delivers
  the camera's messages in order and drops the copies.

## [2.38.0b3]

### Fixed

- **The media browser lists a camera's newest card recordings.** The library
  read only the first page of a card listing, the oldest 255 recordings, so a
  busy camera's browser stopped days short of today: a PTZ (A001064) with 824
  recordings in the week showed nothing newer than six days.
- **An M3 Pro's card recordings are listed.** Asked for the week at once, the
  A000088 answers with thousands of entries it never filled in, so its folder
  had nothing real in it; the library now asks a few days at a time, which it
  answers correctly.
- Requires python-aidot-cameras 1.0.0rc69, up from 1.0.0rc67, for both. A
  listing of a camera that does not answer now takes up to 23 s rather than
  16 s before it is given up on.

## [2.38.0b2]

### Changed

- **Requires python-aidot-cameras 1.0.0rc67**, up from 1.0.0rc66. With it, an
  M3 Pro card recording asks the camera to resend a packet it lost, so the
  frames after a loss no longer break up until the next keyframe (three plays
  with it: every frame whole, against a second or two of broken picture from
  one lost packet before), and it no longer ends on a repeated frame.

## [2.38.0b1]

A beta: card playback has been played end to end on the A001064, A001513 and
A000088 and in Home Assistant on the reference installation, but not yet over
a soak.

### Added

- **Recordings on a camera's own SD card play in the media browser.** On the
  PTZ (A001064), L2 (A001513) and M3 Pro (A000088) - each played end to end -
  a listed card recording is now a playable item instead of a pointer to the
  AiDot app. The first play fetches it off the card into the clip cache, which
  takes about the clip's length (the camera reports it), then serves an MP4:
  HEVC for Safari and the iOS/macOS app, H.264 for other browsers, with the
  card's audio. The browser seeks and pauses the finished file, and a replay
  costs no camera session. Card clips stay in the cache for 7 days.
- While a recording is fetched it holds the camera's single media stream: the
  live view is stopped first, shows "Playing a recording from the SD card",
  opens no new session until the fetch is done, and is warmed again
  afterwards if it was warm before (mains cameras only). A fetch is capped at
  2 minutes.
- **`aidot.stop_sd_playback`** ends a fetch early and frees the camera for the
  live view; what was fetched so far is served. The clip page
  (`/aidot-clip/<device>/<recording>`) also opens card recordings, says that
  the first play fetches from the card, and has a **Stop fetching** button.
- A fetch that ends short of the clip (stopped, capped, or a camera that went
  quiet for 20 s mid-clip) is served but not kept: after 10 minutes the next
  play fetches the whole recording again, even if Home Assistant restarted in
  between.
- A battery camera below 20% charge is not woken to play a recording, and is
  never fetched from in the background.
- A fetch ends as soon as the camera marks the end of the recording, and the
  recording counts as whole. A night recording made at a
  low frame rate is sent much faster than it plays, so it used to be judged
  "partial" and fetched again; with rc65 it also plays at the right speed. Its
  sound covers only about the first quarter of such a clip: the camera sends
  no more of it to this integration.
- A card recording whose sound still reaches Home Assistant more than once is
  served without sound, with a warning in the log, rather than with sound at
  half speed. Library 1.0.0rc64 already drops repeated packets (below); this
  is the backstop.

### Changed

- **Requires python-aidot-cameras 1.0.0rc66**, up from 1.0.0rc62. With it:
  - Recordings on a camera's SD card can be played (above).
  - A recording played on a host that reaches the camera by two routes (where
    every packet can arrive twice) has its sound written once, not twice.
  - A recording made at a low frame rate (a night clip) plays at the right
    speed, and its fetch ends at the camera's end-of-recording mark.
  - An M3 Pro recording that loses a packet hands the damaged frame to the
    decoder instead of losing the frames after it, and fetching one no longer
    makes Home Assistant report a blocking call on its event loop.
  - Every camera's session-mode request is numbered from a counter instead of
    a random number, so the camera no longer silently drops about half of
    them. This is on every live view.

## [2.37.18]

### Changed

- **Requires python-aidot-cameras 1.0.0rc62**, up from 1.0.0rc61. With it:
  - Battery cameras open reliably in Home Assistant's own player and
    recordings: they now use go2rtc's stream, because their lossy link rarely
    delivered the clean keyframe the in-sync stream needs to start. Their
    recordings' sound is not frame-aligned the way the in-sync stream aligns
    it.
  - A light that accepts its LAN login and then closes the session backs off
    and stops being retried at the limit, instead of being logged back in
    every two seconds and flooding the log.
  - A failed camera open no longer leaves background network work running
    (the source of `Transaction.__retry` tracebacks in the log).

## [2.37.17]

### Changed

- **Requires python-aidot-cameras 1.0.0rc61**, up from 1.0.0rc60. rc61
  refuses a non-TLS MQTT broker address from the cloud and an unknown account
  region, raises typed errors from the stream open, and restructures the
  stream open and serve loops internally with no intended behaviour change.

### Fixed

- Two cameras can no longer be given the same local serve port. The port was
  derived from a hash of the camera's id, so two ids could land on the same
  one (about a 1 in 20 chance with seven cameras) and the second camera to
  bind lost its stream. Each camera's port is now assigned once, kept in Home
  Assistant storage, and never moved: a camera keeps the port it has today
  unless it shared it with another, adding or removing a camera moves no
  other camera, and a restart changes nothing. Where two cameras shared a
  port, the one seen first keeps it (the one whose id sorts first, when both
  are found together) and the other takes the next free one; its stream URL
  is re-registered with go2rtc and Home Assistant on the next start. The
  **Camera stream port base** option still shifts every port.

## [2.37.16]

### Changed

- **Requires python-aidot-cameras 1.0.0rc60**, up from 1.0.0rc59. rc60 stops
  a failed ffmpeg off Home Assistant's event loop during an SDES camera's open,
  tightens two internal checks on the stream open and serve loops, and removes
  a deprecated alias the integration never used.

### Fixed

- A reload or removal that Home Assistant could not finish (a platform that
  refused to unload) no longer stops the cameras and clears the Repairs
  issues under entities that are still live. The entry now stays fully
  loaded in that case, and is torn down only once every platform has
  unloaded.

- Unloading the integration stops every camera even when one of them fails
  to stop. One camera raising used to leave the cameras after it streaming
  and skip the account client's own cleanup until Home Assistant restarted;
  the failure is now logged as a warning and the rest are still stopped.

- **Refresh on-device recordings** is cancelled by a reload or removal. The
  listing it starts can wait up to 75 s for a session, and it used to carry
  on against an integration that had already been unloaded.

## [2.37.15]

### Fixed

- **DTLS cameras work again: requires python-aidot-cameras 1.0.0rc59**, up
  from 1.0.0rc58. In 1.0.0rc58 a DTLS camera's stream open (the M3 Pro
  family) handed back nothing instead of its session, so the camera never
  streamed: the library's serve loop retried every open, leaving a
  connection behind each time, snapshots failed and talk reported the camera
  had none. 2.37.14 required 1.0.0rc58, and an earlier version installed
  while 1.0.0rc58 was the newest library could pick it up too. SDES cameras
  (the L2 battery and PTZ families) were not affected. Updating to 2.37.15
  installs 1.0.0rc59, which fixes it.

## [2.37.14]

### Changed

- **Requires python-aidot-cameras 1.0.0rc58**, up from 1.0.0rc57. rc58
  restructures the library's stream opens and serve loops with no intended
  behaviour change (it passed the same live camera validation as every
  release), and a DTLS camera's health line carries frame figures again,
  counted as pictures served; the README's "Reading the health line" covers
  them.

- Internal tidy-up, no behaviour change: the loop that adds entities for a
  camera discovered after setup now lives in one place and every platform
  uses it; the sound-detection, detection-type and automatic-siren switches
  are one class; the bulb and the motion event take their device info from
  the shared base; and the clip proxy, the media browser and the camera's
  stale-stream handling each lost a repeated block. Entity ids, names,
  device info and log messages are unchanged.

### Removed

- **The parked code path that published into Home Assistant's bundled go2rtc.** It
  has been off since 2.37.2: Home Assistant's go2rtc client (go2rtc-client
  0.4.0, still the latest) requires a `url` on every producer, a published
  stream's producer has none, and while one camera published there every
  camera's WebRTC offer failed with `MissingField: url`. Nothing changes for
  any installation: an explicit `AIDOT_GO2RTC_API` or a go2rtc answering on
  port 1984 is still published into, and with only the bundled go2rtc,
  standard cameras are still pulled and SDES cameras still raise the Repairs
  issue instead of streaming.

### Fixed

- A camera or bulb that leaves the account and comes back gets all its
  entities again without a reload. Only the camera entity itself came back
  before (since 2.37.11); the switches, sensors, numbers, selects, buttons,
  sirens, events, occupancy sensors and lights each remembered the departed
  device and skipped its return.

## [2.37.13]

### Changed

- **Requires python-aidot-cameras 1.0.0rc57**, up from 1.0.0rc54. Existing
  installs stay on whatever library they have until the floor moves, so this
  brings in three library releases:
  - rc55: one audio level normalizer for both serve paths.
  - rc56: an SDES camera's open no longer stalls Home Assistant for up to 20 s,
    and a stop or reload during that open takes effect at once.
  - rc57: a DTLS camera that refuses a session is told no at once instead of
    after a 40 s wait and an ICE timeout; a failed or cancelled DTLS open
    always releases its connection and recording file; connection mode `lan`
    allocates no relay at all.

  No integration code changes beyond the diagnostics fix below.
### Fixed

- Diagnostics no longer include the camera's LAN address under `lan_control`.
  The address is redacted like the ICE candidates beside it; a new
  `ip_private` says whether it was a private (LAN) address, which is the part a
  bug report needs.

## [2.37.12]

### Changed

- **Requires python-aidot-cameras 1.0.0rc54**, up from 1.0.0rc53. rc54 closes
  a logging leak rc53 left open: with the library at DEBUG, a whole SDP was
  still reaching the log from three sites, including inside the vendored
  aiortc, so ICE passwords were being written out. Anyone who has turned this
  integration's logging up to debug, which is exactly what you are asked to do
  when reporting a problem, should update before sharing a log.

## [2.37.11]

### Changed

- **Requires python-aidot-cameras 1.0.0rc53**, up from 1.0.0rc52: the library's
  2026-10-15 review fixes (no key material in the log, serve loops that release
  the camera on an unexpected error, the dead-code removal). See its changelog.

### Fixed

- **Lifecycle fixes from the 2026-10-15 review.** The motion-prewarm SD
  listing is now an entry-bound background task, so an unload cancels it
  instead of letting it list against a coordinator that is gone; a camera
  removed from the account and added back gets its entity again without a
  reload; a camera poll that hits an authentication failure starts
  re-authentication instead of counting as a miss and going unavailable
  fifteen minutes later; the `aidot.talk` transcode kills its ffmpeg when the
  service call is cancelled; the SD-card refresh button no longer holds the
  button platform's semaphore for up to 75 s (a PTZ press on another camera
  queued behind it); a second DHCP discovery joins the first flow instead of
  adding another Discovered card; the event entity and the notification use
  one event-kind mapping (an integer code used to read as "person" in one and
  "motion" in the other); the clip proxy view's registration failure is
  logged instead of swallowed.

### Changed

- The **Camera audio gain** text in `strings.json` matches the shipped
  translation (0 dB after the normalizer); the config flow's reauth,
  reconfigure and discovery-in-progress abort reasons have translations.
- Removed code nothing called: `_publisher_is_attached`, the pre-migration
  switch cleanup that `_migrate_relocated_camera_entities` already does at
  every setup, and two constants nothing read.

## [2.37.10]

### Fixed

- **Battery and PTZ cameras' audio is no longer silent.** Requires
  python-aidot-cameras 1.0.0rc52, whose SDES publisher runs the same level
  normalizer the M3 Pros already had; before it, the fixed -8 dB trim on
  those cameras' very quiet microphones floored every sample to digital zero
  (measured 2026-10-14 on an A001064 and an A001513). The **Camera audio
  gain** option is now a trim applied after that normalizer, and its default
  moves from -8 dB to 0 dB, which serves an SDES camera at the same loudness
  as an M3 Pro. An install that saved the old default keeps -8 dB; set the
  option to 0 to match. A quiet room still reads quiet: the normalizer's gate
  fades its gain below -45 dBFS rather than lift the microphone's noise floor.

### Changed

- **Requires python-aidot-cameras 1.0.0rc52**, up from 1.0.0rc51.

## [2.37.9]

### Changed

- **Requires python-aidot-cameras 1.0.0rc51**, up from 1.0.0rc48. Each live
  session now logs one INFO health line a minute: the period's packets and
  rate, bytes (SDES) or packets lost (DTLS), seconds since the last media
  packet, whether the media came direct or by relay, and whether a viewer is
  present. A pasted log now says which of "the link is lossy", "the picture
  froze" and "nobody was watching" it was. `AIDOT_HEALTH_LINE_S` sets the
  interval; `0` turns it off. (1.0.0rc49 and 1.0.0rc50, which first carried
  the line, were cut and never published: the first printed a keyframe gap
  as seconds, the second still carried frame counts that did not match the
  pictures.)

### Documentation

- The README's troubleshooting section explains the library's per-session
  health line: what each field is and which of "the link is lossy", "the
  picture froze" and "nobody was watching" it points to.

- A "How it fits together" diagram at the top of the README: the cloud brokers
  the handshake, the media crosses the LAN into the library inside Home
  Assistant, and go2rtc, the loopback stream and the cloud event list each read
  from that one session.

## [2.37.8]

### Changed

- **Requires python-aidot-cameras 1.0.0rc48**, up from 1.0.0rc47. A pending
  LAN login retry for a light no longer outlives an integration reload or
  removal, where it could log the light back in and leak a connection.

### Added

- **A Repairs issue when an SDES camera has nothing to publish into.** On
  Home Assistant OS or Container with only the bundled go2rtc and no add-on -
  the most common setup - every SDES camera (the battery and PTZ models) had
  no live view, and the only signal was a once-per-camera log warning naming
  `AIDOT_GO2RTC_API`, which an OS or Container install cannot set. **Settings
  -> Repairs** now says so once Home Assistant is running and no go2rtc
  answers at all, names the affected camera models, says that standard
  cameras still stream, and gives the fix: a go2rtc add-on answering on
  `127.0.0.1:1984` (the WebRTC Camera integration or the go2rtc add-on), or,
  on Home Assistant Core, `AIDOT_GO2RTC_API` pointed at a go2rtc you run. The
  issue clears as soon as any target resolves - the resolver clears it the
  moment the add-on or `AIDOT_GO2RTC_API` answers, not only on an SDES
  camera's next view - and on the last config entry's unload. The log
  warning's text now leads with the add-on rather than the environment
  variable. On an install with only battery SDES cameras and no live view
  yet, the issue itself still only appears once something checks - the
  startup prewarm if it runs for that camera, otherwise the first view
  attempt - not necessarily the instant Home Assistant finishes starting.

### Fixed

- **A WebRTC provider refresh no longer opens every camera.** Home Assistant
  re-checks each camera's WebRTC provider whenever a provider registers - for
  example when the go2rtc integration loads late or is reloaded - and it does
  so by calling the camera's `stream_source()`. Once setup had finished, that
  call took the full view path, so every camera started a session with nobody
  watching, and a battery camera stayed awake for at least its 60 s start-up
  grace. During the refresh the camera now answers with the same URL a real
  view hands out, without starting a session, so Home Assistant still picks
  go2rtc and the next real view opens the camera as before. With Home
  Assistant's "Preload camera stream" on, a go2rtc reload no longer happens to
  start the preload; it starts at the first real view, as it already did after
  every Home Assistant start.

- **A live view now serves the session that is running, in the mode it
  started in.** The library fixes a session's mode when it opens (publishing
  into go2rtc, or a local http serve go2rtc pulls), but the view path chose
  push or pull from the current go2rtc target on every call. A mains camera
  pulled at startup, before the add-on answered, was then treated as
  publishing: every view waited out the 18.5 s publisher budget and
  re-registered the stream with the push placeholder in place of the serve
  go2rtc pulls from. A publishing session viewed while the add-on restarted
  was handed the local serve, which nothing binds in that mode, and a cached
  stream kept that URL. A publishing session is stopped and opened again
  pulled only when its go2rtc can no longer take a published stream (no
  target, or Home Assistant's own go2rtc reads it).
- **No publishing session is opened into a go2rtc that cannot take it.** The
  view path started the session before registering the stream, so when the
  registration failed (no go2rtc yet while Home Assistant starts, or an add-on
  that stopped answering) the session kept publishing into a dead port: a
  mains SDES camera reopened until restart, a battery one until the library's
  300 s cap. The stream is now registered first and nothing opens when that
  fails, as the motion prewarm already did. A publishing SDES session is
  stopped when its camera has no go2rtc left. A new session for an SDES
  battery camera is not opened while its add-on fails both the cached probe
  and a direct check, so an add-on outage cannot keep waking it; a session
  that is already running is never stopped for that, since one failed 3 s
  probe is cached for a minute while the add-on may be up. Only one stop of a
  publishing session runs at a time, and a new session waits for it, so the
  stop cannot cancel the session opened after it; that wait is capped at
  15 s, after which the open goes ahead and the stop is left to finish.

## [2.37.7]

### Changed

- **Requires python-aidot-cameras 1.0.0rc47**, up from 1.0.0rc46. Its fixes:
  - **Quiet past the LAN-login ceiling.** A light over the ceiling no longer
    logs on every attempt, whichever way its login fails. Since 2.37.4 a
    light at an address that never answers reached the library's 20 s
    deadline on every poll, which could log 576 warnings a day per light.
  - **Fresh retries after an address change.** A light that moves to a new
    address gets a fresh retry budget.
  - **`AIDOT_LOGIN_RETRY_LIMIT` of `0` or below** no longer marks working
    lights as over the ceiling.
  - **A malformed SDES grace setting** no longer stops the integration from
    loading.

## [2.37.6]

### Fixed

- **2.37.5 no longer triggers Home Assistant's deprecation warning for
  `device_registry.async_get_device`.** Its check for a disabled light used that
  call, which Home Assistant 2026.10 deprecates. It now uses
  `async_get_device_by_identifier`, scoped to the config entry, where Home
  Assistant has it.
- **A light you disabled gets no LAN login at all.** 2.37.5 skipped the
  integration's own login, but python-aidot 0.3.59 starts one as soon as a
  device client is built, from the cloud's last-known address, so one connect
  warning per restart remained. No device client is built for a disabled light
  now; enabling it reloads the integration, which builds it then.

## [2.37.5]

### Fixed

- **A light you disabled in Home Assistant is no longer logged in at startup.**
  A disabled device has no running entity, so nothing polls it, but its LAN
  login still ran at every start and logged a connect warning for a device you
  had switched off. Enabling the device reloads the integration, which
  connects it then.
- **"go2rtc did not answer" is logged once per outage again.** A failed stream
  registration clears the go2rtc target cache on every view, which made the
  line meant for once per change repeat once per view while the add-on was
  down. The extra check per view stays: it is what moves a camera off a dead
  go2rtc on the next view rather than up to a minute later.

- **A go2rtc `url:` pointed at the server the cameras publish into no longer
  breaks every camera's live view.** Home Assistant's go2rtc client reads the
  server's whole stream list on every WebRTC offer and cannot decode a stream a
  camera publishes into: the publisher has no source URL. So with Home
  Assistant's `go2rtc:` `url:` pointing at that server (go2rtc 1.9.13 or newer:
  the go2rtc add-on, Frigate's, a standalone one, or any Home Assistant Core
  install), every camera's WebRTC offer failed while an AiDot camera published
  there. That has been true for SDES cameras since 2.7.4, and for standard
  cameras since direct publish became the default in 2.35.0. The upstream fix
  (home-assistant-libs/python-go2rtc-client #344/#345) was closed unreviewed.

  The integration now checks whether Home Assistant's go2rtc reads the server
  it would publish into. It checks that server's version, whether it lists this
  integration's streams, and whether its address is this host at the same port,
  read raw rather than through Home Assistant's client. While that cannot be
  told (a server restarting), the last answer is kept. If it does,
  standard cameras are pulled instead, without the in-sync HLS audio or the AAC
  track, and SDES cameras are not streamed. A repair explains how to get
  everything back: remove the `url:` line on Home Assistant OS or Container, or
  give the cameras a second go2rtc with `AIDOT_GO2RTC_API` on Home Assistant
  Core. A camera that is already publishing when this is found is stopped.
  Installations whose Home Assistant uses its own built-in go2rtc, including
  the reference installation, are not probed and behave exactly as before.

- **`AIDOT_STREAM_IDLE_S` applies to battery cameras again.** 2.36.0 passed
  its 15 s battery window to the library explicitly, which silently overrode
  an owner's `AIDOT_STREAM_IDLE_S`. When that variable is set, battery cameras
  now use it; when it is not, they keep 15 s.

### Documentation

- **The README's go2rtc `url:` note now names the servers that are actually
  affected.** 2.37.4 said "the add-on". Home Assistant only accepts go2rtc
  1.9.13 or newer, so the failure needs a server of that age: the go2rtc
  add-on, Frigate's or a standalone one. The WebRTC Camera integration's go2rtc
  (1.9.9) is refused outright, which sends every camera to HLS instead. The
  note also gives a workaround for Home Assistant Core, where `url:` is
  required.

## [2.37.4]

### Changed

- **Requires python-aidot-cameras 1.0.0rc46**, up from 1.0.0rc45, for its fix
  to a battery camera re-woken every 35-60 s while its sessions kept ending on
  their own (a go2rtc outage while it was being viewed).

### Fixed

- **Diagnostics no longer include an unclaimed device's id or name.** 2.36.0
  added the `unclaimed` section (hubs, plugs, anything that is neither camera
  nor light) with each device's full id and the name its owner gave it.
  Diagnostics get attached to public issues; both are now redacted, and the
  model, type and reason stay.
- **Removing or disabling the integration clears its "light on another
  network" repair issues.** They used to stay in Settings until Home Assistant
  restarted.
- **The "light on another network" repair no longer claims the light answered
  discovery.** 2.37.1 dropped the cloud-online condition on the grounds that a
  light's address only comes from discovery in the current run. python-aidot
  also fills it in from the cloud's last-known address, so the issue now says
  where the light was last reported, and that a powered light is controlled
  through the cloud only. A light that is simply off, last seen on another
  subnet, can still get the issue.

- **A light at an address that never answers now reaches the retry ceiling.**
  The light poll cancelled each LAN login after 10 s, before the library's own
  20 s deadline could end the attempt and count it. Such a light was never
  counted, so it never reached the ceiling: its warning kept coming every five
  minutes and its "light on another network" repair never appeared. The login
  now runs in the background and is not cancelled. The poll still waits only
  10 s, so setup and the poll are no slower, and a poll that finds a login
  still running waits on it instead of starting another.

### Documentation

- **The README describes the WebRTC failure on installs whose `go2rtc:` points
  `url:` at the add-on**: the symptom (`MissingField: Field "url"` and every
  camera's live view failing), the cause, and a workaround (remove the `url:`
  line, which is how the reference installation runs). It also has a
  troubleshooting entry.

## [2.37.3]

### Fixed

- **An SDES camera (battery or PTZ) on an installation with only Home
  Assistant's bundled go2rtc no longer re-wakes every 35-60 s after one view.**
  With nothing on port 1984 it was handed the add-on's push address
  (127.0.0.1:8554), where nothing listens. A view started a session whose
  publisher was refused every time: the session ended, reopened 10 s later,
  and kept a battery camera awake until Home Assistant restarted. 2.36.0 did
  the same; 2.37.0 fixed it by publishing into the bundled server, and 2.37.2
  brought it back when that was turned off. Once Home Assistant is running,
  such a camera now opens no session and logs one warning, which is also what
  happens with a go2rtc Home Assistant is pointed at on another host (name it
  with `AIDOT_GO2RTC_API` instead).

## [2.37.2]

### Fixed

- **WebRTC live view works again for every camera on an installation with
  only Home Assistant's bundled go2rtc.** 2.37.0 published AiDot cameras into
  that server. Home Assistant's go2rtc client reads the server's whole stream
  list on every WebRTC offer and cannot decode a published stream, whose
  publisher has no source URL, so while one AiDot camera published there every
  camera's offer failed with `MissingField: url`, AiDot or not. Measured on
  Home Assistant 2026.10.0 on 2026-10-11 with the WebRTC add-on turned off:
  offers for an AiDot camera and an unrelated RTSP camera both failed.
  Nothing is published into the bundled server now. Standard (DTLS) cameras
  keep their local serve there as in 2.36.0, and SDES cameras get no live view
  there, also as in 2.36.0.

## [2.37.1]

### Fixed

- **The repair issue for a light on another network is raised when the cloud
  calls that light offline.** 2.36.0 raised it only for a light the cloud
  reported online, but a light on the wrong subnet usually cannot reach the
  cloud either: on the reference installation the light the issue was written
  for (on a different subnet from Home Assistant's) reached the
  login ceiling and the cloud called it offline, so no issue appeared. Its
  address comes from this run's discovery, so the light answered a broadcast
  and is powered; that is enough. A failing light inside one of Home
  Assistant's networks still gets no issue.

## [2.37.0]

### Added

- **Cameras publish into Home Assistant's own go2rtc when no go2rtc answers on
  port 1984 (HA 2025.12 or later):** every camera except the standard (DTLS)
  battery models, which stay on the local serve, now gets direct publish, the
  AAC track and in-sync recordings on an install without the WebRTC add-on. An
  install whose add-on answers is unchanged. Before Home Assistant has finished
  starting, nothing is published into the bundled server. Known limit: an SDES
  battery camera is not streamed into the bundled go2rtc yet and stays
  unavailable there, with a one-time warning, because on it the camera could
  not be released when nobody is watching: the library asks the go2rtc API on
  port 1984 who is watching. A later library change is needed.

### Fixed

- **An SDES camera (battery or PTZ) on an install with only Home Assistant's
  bundled go2rtc was handed a push address nothing listened on;** a mains SDES
  camera now publishes into the bundled server (an SDES battery camera is not
  streamed there yet; see above).

## [2.36.0]

### Added

- **Devices the integration does not claim are listed in Diagnostics.** A hub,
  a plug or anything that is neither camera nor light shows up under
  `unclaimed` with its model, type and why (no usable key, no light control
  service), and the log line about them fires when the set changes rather than
  on every refresh.
- **A repair issue for a light on another network.** When a light's LAN login
  has failed to the library's ceiling and its discovered address is outside
  every network Home Assistant is on, Settings shows the light, its address and
  Home Assistant's networks. It clears once a local login gets through or the
  light is removed.

### Changed

- **Two option labels no longer carry their default.** "SDES fast connect
  (faster signaling, on by default)" and "SDES camera audio (on by default)"
  are "SDES fast connect" and "SDES camera audio", like every other option:
  the checkbox shows the state and the description says the default.

- **Battery cameras stream only while someone is watching.** Over 23 hours on
  the reference installation there were 41 battery-camera sessions: 39 started
  within 90 s of that camera's motion event (the integration's motion
  pre-warm) and each streamed about 120 s with nobody watching; the other 2
  were a dashboard opening every camera. A battery camera is no longer
  pre-warmed on motion (a notification's tap opens the cloud clip, not a live
  session), and a closed view now stops it within about half a minute of the
  last viewer leaving (plus Home Assistant's own 30 s for the HLS dialog).
  Before, a manual view kept a battery camera streaming 129 s (HLS dialog) to
  159 s (WebRTC card) after it closed: the library's 120 s idle window, plus
  that 30 s linger and a 10 s viewer-check interval. Mains cameras are
  unchanged.

  Because a battery camera is no longer pre-warmed on motion, its SD-card
  listing - which used to piggyback on that pre-warm - is no longer refreshed
  automatically on motion either. The per-camera refresh button still
  refreshes it on demand.

  This needs library 1.0.0rc45, which waits up to 60 s for a session's first
  viewer (`AIDOT_STREAM_STARTUP_GRACE_S`) so the short idle window above only
  applies after a real viewer leaves, and which releases a battery camera
  whose viewers cannot be counted.

- **Requires python-aidot-cameras 1.0.0rc45**, up from 1.0.0rc40: the battery
  change above depends on it, and the repair issue for a light on another
  network reads the light's LAN address and login state through it.

### Fixed

- **The SD card sensor's two string files agree.** `strings.json` named the
  sensor "SD card status" and had no state names, while the English
  translation already said "SD card" with "Card in slot" / "Slot empty"; the
  source file now carries the same, so the two cannot drift apart.
- **Option descriptions describe the current behaviour.** The mains warm-hold
  and startup warm-up descriptions quoted a cold start of 15-22 s that
  predates the cold-start work (a mains camera now starts in about 2.4-3.3 s);
  "Direct publish into go2rtc" said standard (DTLS) cameras stop using their
  local serve port, which they only do when the integration can reach go2rtc
  (with Home Assistant's bundled go2rtc they keep it); and the stream port
  base was described as serving SDES streams, when it serves standard cameras
  on that path.
- **The PTZ service description says which directions a camera gets** (the
  ones it advertises; the reference PTZ model advertises pan only), and the
  two-way audio service and its error message no longer say a live view must
  be open first: the talk service reuses a live session when there is one and
  otherwise opens its own.

### Tests

- **The direct-publish switch test follows the library's default.** It
  asserted that an unset `AIDOT_DIRECT_PUBLISH` means off, which stopped being
  true when library 1.0.0rc44 reached PyPI eight minutes after 2.35.0's last
  CI run; CI installs the newest library, so the suite went red with no change
  here. The unset case is now checked against the library's own answer.

## [2.35.0]

### Changed

- **Three fixes that were opt-in are on by default**: "Direct publish into
  go2rtc", "In-sync audio for recordings" and "Pin camera video to H.264".
  Each was validated on every camera model and has run on the reference
  installation since 2026-10-04; direct publish is what the other two are
  built on, and the pin is what stops a camera flipping to H.265 mid-session.
  A choice already saved in the options is kept; the labels lose their
  "(experimental)". Turn any of them off on its options page if a camera
  misbehaves with it, and say so in an issue.

## [2.34.4]

### Changed

- **The options are on three pages instead of two.** The streaming page had
  twelve fields, several of them experimental; its audio and recording
  settings (camera audio and gain, audio in HLS and recordings, in-sync audio
  for recordings, and direct publish, which the two HLS options are built on)
  now have a page of their own, "Audio and recordings". The first page is
  "Live view and connection". Nothing changes in what is saved.
- **A repair issue in Settings when go2rtc rejects stream updates.** A
  duplicate key in go2rtc's configuration file makes it reject every
  registration; the only sign was a log line. The issue names the condition
  and goes away once a registration succeeds.
- **The notification clip page says "Preparing the clip..." until the clip
  plays**, and says so when it cannot be played, instead of a blank player
  while the clip is converted for the phone.

## [2.34.3]

### Fixed

- **go2rtc's config file is no longer torn by a burst of registrations.** The
  WebRTC integration's go2rtc (1.9.9) saves each stream registration by
  reading its config file, patching it and writing it back, with nothing
  guarding that cycle. When Home Assistant starts, every camera registers at
  once, and two of those writes overlapping could leave the file with a
  stream listed twice - after which go2rtc rejected every registration, for
  every camera, until the file was fixed by hand. 2.30.6 only kept one
  camera's own registrations apart, and the file was torn again by two
  different cameras' on 2026-10-06. Every go2rtc write from this integration
  now waits its turn. (Reproduced against a private go2rtc first: 18 of 40
  bursts corrupted the file; with one write at a time, none.)
- The notification clip page's script is cached by the browser, so a tap
  needs no round trip to re-check it.

## [2.34.2]

### Fixed

- **The in-sync audio stream's secret stays out of Home Assistant's log.**
  The secret was part of the stream's address, and Home Assistant writes that
  address to its log when it cannot open a stream; python-aidot-cameras
  1.0.0rc40 (now required) carries it where Home Assistant masks it.
- **A notification's clip keeps its first seconds.** Reading the cloud's
  clip, the integration threw away everything it had read while working out
  the clip's format - the whole first part of the clip, about 3 s, often with
  the motion that triggered the notification. 2.34.1 hid the blank picture
  this left at the start; now nothing is lost (a 12 s clip is its full 15 s
  again). Clips cached by an older version are made again.
- **Notifications show the picture on an iPhone however they are sent** -
  through `notify.notify` or a notify group too, not only through the
  phone's own `notify.mobile_app_...` service. 2.33.1 recognised Apple
  devices by that service's name; the picture is now named as the
  notification's attachment for every target, which the iPhone, iPad and Mac
  app show in preference to the clip. Android is unchanged: picture and clip.
  Checked on an iPhone: a notification carrying the picture and the clip
  shows the picture.

## [2.34.1]

### Fixed

- **A notification's clip starts playing at once, without seconds of blank
  picture.** The cloud's clips start their timestamps a few seconds in, and
  the clip handed to Safari (where an iPhone opens a tapped notification)
  kept that offset - about 3 s of blank picture before anything played.
  Clips now start at 0; clips cached by an older version are made again.

## [2.34.0]

### Added

- **"Open the clip inside the Home Assistant app (experimental)"**, in the
  motion notification settings, off by default. Tapping a notification
  opens the clip's own link, which the iPhone app opens in Safari. With the
  option on, the tap opens a page in the Home Assistant app that plays the
  clip. (A link into the media browser does not work from a notification: the
  iPhone app re-encodes it and the media browser rejects it.) Checked on an
  iPhone: the tap opens the page and the clip plays in the app.

## [2.33.1]

### Fixed

- **Motion notifications on iPhone, iPad and Mac show the picture of what
  triggered them.** Each notification carried both the camera's picture of
  the detection and the event's video clip, and the Apple companion app
  attaches the clip when both are there. Fetching the clip (converted for
  the phone, or not yet uploaded right after the event) took longer than
  the app waits, so the notification arrived with no picture at all. Apple
  devices now get the picture, and tapping the notification still opens the
  clip; with no picture, they get the clip as before. Android is unchanged.
  Checked on an iPhone: today's notification showed no picture; the new one
  shows the person detection, and a tap plays the clip.

## [2.33.0]

### Changed

- **"In-sync audio for recordings" now covers SDES cameras without a second
  setting.** Turning it on also pins SDES cameras' video to H.264, as "Pin
  camera video to H.264" does: an SDES session that answers in H.265 cannot
  feed the in-sync stream, and with the pin off by default those cameras had
  quietly stayed on go2rtc. With the option off, nothing changes.
- **The in-sync stream is served under a secret path**, made fresh each time
  it starts, so another program on the Home Assistant host (an add-on sharing
  its network, for example) cannot read a camera's video from the stream's
  port and the camera's name. Requires python-aidot-cameras 1.0.0rc39.

## [2.32.0]

### Added

- **SDES cameras (the battery and PTZ models) join "In-sync audio for
  recordings"** when "Pin camera video to H.264" is on; without the pin they
  keep using go2rtc, because a session that answers in H.265 cannot feed the
  in-sync stream. Measured on the PTZ camera: a recording that started the
  camera and one that joined it running kept the stream's own sound-to-picture
  timing on every packet, and 16 pan steps put the motor's sound within -0.03
  to +0.08 s of the picture's movement. A battery camera still sleeps as
  before: on the rear battery camera, a recording's session ended about 150 s
  after it was requested with the option on and off alike, with no extra wakes
  in the 10 minutes after. Requires python-aidot-cameras 1.0.0rc38.

## [2.31.1]

### Fixed

- **Recordings and the HLS dialog of standard (DTLS) cameras keep picture and
  sound in step at every segment, and a recording no longer fails on a
  backwards decode time.** The M3 Pro's video claims it may reorder frames,
  which it never does; Home Assistant believed it and guessed each frame's
  decode time from the jittery frame times, so each HLS segment's picture
  started shifted by a varying amount, and a recording could fail outright
  with `non monotonically increasing dts`. python-aidot-cameras 1.0.0rc37
  states the truth in the copies it hands go2rtc and Home Assistant; measured
  through Home Assistant's own stream worker, every frame's timing now comes
  through unchanged, with "Direct publish" on and off. SDES cameras were not
  affected. Requires python-aidot-cameras 1.0.0rc37.

## [2.31.0]

### Added

- **"In-sync audio for recordings (experimental)" option, off by default.**
  A recording or HLS view that started while a camera was already streaming
  went through go2rtc, which lines the tracks up per viewer, so its sound
  trailed the picture by up to about 0.75 s, differently each time. With the
  option on, Home Assistant's HLS dialog and recordings of standard cameras
  read the camera's stream straight from the integration, with sound and
  picture on one clock. Measured on M3 Pro cameras: six recordings, two that
  started the camera and four that joined it running, all had identical
  sound-to-picture timing, and claps landed 0.02-0.08 s after the picture;
  one recording in six had failed outright before a fix to the stream's
  timing that ships with this. Needs "Direct publish into go2rtc" and "Audio
  in HLS and recordings" on. SDES cameras (the battery and PTZ models) and
  live WebRTC views are unchanged. Requires python-aidot-cameras 1.0.0rc36.

## [2.30.9]

### Fixed

- **Recordings and the HLS dialog no longer lose sound from a battery camera
  with motion in view.** With motion, such a camera often holds its audio for
  half a second or more and then sends it all at once; the audio track
  treated the pause as a quiet camera, filled silence, and then cut the late
  audio - up to about 10 s of sound in a 2-minute motion recording. Measured
  on an L2 battery camera: motion recordings that lost 3-12 s of sound each
  now lose none. Requires python-aidot-cameras 1.0.0rc34.

### Changed

- **The integration is listed as "AiDot Cameras"** in HACS and under
  Settings -> Devices & Services, instead of "AiDot" - the same name as Home
  Assistant's built-in AiDot integration for lights. Only the displayed name
  changes: existing setups, devices and entities are untouched.

## [2.30.8]

### Changed

- **Audio in the HLS dialog and recordings is now on by default.** The
  option's one limitation is gone: when a view or recording started a camera
  that was idle, the camera's buffered backlog of video made the sound run
  0.8-2.5 s ahead of the picture for that recording. python-aidot-cameras
  1.0.0rc33 starts the AAC track in step with that backlog - measured with
  claps in view of an M3 Pro, the sound is within 0.1 s of the picture on a
  cold start, where it led by about 2.3 s. The option loses its
  "(experimental)" label; on some cameras the sound still trails the picture
  by up to about a quarter of a second, as the README describes. Turn it off
  under Settings -> Devices & Services -> AiDot -> Configure -> Streaming to
  save the encode (about 2-3% of a CPU core per streaming camera). An install
  that already saved the options form keeps the choice it stored. Requires
  python-aidot-cameras 1.0.0rc33.

## [2.30.7]

### Added

- **Audio in the HLS dialog and recordings, as an experimental option.** Home
  Assistant's own HLS dialog (the Picture cards) and `camera.record` keep only
  AAC audio, and the cameras send G.711, so both have been silent since 2.30.4
  removed go2rtc's AAC transcode (it played about eleven times slow). The new
  "Audio in HLS and recordings" option has the camera library publish its own
  AAC copy of each directly published camera's audio, and the HLS path asks
  go2rtc for it; the URL every other caller gets is unchanged. **Off by
  default:** when a view or recording starts a camera that was idle, the audio
  can run up to about 2 s ahead of the picture for that recording. Needs
  python-aidot-cameras 1.0.0rc32, now the minimum.

### Fixed

- **SDES cameras' recordings and HLS play at real speed** (from
  python-aidot-cameras 1.0.0rc32). Their video ran about 7% slow and repeated
  frames the camera re-sends: a 2-minute recording held 129.7-130.9 s of video,
  and now 120.7-121.8 s. WebRTC views get the same timestamps.

## [2.30.6]

### Fixed

- **A recording or HLS view started shortly after a camera went idle no longer
  fails silently.** Home Assistant resolves a camera's stream source only when
  it creates a stream, and otherwise reuses the one it cached - even a stopped
  one. A battery camera's session is released 120 s after its last viewer, so a
  `camera.record` (or the Picture cards' HLS dialog) started in the next few
  seconds got the old stream. That stream pointed at a source that was no
  longer being published, so it answered 404, never re-opened the camera, and
  was then cleared by the integration's stale-stream check part-way through -
  so the recording never wrote a file. Measured on a battery camera: recording
  2 s after the session ended produced no file twice out of two; recording
  after the stale stream had been cleared produced a full file twice out of
  two. The integration now replaces a cached stream whose session has ended at
  the moment Home Assistant is about to reuse it, so the camera is opened
  again. A stream over a live session is reused exactly as before.

- **go2rtc no longer ends up rejecting every stream registration.** The go2rtc
  that cameras are registered with saves each registration by reading its
  `go2rtc.yaml`, adding the stream and writing the file back. Two
  registrations of the same camera at the same moment could both add it, and
  once a stream name appears twice go2rtc rejects every later registration -
  for any camera - with `400 yaml: unmarshal errors: mapping key "<name>"
  already defined`. Two registrations at once are ordinary: one runs for every
  WebRTC offer and every image request, and opening a dashboard sends both.
  2.30.3 kept cameras on go2rtc despite the rejection but did not stop the
  duplicate being written. Registrations and removals for the same camera
  now wait for one another; different cameras still register in parallel.

  If your log already shows `go2rtc: add stream 'aidot_...' failed http=400`
  on every view, your `go2rtc.yaml` already holds a duplicate that this
  release prevents but cannot remove. Delete one of the two identical
  `aidot_...:` entries (the key line and its `- rtsp://...` line below it)
  once; go2rtc accepts registrations again on the next view, with no restart
  needed.

Still requires python-aidot-cameras 1.0.0rc29; the library is unchanged.

## [2.30.5]

### Fixed

- **The direct-publish option no longer says the HLS dialog has sound.** Its
  description in the integration's options still promised that Home
  Assistant's HLS dialog "still carries audio" because go2rtc transcodes to
  AAC for it. 2.30.4 stopped offering that transcode - it was what made live
  views play about eleven times too slow - so the dialog is now silent, and
  the option text says so: live WebRTC views carry the camera's own audio, and
  the HLS dialog opened by the Picture cards does not.

- **The README says plainly which views have sound.** A new "Audio" section
  explains that WebRTC cards carry audio and the Picture cards' HLS dialog
  does not, and why; the quick start now gives sound as a second reason to use
  a WebRTC card; and Troubleshooting has an entry for live view playing in
  slow motion, pointing at 2.30.4. The same wording is in the wiki.

No behaviour change: the integration's code is identical to 2.30.4, and it
still requires python-aidot-cameras 1.0.0rc29.

## [2.30.4]

### Fixed

- **Live views no longer play about eleven times too slow.** This integration
  added an `ffmpeg:<stream>#audio=aac` source to every go2rtc stream so Home
  Assistant's HLS player had audio it can carry (its stream component keeps
  aac/mp3 and drops G.711). The go2rtc build the cameras are served by stamps
  that transcode on a 90 kHz clock while advertising `MPEG4-GENERIC/8000`, so
  the audio arrived stretched and every HLS viewer played in slow motion. The
  audio was never lost, only mis-timed. Measured on one camera, same stream,
  same 15 s wall-clock window: the passthrough arrived as a 15.000 s container
  and the transcode as 163.143 s. It was not camera-specific - five of five
  cameras across three models sat between 10.76x and 11.12x. Serving viewers
  through a newer go2rtc did not help either: offered this source, Home
  Assistant's own bundled go2rtc prefers it, because go2rtc serves a consumer
  from the first source whose codecs match, and relays the bad timestamps
  unchanged. The source is no longer offered.

  WebRTC viewers are unaffected and keep audio as G.711 passthrough. Home
  Assistant's HLS dialog now plays at the correct speed without audio, which is
  the deliberate trade - a silent stream at 1x beats an 11x one with sound.

  A camera that publishes rather than being pulled keeps its previous stream
  definition until its next live view, because those are not registered during
  setup; opening the camera once clears it.

## [2.30.3]

### Fixed

- **A camera no longer drops to HLS when go2rtc rejects the register call but
  is still holding the stream.** `_publish_to_go2rtc()` treated any failed
  `ensure_stream()` as "go2rtc cannot serve this" and returned None, which
  sends `stream_source()` down its local-serve fallback - Home Assistant's HLS
  pipeline - instead of go2rtc's low-latency path. go2rtc can reject the PUT
  while the stream stays registered: a duplicate stream key in its own
  `go2rtc.yaml` makes it answer *every* `PUT /api/streams` with
  `400 yaml: unmarshal errors: mapping key "<name>" already defined`, so one
  bad key takes every camera off the low-latency path, not just the camera that
  owns it. Nothing is logged as an error, so the only symptom is a camera that
  appears to play slower than real time. The stream list now settles it, and
  the fallback is reserved for a stream that is genuinely absent.

### Changed

- **Requires `python-aidot-cameras` 1.0.0rc29.** That release carries the
  matching fix for `prefer_go2rtc()`, so both call sites that could drop a
  camera onto the HLS path on a rejected register call are covered.

## [2.30.2]

### Changed

- **Requires `python-aidot-cameras` 1.0.0rc28.** That release stops a transient
  cloud-poll failure logging as an error. The poll re-reads a 600 s window and
  dedupes by event id, so a blip costs nothing; a run that outlasts the window
  still raises an error, and an unexpected failure still does so immediately.
  Motion notifications are unaffected either way - this is about which log
  lines are worth your attention.

## [2.30.1]

### Added

- **Says how to put a password on the go2rtc stream, and what the URL then
  looks like.** 2.30.0 noted that go2rtc could be made to authenticate and left
  it at that. It can, the URL is the ordinary
  `rtsp://user:pass@host:8554/aidot_<id12>`, and the README and wiki now show
  the config for it - verified against the go2rtc version Home Assistant ships:
  from another machine, missing or wrong credentials are refused and the right
  ones play. Loopback is exempt from that check, so a test run on the go2rtc
  host itself succeeds either way and proves nothing; that is called out too.
  Also states plainly that the cameras have no RTSP server of their own, since
  `rtsp://user:pass@camera` is the shape people reasonably expect.

## [2.30.0]

### Added

- **Documented what registering a camera with go2rtc exposes.** To serve the
  WebRTC live view, each camera becomes a go2rtc stream named `aidot_<id12>`,
  and anything that can reach go2rtc can then pull that camera as plain RTSP
  with no Home Assistant login. That is useful - point Frigate, an NVR or VLC
  at it and it shares the one session the integration already holds, rather
  than taking the camera's single viewer slot - and it is also the whole
  exposure, so both halves are now written down in the README and in a new
  wiki page. No behaviour changed: this is how the live view has always
  worked, it had just never been stated.

## [2.29.3]

### Fixed

- **The direct-publish option no longer claims HLS loses audio.** It did when
  the option first shipped; 2.26.0 fixed it by giving go2rtc an on-demand AAC
  source for that player, and the text was never updated. Verified on all three
  camera models through Home Assistant's own HLS path.

## [2.29.2]

### Fixed

- **A published camera's go2rtc stream no longer names the local port it never
  binds.** go2rtc will not hold a stream with no source, so the definition has
  to exist before the publish - and it was created with the camera's own local
  serve URL, which is exactly the port push mode does not listen on. That left
  a definition pointing at an address nothing of ours answers: go2rtc dialled
  it whenever no publisher was attached, and anything else that bound the port
  would have been served to viewers as that camera. Push cameras now get an
  unbindable placeholder instead; a camera that is genuinely pulled keeps its
  real serve URL.

## [2.29.1]

### Changed

- **Requires `python-aidot-cameras` 1.0.0rc27.** That release fixes the frame
  gap reporting on the direct-publish path (it could report a silence as
  dropped frames), stops a non-finite audio gain setting taking a stream down,
  and keeps two SDP file operations off Home Assistant's event loop - one of
  which Home Assistant was flagging as a blocking call.

## [2.29.0]

### Fixed

- **Direct publish no longer blanks standard (DTLS) cameras when go2rtc is
  the one bundled with Home Assistant.** That go2rtc is reachable by Home
  Assistant but not by this integration, which is exactly why those cameras
  are normally served on a local port that Home Assistant hands to go2rtc
  itself. With the option on they were instead pointed at an address nothing
  was listening on, and the live view stayed blank. Those cameras now switch
  to publishing only when this integration can actually reach go2rtc, and
  otherwise keep the local serve that works. Spotlight/PTZ and battery
  cameras are unaffected - publishing is their only path either way.

## [2.28.0]

### Fixed

- **Camera audio sounds like it used to with direct publish on.** That mode was
  sending a mains camera's audio exactly as the camera produced it, without the
  level correction the previous path applied - so a quiet camera stayed quiet
  and a loud one was never held back. The correction is back, and a silent
  camera no longer has its background hiss amplified.

### Changed

- **Requires library `1.0.0rc26`,** which also reports how long a live view
  went without a new frame, so a stall can be diagnosed from the log.

## [2.27.0]

### Changed

- **Direct publish takes H.264 cameras only.** A camera that negotiates H.265
  for a session keeps the previous streaming path for it, which has always
  carried H.265. The publisher is measured on H.264 across seven cameras, and
  a camera's H.265 has never gone through it - the spotlight/PTZ model picks
  its own codec and chose H.264 in 9 of 9 sessions when asked. Nothing changes
  with the option off, and nothing changes for H.264 cameras with it on.
- **Requires library `1.0.0rc25`.**

## [2.26.0]

### Fixed

- **Live view keeps its audio in the Picture-card dialog when direct publish is
  on.** That mode sends the camera's own G.711 audio, which Home Assistant's
  HLS player cannot carry, so the dialog played video with no sound. go2rtc now
  also gets a transcoding source for those cameras, listed after the live one:
  a player that needs AAC gets it (started on demand, stopped with its last
  viewer), and WebRTC cards keep the untranscoded audio. Nothing changes with
  the option off.
- **Requires library `1.0.0rc24`.**

## [2.25.0]

### Added

- **Direct publish into go2rtc (experimental option, off by default).** A new
  "Direct publish into go2rtc" switch in the streaming options turns on the
  library's in-process RTSP publisher (`AIDOT_DIRECT_PUBLISH`): no ffmpeg
  process per stream, no audio transcode for live view. With it on, DTLS
  (A000088) cameras publish into go2rtc too, the way SDES cameras already do,
  instead of being pulled from a local serve port - so they wait on the
  publisher reaching go2rtc rather than on a port. The HLS fallback plays video
  without audio in this mode. A library without direct publish leaves DTLS
  cameras on the pull serve.
- **Requires library `1.0.0rc23`.** That release carries the publisher this
  option switches on, plus a fix for the standalone `aidot-go2rtc` CLI's
  stdout mode, which served no media.

## [2.24.5]

### Fixed
- **A clear message when you tap a listed-but-not-playable recording.** SD recordings are listed for reference, but Home Assistant cannot pull a clip off the camera's card - only the AiDot app can. Tapping one (or any non-playable listing row, such as "No cloud recordings") used to fail with a cryptic `Invalid identifier: ...`. The media browser resolves any tapped row whether or not it is marked playable, so those rows now explain themselves: an SD clip points you to the AiDot app, and other listing rows say they are a listing, not a playable recording.
- **Requires library `1.0.0rc22`.** Its only change is observability - a cloud-call timeout now logs an identifiable exception instead of a blank line - so nothing you use behaves differently.

## [2.24.4]

### Fixed

- **A clip tapped seconds after its motion push no longer shows "clip transcode
  failed".** A motion push fires the instant motion is detected, but the cloud
  takes a few seconds to finish the recording, so a tap right away reached the
  clip proxy before the playback URL existed. The proxy returned a bare 502
  "clip transcode failed" for that - though no transcode was even attempted -
  the same response it gives when ffmpeg genuinely fails. Now the proxy waits a
  bounded few seconds for the clip to become available (so the common case just
  plays), and if it still is not there answers 503 "clip not ready yet, try
  again shortly" with Retry-After, distinct from a real transcode failure
  (still 502). Tunable with AIDOT_CLIP_READY_RETRIES / AIDOT_CLIP_READY_DELAY_S.
- **Downloading diagnostics no longer logs "Detected blocking call ... inside
  the event loop".** The library version lookup reads package metadata from
  disk; it now runs in Home Assistant's executor instead of on the event loop.
- **Requires library `1.0.0rc21`.** Its fixes reach you here as: a battery
  camera that answers and then goes quiet is retried after about 20 s instead
  of leaving the live view spinning for 75 s, and a DTLS camera session that
  never delivers a keyframe is now treated like one delivering no video at all,
  so the existing give-up-and-retry handling applies to it instead of it
  counting as a working stream that shows nothing.

## [2.24.3]

### Fixed

- **A failed hub-id stash can no longer take the whole entry down.** `2.24.1`
  caches the account hub's registry id during setup so entities can nest under
  it on Home Assistant 2026.9. The assignment was guarded with try/except, but
  the handler called a logger that module never defined - so the guard would
  have raised `NameError` out of setup *before* any platform loaded, taking every
  aidot entity with it. The exact outage it was written to prevent.

  Unreachable on today's coordinator, and caught by review rather than a user;
  the repository's own lint gate had been flagging it since `2.24.1` while the
  test suite stayed green. A test now drives setup with a runtime object that
  refuses the stash and asserts the platforms still load.

- **Requires library `1.0.0rc20`.** Its fixes reach you here as: snapshots on
  an SDES camera are bounded again (`rc19`'s arrival stamping had silently
  defeated the bound), and a session the cloud declares void now re-logs in
  directly instead of first spending a refresh attempt that could leave the
  entry stuck.

## [2.24.2]

### Fixed

- **Requires library `1.0.0rc19`, which stops a camera's own backward
  timestamps from reaching the muxer.** The battery L2 emits a packet that is
  the next in sequence, that nobody asked to be resent, and whose timestamp is
  ~1.7 s in the past - on a 30-second period. The serve now stamps by arrival
  instead of trusting the camera's clock.

  Measured on a real install, controlled five-minute views:

  | | before | after |
  |---|---|---|
  | backward-DTS warnings | 6.1-6.8 per streaming-minute | **0** |
  | video vs audio start | 2.7-3.9 s apart | **0 ms** |
  | decode errors | unchanged | unchanged |

  What you should notice: recordings and HLS on a cold battery camera were
  liable to fail with a muxer error about non-monotonic timestamps, and
  shouldn't now. Live view was never affected - ffmpeg was already absorbing it
  - but audio and video now start together instead of video lagging by seconds.

## [2.24.1]

### Fixed

- **Home Assistant 2026.9 took out 50 entities across 11 domains, six cameras
  among them.** 2026.9 removed `via_device` from `DeviceInfo` and turned passing
  it into a `RuntimeError` raised from inside
  `device_registry.async_get_or_create`. It surfaces as
  `Error adding entity None for domain camera with platform aidot`, and the
  entity is never added at all - so cameras, switches, sensors and the rest
  simply read *unavailable* after upgrading.

  The link to the AiDot hub device now uses whichever spelling the running
  Home Assistant declares. The two are not interchangeable: `via_device` takes
  an identifier tuple, `via_device_id` takes the hub's registry id, so the id is
  captured at setup where Home Assistant already returns it.

  If the hub cannot be resolved on a new Home Assistant, the device links to
  **nothing** rather than falling back to the key that raises. Losing the
  grouping is cosmetic; losing the entity is not.

### Changed

- **A guard against the next removal like it.** A test now refuses to emit any
  `DeviceInfo` key the *running* Home Assistant does not declare, whichever
  version that is.

  Upgrading the test pin could not have caught this and still cannot: the
  newest `homeassistant` on PyPI is 2026.2.3, while Home Assistant OS ships
  2026.9.x - so the version that broke here cannot be installed in CI at all.
  CI now prints the Home Assistant it actually tested against on every run, so
  that gap is visible in the log rather than assumed from the job name.

## [2.24.0]

### Added

- **Light behavior** -- whether the floodlight comes on **Constant** or
  **Flash** when it triggers. The third setting under *Light when someone
  appears*, and the one that was missing.

  It was held back in 2.23.0 because the write was acknowledged and the value
  never changed. That turned out not to be about the setting at all: a battery
  camera was never given time to wake before the command arrived behind its own
  wake. Fixed in library `1.0.0rc18`, which this release requires, and the
  write now lands on a sleeping camera -- verified by reading the value back off
  the camera, which is the bar a control has to clear here.

  Gated on the **model declaring the setting**, like the duration, so it appears
  on the battery L2 line and not on the M3 Pro line. A value the camera reports
  that is not one of the two offered reads as *unknown* rather than being shown.

### Fixed

- Battery cameras dropped control commands generally, not just this one. The
  wake and the command were sent together, so a sleeping camera was still coming
  up when the command arrived. Any setting on a battery camera should be more
  reliable on this release; that fix is in the library.

## [2.23.1]

### Fixed

- **The "Light stays on for" control appeared on cameras that ignore it.**
  2.23.0 offered it wherever the cloud reported a value. On an A000088 the
  cloud reports `LingerDuration: "30"` while the camera, asked directly on the
  LAN, has no such setting and silently discards the write. Three of the five
  controls on a seven-camera fleet were therefore controls that could never
  work.

  It is now gated on the **model declaring the setting** in its product
  profile, which is what the vendor app gates on. In practice that means the
  duration control appears on the battery L2 models and no longer on the M3
  Pro line.

  If you installed 2.23.0, the stale control is **removed from your entity
  registry** on the next start rather than being left behind as a permanently
  unavailable entity. Removal is keyed on the model not supporting it, never on
  a camera simply not having answered yet.

- **Light brightness is deliberately unchanged.** The A000088's profile omits
  `Dimming` too, but the camera really has it: a LAN write was applied by the
  camera and echoed back by the cloud. Gating that one on the profile would
  have removed a control that demonstrably works, so it stays gated on the
  reported value. The asymmetry is evidence-based, and both halves are pinned
  by tests.

## [2.23.0]

### Added

- **The settings under "light when someone appears".** The switch that turns
  the camera's floodlight automation on has shipped for a long time -- the
  vendor app calls it "When Someone Appears". Two settings that sit under it in
  the app now have controls of their own:

  - **Light stays on for** -- 20, 30, 40 or 50 seconds. Exactly the four the
    camera offers; it is not a free range.
  - **Light brightness** -- 10 to 100. The floor is **10, not 0**: zero is
    outside the range the camera accepts, and "off" is the floodlight itself.

  Both only appear on cameras that actually report the setting. A camera that
  reports neither gets neither entity, rather than two controls stuck at
  *unknown*.

### Changed

- The floodlight-automation switch is now called **Light when someone appears**,
  which is what it does. Its entity ID is unchanged, so existing automations and
  dashboards keep working.

### Not added, on purpose

- **No light-behaviour control** (Constant / Flash). The camera reports the
  setting and the vendor app offers it, but the write is acknowledged and the
  value never changes -- six attempts across two models, every read-back
  unchanged, while the two settings above landed within four seconds on the same
  camera in the same session. A control that reports a setting the camera never
  applied is worse than no control, which is the same reason there is no
  resolution select.

## [2.22.0]

### Added

- **Automatic siren controls.** Three new switches per camera: **Automatic
  siren**, and whether it fires **on motion** or **on a person**. Separate from
  the existing siren entity, which sounds it right now -- these decide whether
  the camera does so by itself.

  They are named for the consequence rather than the setting, because turning
  the first one on is a decision to let a siren go off in your house. The master
  and the two triggers are independent entities, and changing a trigger cannot
  arm the master.

  A camera that has not answered yet shows **unknown**, not *off*. A confident
  "off" would read as "the siren will not sound" without the camera having said
  so. Battery cameras are asleep and answer nothing here, as with the other
  camera settings.

  Requires library `1.0.0rc15`.

## [2.21.1]

### Fixed

- **Requires library `1.0.0rc14`,** in which every camera session now tells the
  camera what kind of client it is. One character of the session identifier
  carries a client class, and the library had been filling it with a random
  value -- announcing a class the vendor does not define eleven times in
  sixteen. It now announces the same class the vendor's own web app does.

  Nothing you can see changes. It was screened on real cameras before shipping,
  including under the conditions that broke an earlier attempt at this, and the
  class involved is not one that alters how the camera manages a session.

## [2.21.0]

### Added

- **Your cameras can tell a person from a car from a parcel from a pet, and now
  Home Assistant can too.** Four new switches per camera -- **Human detection**,
  **Vehicle detection**, **Package detection** and **Pet detection** -- under
  the camera's device page.

  Until now this integration offered motion on/off and a sensitivity number,
  while the camera was already doing the harder work: on a stock M3 Pro and PTZ,
  human detection reads as *on* out of the box. That distinction never reached
  Home Assistant, so an automation could not say "only when it is a person" from
  the camera's own detector.

  The switches appear once the camera has answered, like the sound detectors --
  it is a slow round trip, not a cloud attribute. A camera that has not answered
  shows **unknown**, not *off*: battery cameras are asleep and answer nothing
  here, and four switches confidently turned off would be a state the camera
  never reported.

  Requires library `1.0.0rc13`.

## [2.20.3]

### Fixed

- **Requires library `1.0.0rc12`, which stops the integration flooding your
  Home Assistant log.** Home Assistant's own rate limiter was firing against
  it -- twice in ten minutes on an idle system with three cameras connected.

  The library reports a session's progress through a channel that was built for
  its command-line tool: when something is showing those messages on a screen
  they are logged quietly, and when nothing is, the log becomes the channel and
  they are logged at INFO. Running inside Home Assistant, nothing ever shows
  them, so per-packet diagnostics ended up at the same level as the handful of
  lines that describe a session starting. Measured over 11.7 hours on a live
  system with eight cameras, INFO lines from the library fall from 39584 to
  437 -- from roughly 3400 an hour to 37. The lines that describe a session are
  deliberately kept.

  If you turned this integration's logging down to `WARNING` to escape the
  noise, you can put it back to the default.

- **A camera's decrypted audio is no longer written to your log in the clear.**
  One diagnostic dumped a packet's full decrypted contents as hex at INFO. It
  is now bounded to a short prefix.

- **A failed camera connection now reports which transport failed.** The
  diagnostic that explains a connection failure could stop at the first
  transport it could not read -- hiding the rest, in a report whose whole
  purpose is finding the broken one -- and could raise an exception of its own
  into the WebRTC stack while doing it.

## [2.20.2]

### Fixed

- **Requires library `1.0.0rc11`,** which corrects how every camera session
  identifies itself during connection setup. The offer carried a separate ICE
  username and password for each media track, but only the first pair survives
  into the message the camera actually receives -- so the camera held the audio
  pair while the video socket kept signing with the video one, a password the
  camera had never been given. Nothing looked broken, because the cameras
  tolerated it, but it was wrong on every session on the SDES path. The offer
  now carries one pair for the whole session, which is what the camera holds and
  what the vendor's own app sends. The credentials also use the character set
  the standard defines; the previous ones put an out-of-spec character into
  about half of all passwords.

- Carries `1.0.0rc10` as well, which was released after `2.20.1` pinned `rc9`.
  A camera that cannot stream at all -- one that has dropped off the WiFi, say
  -- now abandons the attempt instead of launching an ffmpeg that immediately
  fails, measured at 11 attempts and 6 stalls in 25 minutes before the fix.
  Press-to-talk, the siren and snapshots are explicitly never abandoned by this.
  A battery session no longer loses its audio when the first packets arrive a
  fraction of a second after the wait ends, and a malformed
  `AIDOT_ABANDONED_MEDIA_GRACE_S` no longer stops the integration loading.

## [2.20.1]

### Fixed

- **Requires library `1.0.0rc9`,** which closes three issues found reviewing the
  connect-latency work that `2.20.0` shipped. The shortened wait for the
  broker's echo is now per camera -- a camera seen to echo goes back to the
  original two seconds on every later view, so a camera whose echo is merely
  slow cannot quietly lose the branch that echo drives. The broker's echo of our
  own answer is no longer mistaken for the camera's, which could leave a session
  trying to connect to itself. And two views of one camera opening at once no
  longer disturb each other's handshake.

- The cold-start figure for SDES cameras in the README said 6.7 s; it is about
  2.5 s since `2.20.0`.

## [2.20.0]

### Changed

- **A camera on the SDES path opens in about 2.5 s instead of 6.7 s.** All of
  the work is in the library (`1.0.0rc8`), which this now requires; the
  integration change is the requirement itself.

  Two waits on the connect path were spending time on things that had already
  happened. The ICE responder window was written when the camera's answer
  arrived after it closed, and an earlier speed-up inverted that -- so the
  window sat for seconds holding the credentials it was waiting for. And the
  wait for the broker to echo our own request back was a flat 2 s that, across
  18 hours of one deployment, expired every single time without the echo ever
  arriving.

  Measured on the reference PTZ over five consecutive cold opens: time to first
  media 6702 ms -> 2489 ms, and 2695 ms over eight opens of the shipped build.
  Battery cameras and the DTLS models take neither wait and are unchanged.

## [2.19.12]

### Fixed

- **A battery camera's first view failed about half the time.** The integration
  handed Home Assistant the stream URL after 8.5 s whether or not the camera was
  ready, and a cold battery open attaches its publisher anywhere between 5.5 s
  and 11 s -- so on the slow half the card asked go2rtc for a stream that had no
  publisher yet, got a connection refused, and stopped. That 8.5 s exists to fit
  Home Assistant's 10 s limit on the HLS path, and that path is the only caller
  under it: the WebRTC provider and third-party cards have no limit at all. The
  HLS path keeps its budget and every other caller now waits long enough for the
  camera.

- **Half a second of dead time on every cold view.** The wait for the camera's
  publisher ended on a one-second poll, so it regularly sat there after the
  publisher had already arrived. It now polls four times a second.

- **A battery camera's first view could still fail while the camera was seconds
  from streaming.** A cold battery open is mostly the camera waking, and that
  wake is wide: measured on one camera in one day it announced itself +0.9 s,
  +5.4 s, +5.9 s, +10.9 s and +27.9 s after the request. Most of those reach the
  card in 8-13 s; on the slowest, media arrived at +46.7 s and the view had
  already given up 1.7 s earlier. Battery cameras now get a budget sized by that
  wake rather than by the handshake, so the view waits -- showing Connecting and
  then Buffering -- instead of failing. Mains cameras keep the short budget and
  still fail fast when they are genuinely unreachable.

### Changed

- Requires `python-aidot-cameras` 1.0.0rc7, which shortens a battery camera's
  first connect: it keeps a waking camera awake through its own handshake
  instead of letting it fall asleep partway, gives up on a stalled attempt in
  favour of the retry that works, and removes 1.25 s of dead waiting from every
  open of a PTZ or battery camera.

## [2.19.10]

### Fixed

- Clip links inside notifications now survive a Home Assistant restart. The
  link-signing key used to live only in memory, so every restart invalidated
  the links in notifications already delivered; it is now kept in Home
  Assistant's storage and links stay valid for their full lifetime (a week
  for notification links, six hours for Media-browser ones).

## [2.19.9]

### Fixed

- **Camera extras stopped updating, permanently.** Home Assistant eager-starts
  background tasks, so a fetch that finished without ever suspending -- an older
  library wheel with no such getter, or no live session -- ran its whole body,
  including its `finally`, inside `async_create_background_task`. The in-flight
  slot and the task handle were the same variable, so that `finally` cleared it
  and the already-finished task was then assigned back over it. From that moment
  every poll read "one already in flight" and no camera fetched Wi-Fi, SD-card or
  sound-detection details again for the life of the config entry. The guard is
  now claimed before the task is created and is never written afterwards.

- **A refused sound-detection write looked like a successful one.** The switch
  discarded the setter's return value, but the library returns `False` -- writing
  nothing -- when the camera does not answer `soundAlgorithmGet` or does not
  report the requested key. The switch moved, the read-back quietly reverted it,
  and no error was ever shown. A refusal now raises, like every other switch here.

- **One sound-detection toggle could block every switch on the account for over
  a minute.** The read-back after a write re-fetched all three extras at a 25 s
  timeout each, inside a service call on a platform that serialises them. It now
  asks only for the key the write changed.

- **A camera that answers nothing polled six times too often, forever.** The fill
  cadence counted stored values, and a `None` answer stores nothing -- so a model
  that does not implement one of these actions never completed the set and stayed
  at the fill rate for good. A key now counts once it has been asked for.

- **A config-entry reload left a fetch running against a dead coordinator**,
  holding it and its device client alive and then writing to them. The task is
  cancelled on unload; background tasks are otherwise only cancelled at Home
  Assistant shutdown.

- **An error inside entity creation vanished silently.** A `try/except
  AttributeError` meant to tolerate a coordinator without listener machinery also
  swallowed anything the listener callbacks raised, so a platform that hit an
  unexpected shape simply never created its entities, with nothing in the log.

- **Motion prewarm pushed to a stream go2rtc had not accepted.** The registration
  call returns `None` without raising when go2rtc is disabled or the request
  fails, and pushing anyway aimed RTSP at a name go2rtc did not know: the publish
  was refused and the ffmpeg and retry loop churned against a camera nobody was
  watching. Prewarm now stops instead.

- **Seven sound-detection switches were untranslatable**, named from a hardcoded
  English table instead of a translation key, and an unrecognised detector was
  rendered "Smoke t3". They use translation keys now.

- **`strings.json` had no names for three sensors and four switches** that
  `translations/en.json` did have, and listed two entities that no longer exist.
  CI only checked that the files parse; a test now checks that every declared
  translation key has a name in both files and that the two agree.

- **The three new diagnostic sensors were enabled by default** while every other
  camera diagnostic here is opt-in, so the Wi-Fi network name went into the
  recorder and diagnostics downloads without being asked for.

### Changed

- Requires `python-aidot-cameras>=1.0.0rc6`, for the reply matcher that treats an
  echoed `seq` as a preference rather than a requirement -- without it a camera
  that does not echo it reads as silent, which is the same read path the
  sound-detection fixes above are about.

- Corrects two claims about 2.19.8 below: battery cameras get no sound-detection
  switches at all rather than switches reading "unknown", and the Wi-Fi network
  sensor is named to match the existing Wi-Fi signal sensor.

## [2.19.8]

Requires python-aidot-cameras 1.0.0rc5.

### Added

- **Sound detection switches.** The cameras can listen for glass breaking, a
  smoke alarm, a baby crying and a dog barking, and none of it was visible in
  Home Assistant. Each detector a camera reports becomes its own switch, named
  from the camera's own key list rather than a fixed table, so a model that
  reports something new still gets a switch. Mains cameras only -- reading these
  costs an MQTT round trip and a battery camera would have to be woken for it,
  so those get no sound switches rather than switches that never resolve. A
  mains camera that has not answered yet reads as unknown rather than off, since
  a row of off switches would claim a state it never reported.
- **Wi-Fi network, SD card total and SD card used** as diagnostic sensors,
  disabled by default like every other camera diagnostic here -- the network
  name in particular should not land in the recorder unless somebody asks for
  it. The SD figures carry no unit: the camera reports bare numbers whose units
  are unconfirmed, and declaring bytes would render a number that looks
  authoritative and could be wrong by a factor of a million.

These come from the camera itself rather than the cloud device record, so they
refresh on a slow cadence (half an hour) instead of the five-minute attribute
poll, and battery cameras are never woken for them.

## [2.19.7]

Requires python-aidot-cameras 1.0.0rc3, which fixes late-joining viewers being
spliced onto audio instead of a video keyframe. An existing install already
satisfied the previous requirement, so the pin moves to make sure the fix
actually reaches it.

### Fixed

- **Push cameras no longer register a go2rtc producer on a port nothing binds.**
  In SDES push mode nothing ever binds the local http serve - the media is
  published into go2rtc over RTSP instead - so registering that serve at setup
  created a stream whose only producer was a dead port, for every camera,
  viewed or not. A viewer's offer then died on it with
  `dial tcp 127.0.0.1:189xx: connect: connection refused` while the card sat on
  "Loading..". The stream definition is now created only immediately before a
  publish, so the placeholder never outlives a publisher that is on its way.

## [2.19.6]

Requires python-aidot-cameras 1.0.0b34, which fixes the A001064's streaming
interruption at its cause and makes SD card listing work on SDES cameras.

The library never sent an SCTP acknowledgement, so the camera's control channel
retransmitted until it gave up and tore the association down about a minute into
every session. Its own keepalive watchdog then ended the whole session twenty
seconds later. That is the roughly-every-two-minutes interruption on the PTZ, and
it is also why PTZ control, two-way audio and on-device recordings stopped
answering after the first minute of a view - they all ride that channel.

### Fixed

- **An empty on-device folder no longer blames the camera model.** The message
  said "some models do not report their card contents", on the strength of one
  camera that answered nothing to five requests. The camera had replied; the
  reply arrives in several fragments and the library discarded them. No model on
  the reference fleet is known to lack these commands, so the message no longer
  sends anyone looking for a limitation that may not exist. "The camera did not
  answer" now means what it says.

## [2.19.5]

No functional change from the final 2.19.4. This exists only so the fixes below
actually reach installs.

2.19.4 was republished in place after two further changes - the clip now rides
in the notification, and the inline-header note was corrected. HACS decides
whether to offer an update by comparing version strings, so anyone who installed
2.19.4 during the window before the republish would have been left on the
earlier build with no update ever offered. A new version number is the only
thing that reaches them.

If you installed 2.19.4 after the republish you already have this code; the
upgrade is a no-op.

## [2.19.4]

### Fixed

- **The clip now plays inside the notification itself.** Motion notifications
  carry the event clip in the companion app's `video` field, so the app pulls
  frames from it and animates them in the notification - the clip is visible
  without opening anything. Tapping still opens it full size.

### Changed

- Event clips are served with `Content-Disposition: inline`, the correct header
  for content meant to be played rather than saved.

  This was first written up as fixing a download-instead-of-play bug on
  Android. That was wrong, and the entry is corrected rather than left standing:
  the companion app's `createOpenUriPendingIntent` only hands a URL to the
  system (where a download could happen) when it is ABSOLUTE. The link in these
  notifications is relative, so the app navigates its own frontend to it and
  never takes that path. The header is right on its own terms and is kept; it
  was not fixing the symptom claimed.

## [2.19.3]

### Fixed

- **A motion notification that never arrived was recorded as sent.** The
  dispatcher called the notify service without waiting for it, so the platform's
  actual failure - a stale companion-app registration, a revoked token, an
  unreachable push service - happened afterwards where nothing observed it. The
  send is now awaited, so a failure is logged and the "no notification target"
  warning is no longer cleared on the strength of a delivery that was never
  attempted. For a feature whose entire value is that the message got through,
  silent total failure was the worst possible mode.

- **Clip links in notifications expired after 6 hours.** That window was chosen
  when only the media browser minted them, where a link is tapped moments after
  browsing. Notifications mint the same link when the motion happens, so one
  arriving at 23:00 and tapped at 08:00 was rejected. Links inside notifications
  now last a week. Replay is still bounded: the signing key is regenerated on
  every restart, so no link outlives one.

- **An entry that had turned off SDES serve mode was stuck on the mode that
  jams.** 2.19.0 removed the toggle from the options page because publishing
  into go2rtc is the mode that works - but the camera platform kept reading the
  stored key, so anyone who had switched it off in 2.18.x stayed on the pull
  serve with no way left to change it. The stored value is now ignored.

## [2.19.2]

### Fixed

- **Requires library 1.0.0b33, which recovers every H265 session on an
  A001064 PTZ.** The library used to demux a camera's media by a fixed
  payload-type table (96/97/98 video, 0/8 audio). Measured across 107 opens
  on one camera, 15 of them (14%) negotiated H265 on payload type 0 and said
  so in the answer, then sent video on pt=0 while audio ran on pt=8 - so the
  fixed table posted the whole video stream to the audio side. Those sessions
  produced no picture, spent 82 seconds discovering it, and then reopened.
  b33 demuxes by the answer instead. Verified on hardware across seven H265
  sessions, every one of which now reaches the serve in about 11.5 seconds
  instead of failing at 82.

  Scope of that claim: it restores the session and produces a real H265 stream
  where there was none. Whether a given player renders H265 is a separate
  question this does not change - H265 playback support varies by browser and
  by pipeline, and no H265 session has yet been watched end to end through a
  viewer.

  The floor is raised rather than left at `>=1.0.0b32` because b32 already
  satisfies that specifier, so an existing install would never upgrade and
  would keep the defect.

## [2.19.1]

### Changed

- The streaming options page is titled "Streaming and connection", matching
  its menu entry.
- The notification target list now offers the legacy `notify.notify` group
  target alongside the other notify services.
- The mirror `strings.json` carries the same connection-mode wording as the
  rendered `translations/en.json`.

## [2.19.0]

### Added

- **Motion push notifications.** The options page now has a menu. Under
  **Motion notifications - targets and wording** choose the notify services to
  send to (any `notify.*` service, for example a phone running the companion
  app; you can also type a service name), a per-camera cooldown, and the title
  and message. Under **Motion notifications - per camera** pick a camera and
  choose Off, All motion and person events, or Person only, with an optional
  list of targets that overrides the defaults for that camera. Placeholders
  for the wording: `{camera}`, `{event}`, `{event_title}`, `{time}`,
  `{device_id}`.

  Each notification carries the event's still image, and tapping it opens the
  clip through the integration's own player. Repeated notifications for the
  same camera replace each other instead of piling up. A person detection is
  delivered even inside a cooldown that plain motion started.

  Changing any notification setting takes effect on the next event without
  reloading the integration, so live streams are not interrupted by it.

  Known limitation: the clip link inside a notification is signed with a key
  that is renewed each time Home Assistant starts, so after a restart the
  links in notifications delivered before it stop working (the still image
  and the notification itself are unaffected). Open the clip from the Media
  browser in that case.

### Removed

- The **SDES adaptive fast-with-fallback** option. It was experimental, off by
  default, and a failed fast attempt cost about 40 seconds before the fallback.
  The library keeps its own environment switch for anyone who wants to test it.
- The **SDES serve mode** toggle is no longer on the options page. Publishing
  into go2rtc is the mode that works; the pull serve it could switch to is the
  one that jams under Home Assistant. An entry that had turned it off keeps
  its stored setting.

## [2.18.1]

### Changed

- **Library floor raised to `python-aidot-cameras >= 1.0.0b32`**, which makes
  live streams survive a camera that briefly stops transmitting:
  - The serve now tolerates up to 30 seconds of input silence on mains
    cameras (battery cameras keep the fast 10 second default - their silences
    are real sleeps that only a reopen ends), so a transmit gap the link
    recovers from no longer kills the stream outright.
  - When media that had started goes silent, the bridge re-sends the session's
    start trigger a few times and requests an immediate keyframe on resume,
    so a stream that can recover in place does so without a cold reopen.
  - The existing watchdog-and-reopen path is unchanged and remains the
    fallback, so worst-case behavior is no worse than before.

  Measured on a pan-tilt model that periodically drops off the network for
  about a minute at a time: recovery now takes as long as the camera's own
  outage and no longer compounds it. A floor that merely permits a version
  never installs it, so this release exists to actually deliver the library
  update to existing installs.

### Added

- **Connection mode is now honest, plumbed, and verifiable.** The option's
  default was labeled "Relay" while actually meaning "either path, LAN
  preferred" - it is now labeled **Automatic - LAN preferred, relay
  fallback**, which is what it always did: every camera that can reach Home
  Assistant directly streams over the LAN, and only a camera with no direct
  route rides the cloud relay (verified on a seven-camera fleet: six direct,
  one relayed). LAN only keeps its meaning, and battery cameras keep the
  relay regardless - it is their only path back from a cloud wake. The choice
  now also travels to the streaming library as `sdes_connection_mode`.

- **Diagnostics reports `media_path` per camera** - `direct` or `relay`, the
  path the live session's media is actually taking, stamped from the first
  packet's source address. The option states a preference; the camera decides;
  this is the receipt. A label, not an address, so nothing new to redact.

- There is deliberately **no relay-only option**. It was built and measured:
  even with the offer's connection address moved to the relay allocation and
  the TURN permission pre-installed, both camera families still dialed the
  direct path (the firmware learns our address from ICE probes and replies to
  wherever packets came from). An option that says relay-only while sessions
  run direct is a control that lies - the standard that removed the
  resolution select in 2.11.9. The library keeps an experimental env knob
  with the limitation documented.

Requires library 1.0.0b31 (`sdes_connection_mode`, `media_path`).


All notable changes to the AiDot Home Assistant integration are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/); versions
match the `version` in `custom_components/aidot/manifest.json`.

## [2.17.11]

### Fixed

- **Streams no longer churn for the first minutes after an update or core
  restart.** The library caches each camera's H.264 decoder parameters and
  injects them when a stream starts, so playback does not have to wait for an
  intact keyframe; that cache lived in the container's home directory, which
  is wiped every time the container is recreated. After each update, every
  camera's first stream start ran without the cache, and cameras on weak
  wireless links could take several attempts to come up - visible as cards
  going blank and reconnecting on live views right after a restart. The cache
  now lives under the Home Assistant config directory and survives updates.
  An explicit `AIDOT_SPROP_DIR` environment setting still wins.

## [2.17.10]

### Changed

- **Requires library 1.0.0b30.** Carries the credentials fix (a configured
  country other than US now reaches the cloud login on the password path,
  and the login password is no longer exported to spawned helper processes)
  and a reviewed quality pass over the camera-feedback internals: the
  retransmission, keyframe-request and bandwidth-feedback paths now share
  one send implementation, and their bookkeeping costs the packet loop less.
  No user-visible behaviour change is intended; updating puts the reviewed
  code into service ahead of the 1.0 release candidate.

## [2.17.9]

### Changed

- **Two expected-behaviour notes in the README's troubleshooting section**,
  so they reach HACS installs: a battery camera's first view after a long
  sleep can fail once and succeed on the automatic retry, and a camera
  removed at the vendor stays registered (unavailable) until deleted in
  Settings -> Devices & Services. Documentation only; no code change.

## [2.17.8]

### Changed

- **Examples and test fixtures use neutral names and synthetic addresses.**
  The README's card example, one changelog line, and a handful of test
  fixtures referred to specific devices and addresses from the reference
  installation. They now use generic names and reserved private addresses.
  No code change; the diagnostics redaction these fixtures exercise is
  unchanged and re-verified by the same tests.

- The note explaining why there is no resolution/quality select entity now
  carries the 2026-08-23 bitrate measurement alongside the original
  dimensions evidence: the command is acknowledged and has no effect on
  either codec the camera produces, so a control would report a setting the
  camera never applied.

## [2.17.7]

### Changed

- **Camera control messages now match the vendor app byte for byte.** Requires
  library 1.0.0b27.

  One field in the message header was being filled with a random number where
  the app uses a running counter tied to the live view. Everything else already
  matched. No behaviour is expected to change -- pan, tilt and two-way audio
  worked before and were re-tested on hardware after the change -- but it
  removes the last known difference between what this integration sends and
  what the app sends, which matters when diagnosing controls the camera
  acknowledges and then ignores.

## [2.17.6]

### Fixed

- **Fewer stalls on a camera with a weak signal, continued.** Requires library
  1.0.0b26.

  When packets go missing the camera is asked to resend them. On a link that is
  already carrying as much as it can, a burst of those requests costs more than
  it recovers -- measured on the affected camera, loss rises steadily with how
  much the camera is sending, from 0.4% up to 7%. The requests are now spaced
  out so a burst of losses cannot make the moment worse. Nothing is asked for
  less; it is asked for in fewer, fuller messages.

## [2.17.5]

### Fixed

- **Fewer stalls on a camera with a weak signal.** Requires library 1.0.0b25.

  When a video packet goes missing the camera is asked to send it again. A
  replacement that arrives quickly is slotted back into place and the picture
  is repaired -- but one that arrives too late cannot be, and forwarding it
  anyway only disordered the stream and made the stall worse. Late replacements
  are now discarded.

## [2.17.4]

### Fixed

- **A camera whose live view stopped after a few minutes.** Requires library
  1.0.0b24. Two separate faults, both in the SDES serve.

  A camera that answers one video codec and sends another had its serve killed
  at startup: when video had not arrived before the serve launched, the stream
  description was built from what the camera *said* it would send rather than
  what it was told to send, so the serve waited for a codec that never came and
  exited immediately. The H.264 pin option was on the whole time and this path
  ignored it.

  Separately, and this is the one that produced the "the publisher dies every
  three minutes" reports: a serve that Home Assistant stopped on purpose was
  being logged as an unexpected crash, with a stack of scary-looking output
  attached. Nothing was crashing. The camera was being released normally when
  nobody was watching it, and the log said otherwise.

- **The auto-tracking switch could go missing from the camera that needs it.**
  2.17.3 gated the switch on pan/tilt capability, but the platform marks a
  camera "done" the moment any of its switches is created -- and eight ungated
  ones always are. A PTZ camera whose direction codes had not arrived yet at
  setup would therefore never be reconsidered, and lost the switch until Home
  Assistant restarted. Capability-gated switches now keep their own record, the
  way the PTZ buttons always have.

### Changed

- Diagnostics also reports **which upstream shape** is installed, not only the
  version. Upstream shipped the same private API under 0.3.53 and 0.3.56 with a
  five-day excursion to an incompatible one in between, so the version string
  cannot answer the question the field exists for; the library detects the shape
  by capability and now publishes it.
- The "can this camera pan or tilt" rule lives in one place shared by the PTZ
  buttons and the auto-tracking switch, instead of a copy in each. Two copies of
  a hardware-capability rule drift, and the failure is silent in the direction
  that matters -- a control that does nothing.

## [2.17.3]

### Fixed

- **The auto-tracking switch no longer appears on cameras that cannot pan or
  tilt.** It shipped on every camera and did nothing on most of them.

  Measured over the local control channel, with the owning account, on all
  three A000088 units here: writing `trackingMode=1` is acknowledged and the
  camera keeps its own value -- read-back returns 0 every time. These cameras
  have no motor, so there is nothing for auto-tracking to move.

  That is the same behaviour the IR-light switch was removed for in **2.15.0**:
  a control that flips in the UI, reports nothing wrong, and has no effect. The
  switch platform applied no capability gate at all, while PTZ *buttons* have
  been gated on the camera's advertised direction codes all along; auto-tracking
  now uses the same gate, with the same model-id fallback for the window where
  the direction codes have not arrived yet.

  Cameras that really do pan or tilt are unaffected. A leftover
  `switch.<camera>_auto_tracking` on a fixed camera can be deleted.

## [2.17.2]

### Added

- **Diagnostics now reports which library versions you are running** --
  `python-aidot-cameras` and the upstream `python-aidot` it extends, both as
  resolved on your machine.

  The upstream requirement is a range rather than a pin, so two people on the
  same integration version can legitimately be running different upstream
  releases, and nothing showed which. The library's GitHub page cannot answer
  it either: it is recorded as a fork of upstream, so it permanently displays
  "N commits behind" even though no upstream code is merged -- upstream is an
  ordinary dependency.

  Settings -> Devices & Services -> AiDot -> **Download diagnostics**. Please
  include it in bug reports.

## [2.17.1]

### Fixed

- **A camera whose live view stalls or updates only every few seconds, while
  the others are fine.** Requires library 1.0.0b23.

  This supersedes the fix claimed in **2.17.0**. That release addressed a real
  problem -- a decoder configuration carried over from an earlier session -- but
  it was not what was breaking this camera, and the symptom outlived it. The
  cause is below, measured on the wire this time.

  The camera was losing about 1-2% of its video packets on the air and nothing
  was asking for them back, so the picture arrived with pieces missing. A
  browser's WebRTC decoder hides that; the Media Source Extensions player
  treats a damaged keyframe as fatal and stops. Cameras with large keyframes
  are hit hardest -- on the affected model roughly two thirds of keyframes
  arrived damaged.

  The library now asks the camera to resend what went missing. Measured on the
  affected camera: 98.4% of lost packets recovered, against none at all before
  the change. Browser playback improved with it, though that camera's link is
  erratic enough that how often it plays cleanly varies hour to hour. A camera
  on a healthy link is unaffected -- it loses nothing, so nothing is requested.

  Not a complete cure on a very poor link: a resend that arrives too late is
  still discarded, so an occasional stall remains. The underlying fix for that
  is signal, not software. The requests can be turned off with
  `AIDOT_SDES_NACK=0`.

## [2.17.0]

### Fixed

- **A camera whose live view updated only every few seconds, while the others
  were fine.** Requires library 1.0.0b22.

  Some cameras change their H.264 parameter sets between sessions -- one model
  does it on entering night mode, because the declared frame rate is part of
  those parameters. go2rtc builds its decoder configuration when a camera's
  track is first published and then reuses it, so every later session was
  served a configuration captured from an earlier one. A player using Media
  Source Extensions reads that configuration once, so it could no longer decode
  anything between keyframes and the picture updated roughly once every few
  seconds. Playing the same camera over WebRTC was unaffected, which is why it
  looked like a player bug rather than a stream one.

  Affected cameras now get a fresh stream definition each time, so the decoder
  configuration is rebuilt from the session actually being played. This happens
  before the camera starts publishing, so the stream is never interrupted.

  Only cameras actually seen to change their parameter sets are treated this
  way; everything else registers exactly as before.

## [2.16.1]

### Documentation

- **Troubleshooting: one camera updating only every few seconds while the
  others are fine.** This is a decoder problem on the Media Source Extensions
  playback path, not a camera fault, and the fix is to view that camera with a
  WebRTC card.

  Some cameras change their H.264 SPS between sessions -- and at least one
  changes it on entering night mode, because the declared frame rate lives in
  the SPS. MSE reads its decoder configuration once from the init segment, so a
  later mismatch makes every inter-frame fail and the picture updates only on
  keyframes. WebRTC reads parameter sets in-band and is unaffected. The README
  now records the signature, the console error to look for, and the fix.

## [2.16.0]

### Added

- **"Pin camera video to H.264" option**, for a camera whose live view is very
  choppy while the others are fine.

  The stream offer asks for H.264 first, but some cameras disregard that and
  answer with H.265 -- and the codec they pick also changes the frame size
  (H.264 gives 1280x720, H.265 gives 2560x1440). A player that cannot decode
  the H.265 stream shows roughly one frame per keyframe, which on a camera with
  a ~4 second keyframe interval looks like a picture that updates every few
  seconds. The Home Assistant iOS app, which plays through Media Source
  Extensions, is one such player.

  Turning this on removes the camera's choice, so it always sends H.264.

  Off by default. It affects every SDES camera, and a camera that could only
  encode H.265 would be left with nothing to send, so it is opt-in rather than
  assumed. Leave it off unless one camera is stuttering badly; the H.265 mode is
  otherwise a higher-resolution stream at a lower bitrate.

## [2.15.7]

### Changed

- **Requires library 1.0.0b21.** SDES (battery) cameras now carry audio to
  browsers that use Media Source Extensions.

  These cameras publish G.711 (`PCMA/8000`). WebRTC carries that natively, so
  a WebRTC card always had sound -- but fMP4 / MSE has no mapping for G.711, so
  anything on the MSE path negotiated video only and played silence. The stream
  now publishes AAC, so both paths carry audio from the same publish. Video is
  unchanged.

  A camera whose audio payload type was never observed still publishes video
  only, and turning **SDES camera audio** off still gives the previous
  audio-free stream.

## [2.15.6]

### Changed

- **Requires library 1.0.0b20.** Home Assistant no longer restarts a camera
  stream every minute or so with "Timestamp discontinuity detected".

  The library used to hand its muxed MPEG-TS through a `-c copy` ffmpeg before
  go2rtc. That hop was the only component in the chain that lost timestamps --
  8 video frames with no timestamp at all in 12,729, against zero in 64,981
  straight from the muxer. go2rtc turned those into timestamp 0, and Home
  Assistant read the result as a jump backwards and tore the stream down. The
  hop is gone; the muxer now feeds go2rtc directly.

  Measured on four cameras for about 20 minutes each: no bad timestamps and no
  discontinuity errors, with audio unchanged and frame rate nominal.

  The floor moves because Home Assistant installs a requirement only when the
  version already present does not satisfy it -- permitting a newer library is
  not the same as fetching it.

## [2.15.5]

### Changed

- **Requires library 1.0.0b18**, up from `>=1.0.0b14`. The floor is what
  actually delivers the fix: Home Assistant installs a requirement only when
  the version already present does not satisfy it, so a floor that merely
  permits a newer library never fetches it.

### What 1.0.0b18 fixes

- **A live view no longer arrives in bursts.** The camera re-sends runs of
  frames it has already sent -- 41% and 46% of everything reaching the muxer on
  the two cameras measured here. Each repeat was written a single tick after
  the frame before it, so up to 41 already-served frames landed with no
  presentation time between them: a burst, roughly twice a second, for the
  player to work through.

  Measured on the served stream, before and after:

  | | before | after |
  |---|---:|---:|
  | packets per second | 25.46 | 15.01 |
  | frames collapsed to a single tick | 41.1% | 0.0% |
  | bursts | 75 (longest 38 frames) | 0 |
  | effective frame rate | 15.00 | 15.00 |

  The same video, 41% fewer packets muxed and pushed, and no bursts. Confirmed
  on three further cameras. Audio and lip sync are unaffected: video arrived at
  15.01/s with no gap over 116 ms, audio at 46.89/s with no gap over 21 ms,
  nothing above 0.5 s on either, and the audio-to-video offset moved from 65 ms
  to 82 ms across 90 seconds.

- **A camera gets long enough to answer.** A serve attempt re-publishes its
  offer at 15 s and again at 30 s, while the attempt itself timed out at 30 s --
  so the second resend went out as the attempt died. Over 0.93 hours and 122
  opens, 14 answers arrived between 30.7 s and 99.5 s, every one of them an
  accepted session that had nowhere to go. The timeout is now 75 s. On a
  healthy camera this changes nothing: 56 opens against idle cameras answered
  with a median of 0.42 s and a maximum of 1.48 s.

- **A slow open no longer blocks the other cameras twice over.** An open waits
  for signalling and then for ICE, and both read the same timeout, so raising
  it doubled the worst case while holding the shared open gate. ICE now has its
  own budget, clamped to the open timeout so lowering that still fails fast.

### Known issue

Home Assistant's stream worker still logs an occasional "Timestamp
discontinuity" and restarts the stream -- roughly once every 19 seconds on one
camera here. The packet responsible carries a fixed negative timestamp and is
not produced by this integration's muxer, which starts at zero on a keyframe
and never goes backwards. It is being tracked separately.

## [2.15.4]

### Changed

- Documentation only. The README listed an IR-light control that was removed in
  2.15.0 and omitted the four switches added in 2.14.0, so it described a
  control that does nothing and hid four that work. PTZ is no longer advertised
  as "pan / tilt / zoom" outright - the buttons follow what each camera
  advertises, and the reference spotlight is pan-only. A troubleshooting entry
  covers the leftover `switch.<camera>_ir_light` entity.

  The library floor stays at `>=1.0.0b14`: the matching library release is
  documentation too, and there is no reason to make every install fetch it.

## [2.15.3]

### Fixed

- **Diagnostics published LAN addresses.** `_redact_stream_health` masked the
  nominated ICE pair but never touched `stream_health.ice`, the full candidate
  list carrying the same `host:port` strings. A real diagnostics download from
  a live system contained four LAN addresses - in the file a reporter attaches
  to a public issue, which is precisely what that function exists to prevent.
  Every list of pairs is now swept, not just the nominated one, so a future key
  cannot reopen the same hole.

## [2.15.2]

### Fixed

- Requires `python-aidot-cameras` 1.0.0b13. A cancelled camera open no longer
  orphans its MQTT session thread for an hour - Home Assistant cancels opens
  routinely (idle release, stream-worker timeouts), and executor workers are
  finite, so those orphans accumulate into opens that never return.

## [2.15.1]

### Fixed

- Requires `python-aidot-cameras` 1.0.0b12, which removes an open that could
  hang with no success, no error, and no response to cancellation - a camera
  that never loads and never says why. The floor moves rather than merely
  permitting the new version, because a floor that permits a release does not
  fetch it: an existing install stays where it is until the floor forces the
  upgrade.

## [2.15.0]

### Removed

- **The IR-light switch.** `nightVisionIRLight` acks the write and keeps its own
  value - confirmed by read-back on both A000088 units on 2026-08-14, so it is
  model behaviour rather than one bad camera, and no model on the reference
  fleet honours it. It shipped as a switch you could toggle with no effect and
  no error, which is exactly why `SdcardRecord_Enable` never became one. The
  camera's reported state is still parsed; only the control is gone.
- `sd_playback.py`, which nothing imported. Three helpers reachable only from
  their own tests, shipped in every HACS snapshot, left over from an SD-playback
  stage that is closed as not feasible. The SD browser is unaffected - it lists
  what the card holds and marks the items `can_play=False`, as before.

## [2.14.0]

### Added

- Switches for four camera settings that were readable but not controllable:
  the timestamp overlay, HDR, floodlight automation and voice prompts. Each was
  toggled against live hardware and read back before it earned a switch - on
  this firmware a write is acked whether or not it takes, and eight of the
  fourteen attributes probed acked and kept their own value.

### Changed

- Requires `python-aidot-cameras` 1.0.0b9, which carries the setters these
  switches call and fixes the standalone `aidot-go2rtc <id> -` producer that
  never ran. The producer is not used by this integration - it manages go2rtc
  itself - so that fix matters only if you also run the CLI by hand.

## [2.13.3]

### Added

- Diagnostics reports whether local (LAN) control attached for each camera, and
  the address it attached to. Local control previously had no observable
  surface at all: it attaches in a background task, logs one line at INFO on
  success and DEBUG on every failure, and appeared in no entity, attribute or
  diagnostic, so "is local control working here" could not be answered from a
  bug report or from the box itself. `attempted` is reported separately from
  `attached`, because not-attached covers several unrelated causes - the subnet
  sweep never saw the camera, it does not advertise localCtrFlag, it is battery
  powered and sleeps through unicast discovery, the account is a shared-home
  member and the device refuses the login, or the option is simply off.

### Fixed

- The recordings day-count zip is strict. `asyncio.gather` returns one result
  per input in order, so the lengths are equal by construction and it cannot
  truncate today; strict turns a silently short day list into a loud failure if
  that ever changes.

## [2.13.2]

### Fixed

- The diagnostics download no longer publishes the user's IP addresses. The
  nominated ICE pair is built from `host:port` candidate strings, and
  diagnostics is the file a reporter attaches to a public issue. The addresses
  are redacted; `local_type` / `remote_type` / `transport` stay, because
  relay-vs-direct is the signal the block exists for.
- Camera entities can go unavailable again. A failing cloud refresh was
  swallowed and the last known status returned, so through an outage every
  sensor and the occupancy binary_sensor kept serving frozen values and stayed
  green. It now raises after three consecutive failures; one blip still does
  not flap the fleet, and any success resets the count.
- The "SD card" sensor says whether there is a card instead of echoing the raw
  `SDcardStatus` cloud property. That property is not card presence - on an
  A000088 it reads inverted, so the camera holding 125 recordings showed 0 and
  the one with an empty slot showed 1. It now reports Card in slot / Slot empty
  / Unknown, and Unknown stays Unknown for the cameras that report neither
  cloud key.

### Changed

- The library floor moves to `python-aidot-cameras>=1.0.0b8`. A floor of b7 is
  satisfied by an installed b7, so Home Assistant never fetched the newer
  library and existing installs stayed put; permitting a version is not
  requiring it.

## [2.13.1]

Documentation only - no code change from 2.13.0.

### Fixed

- **The README did not mention recordings in any form.** Browsing recordings -
  cloud clips and the listing of what a camera holds on its own SD card - is the
  headline of 2.13.0, and the one place a prospective user looks did not say the
  feature existed.
- **The wiki's Cloud recordings page gave the wrong path.** It still said clips
  appear under `AiDot -> <camera name>`; each camera now splits into `Cloud` and
  `On device`, so that navigation had been wrong since the split shipped. A new
  **On-device recordings** page covers the SD side, including why browsing never
  refreshes the list and what each kind of empty folder means.

## [2.13.0]

**The first full release since 2.12.2.** Everything between the two was marked
pre-release, so an ordinary install has been several weeks behind. If you are
coming from 2.12.2, this carries every fix listed under 2.12.3 through 2.13.0b4,
including two that matter more than the rest:

- **Encryption keys are no longer written to the log.** Several messages on the
  camera path printed real key material, and `home-assistant.log` is a file
  people paste into public issue reports.
- **A camera showing nothing could report itself healthy indefinitely**, so the
  session was never given up on and the picture never recovered on its own.

### Fixed

- **A moment's silence from a camera no longer sticks for fifteen minutes.** A
  listing that the camera did not answer was cached exactly as long as a real
  one, and nothing would re-list while that cache was "fresh". A restart that
  caught a camera at a bad moment could leave "The camera did not answer when
  asked what it holds" on the folder of a camera holding a hundred recordings,
  which answered fine seconds later. An unanswered listing now expires far
  sooner, and repeated silence backs off so a camera that genuinely does not
  report its card is not re-asked on every connection.

### Changed

- Requires `python-aidot-cameras >= 1.0.0b7`.

## [2.13.0b4]

See 2.13.0.

## [2.13.0b1]

Pre-release, and on the library's beta line.

### Added

- **Recordings held on a camera's own SD card are now browsable.** Each camera
  in the media browser splits into `Cloud` and `On device`, and the second lists
  what the camera says is on its card, grouped by day in your timezone. This is
  the whole story for anyone running these cameras without internet, and until
  now there was no surface for it at all.

  On-device recordings are listed, not played. Pulling video off the card is a
  protocol nothing here has exercised yet, so these entries are not playable.

- **A "Refresh on-device recordings" button on every camera.** Listing what is
  on a card requires an open connection to the camera - 15 to 21 seconds on a
  mains camera and up to 70 on a battery one, and it wakes the camera - where
  reading the cloud is a fraction of a second. So browsing the folder never
  does it. Instead the list is taken whenever a connection is already open for
  some other reason (a live view, a motion event) and is at least 15 minutes
  old, and this button is there for when you want it now. The folder shows the
  time of the listing it is displaying.

### Fixed

- **An empty `On device` folder now says which kind of empty it is.** A camera
  that answered "nothing on my card" and a camera that did not answer at all
  both produce an empty list, and telling the second group their card is empty
  would be inventing an answer the camera never gave. The four cases - never
  listed, no answer, a partial list, and a genuinely empty card - each say so.

### Changed

- Requires `python-aidot-cameras >= 1.0.0b5` for the on-device listing. The
  browser calls it directly, so an older library would fail at runtime rather
  than at install.

## [2.12.7b1]

Pre-release, and on the library's beta line.

### Fixed

- **The recordings browser showed the newest ten recordings and nothing else.**
  The cloud caps a listing page at 10 items whatever page size is asked for -
  measured across seven cameras - and the browser asked for 30, received 10,
  and rendered that as though it were the whole library. On a busy camera that
  is about 3% of what exists, with nothing on screen to say so.

  Recordings are now grouped by day. Each day folder shows the day's true
  count, obtained in a single request rather than by paging, and opening one
  pages through that day in full. A day with more recordings than the browser
  will fetch says so - "newest 200 of 1517" - because a list that stops without
  saying it stopped reads as the whole day.

- **An empty folder now says why it is empty.** Four different situations
  produce no recordings and a user cannot tell them apart: the account cannot
  see cloud events (they are visible to the home owner's account, not to a
  shared-home member), the recording plan has lapsed, the day's recordings
  could not be loaded, or the day holds nothing playable. Each says which,
  rather than opening onto a blank folder.

- **The plan expiry date is shown in the timezone Home Assistant is configured
  for**, not the host's. A container running in UTC could otherwise show a date
  a day out.

### Changed

- Requires `python-aidot-cameras >= 1.0.0b4` for the count and plan reads the
  day folders are built on. With an older library the browser still works and
  still explains itself; it simply cannot show per-day counts.

## [2.12.6b1]

Pre-release, and on the library's beta line.

### Changed
- Requires `python-aidot-cameras >= 1.0.0b3`. What it brings here:

  - **A camera in the same house as Home Assistant could fail to start
    streaming.** Cameras reach the vendor's relay server from the same public
    address this host does, and the library's check for "is this address me"
    compared the address without the port - so it mistook the camera for the
    host. The reply that completes the camera's connectivity check was then
    never sent, and the camera never began sending video: the live view sat and
    timed out. Most visible on a camera on a separate network at the same site,
    such as an IoT SSID.

    The check now compares address and port, so it still refuses this host's own
    address and no longer refuses the camera.

  - **Two-way audio no longer opens a second camera session.** The live-view
    session is now opened able to carry talk, so pressing to talk reuses it. A
    camera holds a viewer slot for about two minutes after a session ends, so
    the extra session had a cost.

## [2.12.5b1]

Pre-release, and on the library's beta line.

### Changed
- Requires `python-aidot-cameras >= 1.0.0b2`. What it brings here:

  - **The `aidot.talk` service could report success while nothing played.** On
    the SDES cameras (the battery L2 and the pan-tilt spotlight) the library
    returned success from starting two-way audio whenever the camera's
    acknowledgement wait expired - so a talk request could be accepted when the
    speaker command had never been sent at all, and the service call still
    succeeded. It is fixed: the speaker command must actually have been
    dispatched. A second fix, requiring the session to still be running before
    it counts as talk-capable, closes the same class of error on a path that
    nothing currently reaches - stated that way because it was not verified as
    something users had hit.

    Two-way audio now passes on every camera on the test fleet. It had never
    been verified on hardware before; nothing checked it, which is how this
    survived.

## [2.12.4]

Pre-release, and on the library's beta line.

### Changed
- Requires `python-aidot-cameras >= 0.17.3b2`, which closes the audit backlog
  opened on 2026-08-07. What it brings here:

  - **A camera showing nothing could report itself healthy indefinitely.** The
    library counted every packet it forwarded as delivered media, including ones
    that failed decryption and were then discarded downstream. Those counters
    are what the background keepalive reads, so a black picture kept a session
    alive and the give-up ceiling could never fire. Counting is now gated on the
    packet being usable by the time it is read.

  - **A camera that changed its encryption key mid-session went dark for the
    rest of that session.** The component doing the decryption kept the first
    key it saw and had no way to be handed another. It now follows the key the
    rest of the connection negotiates.

  - **Cancelling a snapshot now actually cancels it**, rather than starting
    another ffmpeg and returning normally.

  - **Encryption keys are no longer written to the log.** Several messages on
    the camera path printed real key material, and `home-assistant.log` is a
    file people paste into public issue reports. They now print a fingerprint
    that tells two keys apart without revealing either.

- **Local control: check which account you are signed in as.** It works, but
  only for the account that OWNS the devices. A member of a shared home receives
  a full device list from the cloud - passwords and keys included - and is then
  refused by the device itself, with an error that blames the password rather
  than the account. The README explains this, with the per-model codes.

## [2.12.3]

### Changed
- Requires `python-aidot-cameras >= 0.17.2`. What it brings to this integration:

  - **A device that could not log in over the LAN was retried several times a
    second, for as long as the integration stayed loaded.** The retry had no
    delay and no ceiling, so the period was the device's own round-trip time,
    not the minute the code appeared to ask for. Measured on one 25-minute run:
    15,376 failed logins across six devices, ~7.6 attempts per second for a
    single light, stopping only when the process did. The only visible symptom
    was a very large log, but every one of those attempts was real network
    traffic and real work on the device.

    Retries are now exponential from 1 s, capped at 60 s, and stop after six
    consecutive failures; the device is tried again the next time something
    asks for it. A login that succeeds clears the count, so a device that drops
    occasionally still recovers on the first prompt retry. Measured on the same
    fleet after the fix: 135 failed logins where the same run had produced
    26,229.

    This affects lights and plugs, not cameras - cameras do not use the LAN
    login path at all. It does not make a device that rejects the login start
    working; it stops the hammering.

  - **A device that went silent mid-login held its socket open indefinitely.**
    A device that completed the TCP handshake and then stopped answering left
    the attempt parked with no timeout, which also blocked every later attempt,
    so the device silently stopped being managed. One socket was observed held
    for 21 minutes. Attempts are now bounded at 20 s.

  - **A camera that had gone dormant could answer "connection refused".** When
    the background keepalive gave up on a camera that was delivering no media,
    it left the stream registered in go2rtc against a port with nothing
    listening. Opening that camera failed noisily instead of simply finding
    nothing. It now tears the registration down, as the idle path already did.

## [2.12.2]

### Changed
- Requires `python-aidot-cameras >= 0.17.1`. What it brings to this integration:

  - **A camera's cached decoder parameters could be filled with random bytes,
    and the damage outlived the session.** The library mined the video decoder's
    setup data out of packets without checking they had decrypted. On an install
    without the optional SRTP dependency that is every packet, and the values it
    looks for turn up in random data within seconds. The result was written to
    disk and injected into every later stream, so a decoder was initialised from
    noise - and installing the dependency afterwards did not clear the file.
    Fixed, and the healthy path is unchanged.

  - **A battery camera is no longer woken forever for streams that cannot
    work.** If a camera opens a session but no video ever arrives, the
    background keepalive used to reconnect indefinitely, spending charge each
    time. It now stops after five consecutive attempts. A live view still opens
    a session on demand - the ceiling applies only to the background loop.

  - **Two kinds of "the camera is awake" evidence now count.** The wake gate
    was watching for a message topic one letter different from the one the
    client subscribes to, and ignoring the camera's own wake announcement
    because it identifies itself by a field nothing read.

  - **The stream request now carries two fields the vendor app sends** that the
    SDES half of the fleet was omitting.

  - **The negotiated video profile is recorded once per stream**, so a bitrate
    figure can finally be compared against another one. Nothing recorded it
    before, which is why past measurements on these cameras were not comparable.

### Fixed
- Nothing in the integration itself; this release exists to raise the library
  floor so installs actually receive the above.

## [2.12.1]

### Changed
- Requires `python-aidot-cameras >= 0.17.0`, which carries several fixes that
  are worth having on this integration specifically:

  - **A camera that briefly says it has no free session is retried after 20
    seconds instead of 5 minutes.** Measured: a camera refuses a reopen 2
    seconds after a close and accepts one after 8. The old five-minute wait made
    an ordinary momentary refusal look like a camera that had stopped working,
    and it is the likeliest reason battery cameras appeared to need long rests
    between views.
  - **Two-way audio reports whether the camera actually opened its speaker**,
    and no longer sends microphone audio during the round trip.
  - **Attribute writes** - LED, motion detection, night vision, sensitivity,
    volume, PTZ tracking - **match the camera's acknowledgement to the command
    that sent it.** Home Assistant writes these in bursts when several controls
    move at once, and previously one control could be reported as having landed
    on the evidence of another.

## [2.12.0]

### Fixed
- **The leftover `select.*_resolution` entities are cleaned up on upgrade.**
  Removing the resolution select in 2.11.9 stopped the integration creating it,
  but Home Assistant keeps the registry row for an entity that stops appearing -
  so every install upgrading from 2.11.8 or earlier still shows one unavailable
  `select.<camera>_resolution` per camera, in the UI and in anything that
  referenced it. They are now removed on setup, alongside the pre-migration
  siren and floodlight switches. Only this integration's own rows are touched.

  Automations or dashboards pointing at those entity IDs should be repointed;
  they had already stopped doing anything in 2.11.9.

### Changed
- Requires `python-aidot-cameras >= 0.16.0`.

### Notes
- **Why the resolution select was really removed, corrected.** 2.11.9 said the
  cameras ignore the command. They do not. The library can now read the camera's
  replies, and measured on 2026-08-07 an A000088 acknowledges `SETSTREAMCTRL`
  within 0.03 s and reports the new value back when asked - 5 (MIDDLE) at
  session start, 5 after `sd`, 1 after `hd`.

  What does not change is the video: with the setting verified by read-back
  first and the recording read frame by frame, quality 1 gave 728 frames at
  1280x720 and 2592 bytes per frame, quality 5 gave 651 frames at 1280x720 and
  2682 bytes per frame. Every earlier check had been made in the `sd` direction,
  which sends the value the camera is already on - so those checks only showed
  that setting a camera to its current value changes nothing.

  The removal stands, and now for a reason that has been measured in the
  direction that actually moves the camera.

## [2.11.9]

### Removed
- **The camera resolution (HD/SD) select.** Changing it changed nothing you
  could see. The entity accepted a value, restored it across restarts and
  reported a setting with no effect on the video, and a control that lies
  persistently is worse than no control.

  > **Corrected in 2.12.0.** This entry originally said "the cameras ignore it".
  > They do not: the camera acknowledges the command and reports the new value
  > back when asked. It simply encodes the same video either way. See the
  > 2.12.0 notes - the removal stands, the reason given here did not.

  `async_set_resolution` remains in the library - the command is correct, and a
  future firmware may act on it.

## [2.11.8]

### Fixed
- **Battery cameras could never be served over HLS.** `stream_source()` waited
  up to 30 s for the RTSP publisher to reach go2rtc, but Home Assistant wraps the
  HLS entry point in a 10 s timeout - so any camera whose cold open is longer
  than that failed every attempt. Measured 2026-08-06: both A001513s returned
  "Timeout getting stream source" on every `camera/stream` call while streaming
  perfectly well over WebRTC, where no such timeout applies. Mains cameras passed
  only because startup prewarm keeps them warm; battery cameras are excluded from
  that on purpose, to save battery, so they are always cold here.

  The wait now fits inside HA's timeout (8.5 s, `AIDOT_PUSH_PUBLISHER_WAIT_S`),
  the publisher poll and the readiness fallback share that one budget instead of
  each starting their own, and the session keeps warming in the background.
  Verified against a live cold camera that Home Assistant's stream worker
  recovers when handed a URL early: `camera/stream` returned in 0.2 s and the
  HLS playlist had segments 5 s later.

  The cost is on the WebRTC path, which has no timeout and could previously wait
  the full 30 s: a genuinely cold open may now hand the go2rtc provider a URL
  before the publisher lands, and that provider does not retry - one bad first
  click, after which the camera is warm.

## [2.11.7]

### Fixed
- **Packet loss no longer ends the stream**, via python-aidot-cameras 0.15.8.
  Both ends of a camera path are usually wireless, so RTP arrives with real
  gaps; the serve had no reordering headroom and no bounded wait, so it stalled
  on a missing packet until it died and dropped every viewer. It now tolerates
  the gap instead. Requires library `>=0.15.8`.

## [2.11.6]

### Fixed
- **Phantom packet loss on PTZ and L2 cameras**, via python-aidot-cameras
  0.15.7. The library's TUTK-to-RTP bridge reset its sequence counters on every
  packet, so every packet it synthesized carried sequence number 1 - which
  ffmpeg reads as constant discontinuity and reports as `RTP: missed N packets`
  for loss that never happened. Requires library `>=0.15.7`.

## [2.11.5]

### Fixed
- **Dropped camera packets under load**, via python-aidot-cameras 0.15.6. The
  library's media sockets ran on the OS default receive buffer (208 KB), while a
  PTZ keyframe is 146-190 KB in a single burst - so when several cameras opened
  at once the kernel dropped the tail of a keyframe and the stream stalled.
  Measured on the reference box: 0 overflows on a settled camera, 176 in the two
  minutes after a reload. Requires library `>=0.15.6`, which asks for 4 MB.

## [2.11.4]

### Fixed
- **Camera logs name the camera**, via python-aidot-cameras 0.15.4. The SDES
  serve and bridge lines carried no device id, so on an install with several
  SDES cameras a burst of ffmpeg exits could not be attributed to any one of
  them. Requires library `>=0.15.4`, which adds the id.

## [2.11.3]

### Fixed
- **SDES push live view failed with `DESCRIBE ... 404`** (e.g. the A001064 PTZ),
  via python-aidot-cameras 0.15.3. The camera's serve ffmpeg had its stderr left
  unread, so it filled the pipe buffer and blocked, killing the RTSP publisher;
  go2rtc was then left with no producer and every viewer got a 404. Requires
  library `>=0.15.3`, which drains that stderr so the publisher stays alive.

## [2.11.2]

### Fixed
- **Changing a camera's resolution usually did nothing** (via
  python-aidot-cameras 0.15.2). The setting is delivered over the live streaming
  session, so it could only arrive while the camera happened to be streaming. At
  any other time it was discarded and nothing re-sent it - so for a camera that
  is idle more often than it is watched, the ordinary result of changing
  resolution was no change at all, while this integration went on showing the
  new value as though it had been applied.

  The choice is now remembered and applied when a session next starts, which is
  what makes displaying it here truthful.

## [2.11.1]

### Fixed
- **Requires python-aidot-cameras 0.15.1**, which stops the remembered video
  decoder being read from disk while a camera stream is being set up. Home
  Assistant detected that as a blocking call on its event loop and reported it
  as a stability problem. The reading now happens once in the background, where
  it belongs. Affects 2.11.0 only, and the effect was a few milliseconds per
  stream setup rather than anything visible.

## [2.11.0]

Verified on the live installation before release: every reachable camera
streamed through Home Assistant's own live view, including the one that had
been showing a black picture.

### Added
- **The video decoder each machine can actually use is now worked out at
  startup, in the background, and used where it genuinely helps.** Where a
  machine has video decoding hardware that works, it is used; where it does
  not, software decoding is used exactly as before.

  The choice cannot be read off the decoders ffmpeg reports, because that list
  describes what the program was built with rather than what the machine can do.
  A Raspberry Pi 4 lists decoders for graphics hardware it does not have, and
  one for its own video hardware that fails to start. On Apple machines, and on
  Linux machines using VAAPI, there is no decoder to name at all - so both forms
  are tried, and every candidate has to decode a sample before it is used.

  Hardware decoding is not always faster and is not assumed to be. Candidates
  are ranked by measured speed on the machine itself, and the faster one wins
  whichever it turns out to be.

  Detection never delays startup. It costs a Raspberry Pi 4 about six seconds,
  once; a machine with no video hardware is answered in about three
  milliseconds without starting anything. To override, set
  `AIDOT_VIDEO_DECODER` to a decoder name, or to `hwaccel:` followed by an
  acceleration method, or `AIDOT_DISABLE_HWACCEL=1` to keep to software.

### Fixed
- **A camera could show a permanent black picture while its stream was perfectly
  healthy** (via python-aidot-cameras 0.15.0). The decoder was set up from
  parameter sets remembered from an earlier session, and one camera model
  changes them between sessions - so the decoder was described a stream that no
  longer matched and decoded nothing, while the camera stayed connected and
  megabytes kept arriving. Such a camera is now remembered and the stale copy is
  neither kept nor used.

### Changed
- Requires python-aidot-cameras 0.15.0.

## [2.11.0b4] - pre-release

### Changed
- **Requires python-aidot-cameras 0.15.0b5, a pre-release.** Working out which
  decoder to use no longer costs a small machine much of a minute. On a
  Raspberry Pi 4 it took 54 seconds of wall clock and 26 seconds of processor
  time; it now takes about 6 and 5.

  Hardware is no longer tried when the machine plainly does not have it, H.265
  is no longer worked out when only H.264 is used, and software decoding is no
  longer measured when nothing has beaten it. On a machine with no video
  hardware at all - most container installations - the question is answered in
  about three milliseconds without starting anything.

  This work already ran in the background and never delayed startup; it now
  takes far less processor time away from streaming on machines with little to
  spare.

## [2.11.0b3] - pre-release

### Changed
- **Requires python-aidot-cameras 0.15.0b4, a pre-release.** That library version
  fixes hardware decoding being unreachable on Apple machines and on Linux
  machines using VAAPI, which between them are most desktop installations. The
  detection looked for decoders by name, and on those platforms there is no
  decoder to name - ffmpeg offers the decoding side only as an acceleration
  method - so they quietly used software while having working hardware decoding
  available.

  It also sizes the detection sample to what the cameras actually send. The
  previous sample was small enough that fixed hardware setup cost dominated,
  which could make a decoder that wins on real frames look like a loser.

  Hardware decoding is not always faster and is no longer assumed to be:
  candidates are ranked by measured time on the machine itself, so the faster
  path wins whichever it turns out to be.

  Naming the pre-release in the requirement is what allows it to be installed at
  all; it is not selected by default. This integration release is therefore also
  a pre-release, and HACS only offers it to installations that have explicitly
  enabled betas for this repository.

## [2.11.0b2] - pre-release

### Changed
- **Requires python-aidot-cameras 0.15.0b3, a pre-release.** That library version
  detects the fastest video decoder each machine can actually use, rather than
  assuming one from the list ffmpeg reports - that list describes what the
  program was built with, not what the machine can do. A Raspberry Pi 4 lists
  decoders for graphics hardware it does not have, and lists one for its own
  video hardware that fails to start; each candidate is now required to prove
  itself by decoding a sample first. It also carries a fix for a camera showing a
  permanent black picture while its stream was healthy.

  Detection runs in the background when the integration starts, so it never
  delays startup, and the result is remembered per machine. Where a machine has
  video decoding hardware that genuinely works it is used; where it does not,
  nothing changes.

  Naming the pre-release in the requirement is what allows it to be installed at
  all; it is not selected by default. This integration release is therefore also
  a pre-release, and HACS only offers it to installations that have explicitly
  enabled betas for this repository.

## [2.11.0b1] - pre-release

### Changed
- **Requires python-aidot-cameras 0.15.0b1, a pre-release.** That library version
  reports a camera already serving its maximum viewers in about two seconds
  instead of about twenty-six, and carries fixes for three faults found while
  reviewing that work: a late camera answer could be discarded so the picture
  never appeared, one camera being refused could abort a different camera's
  healthy connection, and an aborted connection could leave a signalling session
  running that later interfered with other cameras on the account.

  Naming the pre-release in the requirement is what allows it to be installed at
  all; it is not selected by default. This integration release is therefore also
  a pre-release, and HACS only offers it to installations that have explicitly
  enabled betas for this repository.

## [2.10.2]

### Changed
- **Documentation now matches measured behaviour.** The README quoted first-view
  times of "15-21 s" for mains cameras and "~70 s" for battery models, and called
  later views "sub-second". Those figures pre-dated several streaming fixes and
  were wrong in both directions. They are replaced with times measured end to end
  through Home Assistant's own live-view signalling on a seven-camera fleet: 1.4-6.7 s
  for mains cameras, 0.9-2.1 s for SDES models, and around 9 s for battery models
  opening from idle.
- The troubleshooting entry for "camera connects but the picture stays blank" no
  longer attributes that symptom to your network first. On versions before 2.10.0
  the usual cause was a bug in this integration, and the entry now says so.

## [2.10.1]

### Fixed
- **One camera failing to open could blank every other camera's live view.**
  When a camera could not be served - go2rtc unreachable, or its session failed
  to start - the integration reported "no stream" to Home Assistant. That reads
  like the gentle option: show the still image and retry. It is not. Home
  Assistant's go2rtc provider responds to "no stream" by tearing down *every*
  live-view session it is holding, for every camera, not just the one that
  failed. So a single unreachable camera took the whole dashboard's video with
  it.

  Such a camera now hands back its stream address anyway. If it genuinely cannot
  be served, that one camera's view fails on its own and every other camera keeps
  playing. The error is still surfaced on the affected camera through its status
  overlay.

## [2.10.0]

### Fixed
- **SDES cameras never completed a live view.** Opening one produced a spinner
  and then nothing, on the first view and on every view after it, while DTLS
  cameras worked normally.

  Each view re-registered the camera's stream with go2rtc. That registration
  call replaces a stream's definition outright, which drops whatever is
  currently publishing to it - and it does so even when the registration is
  identical to what was already there. SDES cameras publish their media into
  go2rtc, so every view tore down the publisher the previous view had
  established, leaving a stream nothing was feeding. The camera-side publisher
  kept running throughout, so from the outside the session looked healthy right
  up until playback failed.

  A view now re-registers only when there is nothing publishing - which is what
  the registration was there to repair in the first place. DTLS cameras are
  unaffected either way: their registered source *is* the live one, so replacing
  it changes nothing.

  Verified against go2rtc 1.9.9 in a two-instance reproduction of the reference
  install: with the old behaviour a second view returned "404 Not Found"; with
  the fix the same sequence delivers 1280x720 H.264 with audio.

- **The first view of a cold SDES camera failed, and only a second attempt
  worked.** Opening a camera that had no session yet gave up after seven seconds
  and handed Home Assistant a stream address that could not work yet, which
  surfaced as a failed live view. The session carried on opening in the
  background, so pressing play again a few seconds later succeeded - the
  "press play twice" behaviour.

  A cold camera needs roughly twenty seconds to negotiate and start sending, and
  the seven-second limit was there to fit a Home Assistant timeout that does not
  apply to the live-view path (it applies only to the scrubber/recording
  pipeline). A live view now waits for the camera's stream to actually reach
  go2rtc before it hands over the address, so the first view shows a spinner that
  resolves into video instead of an error. A camera that is already streaming is
  unaffected and still opens immediately; if the stream never arrives, the
  address is handed over anyway rather than reporting no stream at all, which
  would have closed every *other* camera's live view as a side effect.

  Verified end to end against go2rtc 1.9.9 with a twenty-second cold start: the
  old behaviour failed at seven seconds, the new one plays 1280x720 H.264 with
  audio.

## [2.9.24]

### Fixed
- **Cameras could end up with no stream at all when go2rtc was not reachable
  over the network.** During setup the integration registers each camera's local
  serve with go2rtc and hands Home Assistant the resulting URL; when that
  registration failed it handed back nothing, and Home Assistant concluded the
  camera had no stream - dropping it to HLS-only and then serving nothing.

  That is not an edge case. Registration needs a go2rtc whose API is reachable
  over the network, while Home Assistant's own bundled go2rtc listens on a local
  socket instead - so on an install without a second go2rtc, every camera was
  affected. Measured on the reference fleet: with no reachable go2rtc, all seven
  cameras went dark.

  The camera's local serve URL is now handed to Home Assistant instead. If its
  go2rtc accepts that source it registers it and still serves WebRTC; if not,
  Home Assistant's HLS pipeline reads the same URL. Either way the camera has a
  stream. Behaviour is unchanged whenever go2rtc *is* reachable.

  The exception is SDES push mode, where nothing binds the local serve because
  the media is published into go2rtc instead - there is genuinely no source to
  offer, so that case is untouched.

## [2.9.23]

### Fixed
- **A camera that stopped publishing stayed broken until Home Assistant was
  restarted.** Once a stream session had started, the integration treated it as
  live for good - so when the publisher died underneath it (the SDES bridge's
  ffmpeg exiting), every later view reused that dead session, handed go2rtc a
  stream nobody was publishing to, and the live view failed with nothing in the
  log to explain it. Opening a view now checks with go2rtc whether a publisher is
  actually attached and restarts the session when it is not.

  Battery cameras were hit hardest: they are deliberately excluded from the
  startup warm-up, so nothing else ever gave them a session and they could show
  no video at all. Mains cameras mostly masked the problem, because the startup
  warm-up leaves them running.

  If go2rtc cannot be reached the session is left alone, so an unreachable go2rtc
  cannot tear down a working stream.

- **SDES cameras could serve nothing at all, indefinitely.** Requires
  python-aidot-cameras 0.14.0. The SDP handed to ffmpeg advertises both video
  codecs and must be narrowed to the one the camera actually sends; when a
  session's media started late there was nothing to narrow on, so ffmpeg bound
  the wrong decoder and go2rtc rejected the published stream outright. The codec
  is now taken from the camera's own negotiated answer in that case.

  The floor is a hard `>=0.14.0`: Home Assistant only installs a requirement it
  does not already satisfy, so leaving the old floor would keep 0.13.2 in place
  and the fix inert.

## [2.9.22]

### Fixed
- **Mains cameras get the mains warm-hold again.** Requires
  python-aidot-cameras 0.13.2, which fixes a misclassification where every
  mains A000088 was treated as a battery camera (the cloud reports
  `batteryMode: '2'` on mains cameras too, with none of the corroborating
  battery telemetry). Because this integration picks the stream idle window
  from `is_battery_camera`, those cameras were given the battery window
  instead of the mains "never release" warm hold - so re-views were paying a
  cold start that the warm hold exists to avoid.

  The floor is a hard `>=0.13.2` rather than `>=0.13.1`: Home Assistant only
  installs a requirement it does not already satisfy, so leaving the old floor
  would have left 0.13.1 in place and the fix inert.

## [2.9.21]

### Fixed
- **Battery cameras kept a stream session alive forever, and the first view of
  one would fail.** The integration withheld go2rtc's URL from the library to
  avoid a duplicate stream registration (which re-points the source mid-stream
  and had previously left mains cameras showing nothing). But in SDES push mode
  that URL is the *only* way to tell whether anyone is watching: the serve port
  is go2rtc's shared RTSP port, where every camera's own publisher is connected,
  so the library correctly refuses to guess from it and answers "unknown" -
  and "unknown" never releases.

  A battery camera therefore renewed its keepalive indefinitely against a camera
  nobody was watching - draining it, and leaving the camera parked in a
  permanently-retrying state so that opening its live view landed on a session
  that never delivered a frame. Refreshing appeared to fix it because a retry
  happened to be mid-flight with media.

  The library now supports asking go2rtc who is watching *without* registering
  the stream (`go2rtc_register=False`, requires 0.13.1), so both problems are
  avoided at once: no duplicate registration, and real viewer detection.

## [2.9.20]

### Fixed
- **The log is readable again, and no longer contains device credentials.** The
  underlying device library logs routine chatter at WARNING - every ping, every
  received frame, every command and connect, the full login response, and, on
  each device client's construction, the entire raw device record *including
  that device's password and AES key*. On a normal fleet that is a few lines
  every 30 seconds per device, which buries everything else and writes
  credentials to disk in plaintext.

  Home Assistant's `logger:` option can only set a level per logger, and a level
  is the wrong instrument here: of the library's nine WARNING call sites, exactly
  one is worth keeping - `connect device error`, the only signal that a device
  failed to connect. Turning that logger down to `error` silences the flood by
  throwing away precisely the message that tells you something is wrong.

  So the noise is filtered by message instead. Real failures are untouched,
  `connect device error` still comes through, and anything unrecognised is
  always emitted - if the library rewords a line, the worst case is that some
  noise returns, never that a new failure is swallowed. Set
  `aidot.device_client: debug` to bring the protocol chatter back when actually
  debugging. The credential dump is dropped at every level, including debug.

  If you added a `logger:` override to work around this, remove it - an override
  of `error` will still hide `connect device error` and defeat the fix.

## [2.9.19]

### Fixed
- **Devices no longer read as permanently disconnected on newer installs.** The
  LAN-session check compared a private attribute against an enum that exists
  only in one version of the underlying device library. On the newer version -
  the one Home Assistant core's own AiDot integration requires - neither the
  attribute nor the enum is there, so the check answered "not connected"
  forever and every device looked permanently offline. Nothing raised an error,
  which is what made it easy to miss; the cost was a pointless reconnect
  attempt on every poll. The check now asks the library, which knows which
  signal the installed version actually maintains. Lights were never affected -
  their availability deliberately does not depend on this check.

### Changed
- **Library floor raised to `python-aidot-cameras[webrtc]>=0.13.0`.** Required
  by the fix above. That release also brings two things worth knowing about:

  A camera that advertises an address Home Assistant cannot reach now works.
  Previously the only address ever offered to the camera was the one it
  advertised, so a camera on a different subnet negotiated a session and then
  showed nothing at all. It now also uses the address the camera's own
  connectivity checks arrive from. Cameras reachable at the address they
  advertise behave exactly as before.

  The dependency on the underlying device library widens from an exact version
  to a range. That is what lets this integration be installed alongside Home
  Assistant core's own AiDot integration, which requires a version the old
  exact pin ruled out.

## [2.9.18]

### Changed
- **Library floor raised to `python-aidot-cameras[webrtc]>=0.12.17`.** That
  release fixes SDES cameras negotiating a session and then delivering zero
  bytes: the camera's `webrtcResp` answer was parsed before it had arrived, so
  no ICE credentials were read, nothing was ever nominated, and the camera - a
  controlled ICE agent - stayed in "Checking" and never sent SRTP. Every
  A001513 and A001064 was affected; DTLS cameras were not, which is why only
  part of a fleet appeared broken. 0.12.17 also moves the battery-hostile
  options out of caller-visible settings and into the library (Home Assistant
  surfaces those options, and one of them re-broke every battery camera), and
  makes the TURN relay a working fallback for a camera the host cannot reach
  directly.

  A battery camera that will not wake still returns no media; nothing in this
  release wakes a sleeping camera.

## [2.9.17]

### Fixed
- **Battery cameras (the L2 / A001513) reconnect far more reliably.** Requires
  library 0.12.16. The library used to register a brand-new camera-side session
  on every reconnect attempt and never release the old ones, so a battery camera
  that had to retry could pile up sessions faster than it freed them and stop
  serving video entirely until it timed out or was power-cycled. It now reuses a
  single session across retries and backs off when the camera reports it has no
  free session, instead of hammering it. Measured on an L2: two back-to-back
  live views now both play, where the second in a row used to come up blank.

  (A rapid third view in quick succession can still occasionally come up blank on
  a battery camera - a separate wake-timing issue being worked on next; normal
  use, with time between views, is unaffected.)

## [2.9.16]

### Fixed
- **Battery cameras (the L2 / A001513) show live video again.** Requires library
  0.12.15. The library made an AWS-KVS pre-connect for battery cameras only,
  which provisioned the camera's session toward KVS - its media went there
  instead of to the integration, so the session connected, the serve started,
  and the picture stayed blank forever. That call is now off by default.
  Measured on an L2: h264 1280x960 with audio, where before there was no media
  at all.

  0.12.15 also stops a battery camera from skipping the TURN relay: these
  cameras sleep and are woken through the cloud and have no LAN address, so the
  relay is their only route back - which means **LAN-direct** connection mode no
  longer breaks them. Two SDES serve bugs are fixed alongside it (a payload-type
  narrowing that quietly stopped working when the camera offered a third video
  codec, and an RTSP push that failed outright when the camera's audio type
  could not be determined).

## [2.9.15]

### Fixed
- **Docs and option text caught up with current behavior.** The Configure dialog
  still described pre-2.9.12 defaults: warm-hold "default 300s" (it is now 0 =
  always warm), startup prewarm "off by default" (it is on), a fixed
  concurrent-stream cap of 3 (it now sizes itself to the camera count).
  The README now also notes the blank-mains-picture fix in 2.9.14 and that the
  integration serves mains streams directly (`AIDOT_SERVE_RELAY=0`). Wiki pages
  updated to match.

## [2.9.14]

### Fixed
- **Require library 0.12.14 - DTLS live video works again.** The library's
  serve-wait loop ended its viewer check with an unconditional `break`, so any
  positive idle window tore down a healthy ffmpeg serve after a single half-second
  tick and respawned it forever. Every DTLS camera went dark (go2rtc saw 404s or
  unreadable data) while `mains_idle_s = 0` configurations were untouched - which
  is why the never-release default of 2.9.12 masked it and a custom idle window
  re-armed it. 0.12.14 also stops missing audio from holding video hostage in the
  serve mux, and stops an abandoned mux thread from starving its replacement.

  With the teardown fixed, idle release now genuinely works: an unwatched camera
  goes dormant after its idle window and a cold wake reaches first HLS parts in
  about 16 seconds (validated live).

### Changed
- **The serve-relay is disabled by default.** Its accept thread was observed dead
  on HA 2026.7 with no recovery while a camera held its warm session, leaving the
  public serve port unconnectable. ffmpeg now serves its port directly; set
  `AIDOT_SERVE_RELAY=1` to re-enable the relay for testing.

## [2.9.13]

### Fixed
- **DTLS cameras produced nothing at all.** 2.9.8 began passing `go2rtc_url` to the
  library so it could ask go2rtc who was watching. That also switched on the
  library's own go2rtc registration, which PUTs the same stream this integration
  already registers - a duplicate registration that re-points the source while a
  stream is mid-flight. On this fleet the three DTLS cameras then served nothing,
  through both go2rtc and Home Assistant's own stream, while the build without it
  served all four.

  It is no longer passed. Its only purpose was the viewer check, which no longer
  matters: mains cameras never release (`mains_idle_s` defaults to 0) and battery
  cameras fall back to the socket check. A note in the source records why, so it is
  not re-added without first making the library skip registration when the consumer
  already registers.

## [2.9.12]

### Fixed
- **Live views are instant again, without cameras streaming around the clock.**
  The blackout that led to the 2.9.11 rollback was not a media fault. Before the
  idle-release work, the "is anyone watching?" check could never answer no - it
  watched a shared port that always had a peer - so every camera streamed 24/7 and
  video was always instantly there. Fixing that made cameras correctly go dormant,
  and a cold wake on these measures 16-22 seconds, which reads as a broken view.

  Mains cameras now stay warm (`mains_idle_s` defaults to 0 = never release) and
  are pre-warmed at startup again. Battery cameras still go dormant, which is where
  dormancy actually saves something. Both remain configurable.

- Requires library 0.12.13, which brings everything found while chasing this: the
  go2rtc request storm that blacked out all cameras, the self-referential go2rtc
  registration, idle-release for DTLS cameras, the SRTP key-restart re-introducing
  two earlier media bugs, three lifecycle leaks, dead go2rtc streams left behind by
  a dormant camera, and a normal consumer disconnect being logged as a failure.

## [2.9.10]

### Fixed
- **All cameras went black.** Library 0.12.10 put a go2rtc viewer check inside a
  watchdog that ticks twice a second, opening a fresh HTTP session each time - a
  request storm aimed at the service that also has to serve the video, which
  stopped go2rtc answering at all. Cameras still reported as streaming while
  nothing could be pulled from them. Requires library 0.12.12, which caches that
  answer. Nothing to change in your settings.

## [2.9.9]

### Fixed
- **A camera could show a connected stream with no picture.** 2.9.8 began passing
  `go2rtc_url` to the library so the viewer-aware idle check could work - which
  also switched on the library's own go2rtc registration, and in push mode the URL
  it registered was that stream's own address. go2rtc became its own producer: the
  stream listed a producer, nothing fed it, and consumers got a connection with no
  media. Seen on the A001064 PTZ, whose stream had two producers, one of them
  itself. Requires library 0.12.11, which refuses to register a source that would
  loop. Nothing to change in your settings.

## [2.9.8]

### Fixed
- **Cameras streamed when nobody had opened one.** Three separate causes, found by
  auditing after exactly that report:
  - Startup pre-warm opened a session on *every* mains camera at every restart and
    reload, with no viewer present. It is now **off by default** (a new "Warm
    camera sessions at startup" option turns it back on) and it skips a camera the
    cloud says is offline.
  - The integration never passed `go2rtc_url` to the library, so the viewer-aware
    idle check added in library 0.12.9 was unreachable here and fell back to a
    socket check that is wrong in push mode. Both stream-start paths now pass it.
  - Motion pre-warm could start a stream on an offline camera, driven by a cloud
    poll rather than anything a user did.
- **An offline camera kept streaming.** Going offline only made the entities
  unavailable, which is presentation; the keepalive stayed latched on, keeping a
  renew POST every 20s and a wake probe every 10 minutes at a camera nobody can
  view. Seen live on a battery camera already down to 5%. A camera that goes
  offline while streaming is now stopped.
- Requires library 0.12.10, which fixes idle-release for DTLS cameras (0.12.9 only
  covered the SDES path), the SRTP key-restart re-introducing two earlier media
  bugs, and three lifecycle leaks.

## [2.9.7]

### Fixed
- **All cameras kept streaming after you viewed one.** The library decided whether
  a camera was idle by checking for a TCP client on its serve port - but go2rtc
  attaches there as the producer and never lets go, so every camera looked
  permanently watched and none went dormant. Each one held a concurrency slot, kept
  decrypting, and drained the battery models. Measured here: five cameras, nobody
  watching, still producing 7 minutes into a 5 minute idle window. Requires library
  0.12.9, which asks go2rtc how many viewers a stream actually has.

## [2.9.6]

### Fixed
- **Cameras beyond the third never played.** The library caps how many camera
  serves run at once (host protection, default 3) and a camera holds its slot for
  the life of its serve - so on an account with more cameras than the cap, the
  extras did not take turns, they never streamed and nothing said why. Confirmed
  on this fleet: with 4 DTLS cameras the fourth logged "waiting for a stream slot
  (cap reached)" every time, and it was exactly the camera that would not play.
  The integration now sizes the cap to its own camera count on every device-list
  sync, so every camera can hold a slot. Setting `AIDOT_MAX_CONCURRENT_STREAMS`
  still overrides it for anyone protecting a small host.

## [2.9.5]

### Fixed
- **Requires library 0.12.7, which restores live video and camera audio.** Two
  independent causes had to be fixed. First, camera audio was costing the video: the
  SDP advertises two payload types per media line and ffmpeg binds the first, so the
  camera's PCMA audio was discarded in favour of the advertised PCMU - and since the
  mpegts mux withholds its PAT/PMT until every mapped stream has produced a packet, a
  viewer got an accepted connection and then nothing at all, with signaling
  perfectly healthy. The audio payload type is now narrowed to the one in use, with
  a video-only fallback so audio can never cost the picture - and the serve waits
  for the session's first media before launching, rather than a deadline shorter
  than the camera's own cold start, which is what made audio intermittent. Second,
  the MQTT
  password the cameras sign in to the broker with rotates on every account login,
  and it was being persisted, so a dead credential came back from disk on every
  start and the broker refused it forever - which killed WebRTC signaling while
  snapshots kept working. See the library changelog for the full set of fixes;
  this raises the requirement floor so an existing install actually gets them.
- **A bulb that drops off the LAN no longer republishes its last-known state as
  current.** The "we have heard from this device" flag was set on the first LAN
  push and never cleared, so when the six-hourly device-list refresh carried the
  cloud's reachability flag back on, the light became available again and showed
  its stale on/brightness/colour - with every command failing, since control is
  LAN-only. The flag now follows the LAN session in both directions, so an
  unreachable bulb reads as unknown rather than confidently wrong.
- **A light coordinator that fails to start now logs why.** Its failure handler
  read an attribute that exists only on the camera client, so it raised a second
  error inside the handler and lost the original cause.
- **A camera-looking device the library cannot build a camera client for is now
  skipped rather than driven with camera calls.** The integration and the library
  each had their own idea of what a camera is, and the library's is what decides
  which class comes back; on a disagreement the first camera-only call failed,
  taking down a whole platform's setup rather than one device. The library's
  answer now decides, and a mismatch is logged.
- **A rejected login now says so.** The library maps only one of the server's
  several bad-credential codes to a typed error; the others escaped the config
  flow as an opaque "Unknown error" plus a traceback in the log, so a wrong
  password looked like a bug. Such a login is now reported as invalid
  authentication, with the underlying error logged.
- **Bulbs that are online in the app but missing from Home Assistant.** The
  light filter required `type == "light"` exactly and indexed `aesKey` blindly -
  an empty list raised IndexError out of the device-list filter, which dropped
  every remaining light rather than the odd one. Devices are now accepted on
  advertised light capability as well as type, the aesKey check is defensive,
  and any cloud device that becomes neither camera nor light is logged so a
  missing entity is diagnosable instead of silent.
- Library floor raised to `python-aidot-cameras[webrtc]>=0.12.2`, which
  re-fetches the MQTT password when the broker rejects it (any other login
  rotates it) instead of retrying a dead credential forever, and stops leaking
  go2rtc stream registrations.

## [2.9.3]

### Fixed
- **A light that is not reachable over the LAN no longer reports a made-up
  "off".** These devices are controlled on the LAN only, so with no LAN session
  the library holds default values, not the device's real state. A bulb that was
  powered on but off-LAN therefore showed as "off" - and tapping it returned an
  opaque HTTP 500. Such a light now reports its state as unknown, and a command
  it cannot deliver raises a clear "not reachable over the local network"
  message instead of a server error.
- Library floor raised to `python-aidot-cameras[webrtc]>=0.12.1`, which stops
  logging one warning per unsupported device (Zigbee sub-devices, remotes) on
  every device-list refresh.

## [2.9.2]

### Fixed
- **AiDot lights stayed unavailable after the 2.9.0 upgrade.** Non-camera devices
  now run on upstream's device client, which only marks a device online after a
  successful LAN login - so a bulb that is reachable through the cloud but whose
  LAN control port was not reached (not yet discovered, different VLAN, asleep)
  never became available. The coordinator now carries the cloud's reachability
  flag onto those devices, which is what the camera path already did.

## [2.9.1]

### Fixed
- **Lights came back unavailable after the 2.9.0 upgrade, and reloading the
  integration failed.** 2.9.0 moved non-camera devices onto upstream's own device
  client, but the coordinator still called helpers that only the camera client
  provides (`set_status_fresh_cb`, `connect_and_login`, `device_id`), so every
  light coordinator raised `AttributeError` on setup and the config entry could
  not unload (`'DeviceClient' object has no attribute 'set_status_fresh_cb'`).
  The coordinator now speaks upstream's own API for those devices - assigning
  `on_status_update`, reading `info.dev_id`, and treating upstream's
  `DeviceState.AUTHENTICATED` as connected - while camera clients keep using
  their own helpers.

## [2.9.0]

### Changed

- **Library floor raised to `python-aidot-cameras[webrtc]>=0.12.0`, which now
  extends the upstream `python-aidot` library instead of forking it.** The library's
  import name changed from `aidot` to `aidot_cameras`, so every import here moved
  with it. Non-camera devices (lights, plugs, switches) are now handled by
  upstream's own code, with the camera layer out of their path entirely; camera
  behavior is unchanged.
- **Debug logging now covers both namespaces.** The manifest declares `aidot` and
  `aidot_cameras` as loggers, so setting either to debug captures the full picture
  (upstream device/protocol logs under `aidot`, camera and account logs under
  `aidot_cameras`).

## [2.8.14]

### Fixed
- **RGBW+CCT bulbs no longer show a stale color when resting in white/color-temp
  mode** (e.g. a bulb set to 3000K that kept displaying its last purple in HA).
  These bulbs report unambiguous single-field deltas but an ambiguous login-sync
  that returns both color registers, so the active mode was unknown at startup
  and the entity surfaced the retained RGB color. The light now defaults dual-mode
  bulbs to color temperature at startup and follows the device's active color mode
  (from the library's `active_color_mode`, floor raised to
  `python-aidot-cameras[webrtc]>=0.11.14`); an unambiguous color/CCT change flips
  the mode correctly.

## [2.8.13]

### Changed
- **Library floor raised to `python-aidot-cameras[webrtc]>=0.11.13`.** Fixes an
  SDES (battery) camera stream break: during a key-restart (when the camera's
  answer SRTP key differs from the offer) the ffmpeg bridge's process-observe
  loop could tear itself down on the old process's exit and starve the restarted
  ffmpeg, turning a fast restart into a 40-60s reconnect. Also makes the DTLS
  serve-open timeout tunable via `AIDOT_DTLS_SERVE_OPEN_TIMEOUT_S` (default 30,
  unchanged).

## [2.8.12]

### Changed
- **Library floor raised to `python-aidot-cameras[webrtc]>=0.11.12`.** Quiets an
  idle DTLS camera (model IPC.A000088) that the cloud reports online but that
  never answers WebRTC, which flooded the log and burned CPU. The serve path no
  longer runs a discarded H.264 decode (the sole source of a
  172-warning-per-11min flood; a keyframe/gap canary at DEBUG replaces it),
  `aioice.ice` / `aioice.turn` are capped at WARNING, the vendored h264
  decode-failure warning is rate-limited on the live-view path, an expected
  ffmpeg teardown (signal -9) is logged at DEBUG instead of WARNING, and retries
  for a persistently-unreachable idle camera back off to a slow probe (default
  after 5 consecutive failures, `AIDOT_DTLS_SLOW_PROBE_THRESHOLD`).

## [2.8.11]

### Changed
- **Library floor raised to `python-aidot-cameras[webrtc]>=0.11.11`.** Fixes a
  camera-signaling correctness bug: the per-stream MQTT session now ends promptly
  (with a warning) when the broker terminally drops it after connecting - e.g. the
  account's persistent client reclaiming the same client id ("session taken over")
  or revoked credentials - instead of polling a dead connection until the stream's
  duration deadline and silently starving the camera of signaling. Also removes a
  redundant, log-flooding aioice debug override on the DTLS path.

## [2.8.10]

### Changed
- **Library floor raised to `python-aidot-cameras[webrtc]>=0.11.10`.** Turning on
  debug logging for the integration no longer floods the log with per-packet lines
  from `aioice` (the STUN/TURN engine). The 0.11.9 flood cap only quieted the
  vendored aiortc RTP loggers; the external `aioice.ice` / `aioice.turn` loggers
  are now capped the same way, so `aidot` debug stays useful (DTLS, ICE state, and
  data-channel setup still log) without the packet firehose that can strain the
  recorder on a microSD host. An explicit log level you set yourself still wins.

## [2.8.9]

### Changed
- **Library floor raised to `python-aidot-cameras[webrtc]>=0.11.9`.** A camera that
  connects but never sends video (NO_MEDIA - e.g. a battery or PTZ camera whose
  media cannot traverse the cloud relay) no longer fills the log with repeated
  `ffmpeg SDES stderr` WARNINGs; that expected empty-output case now logs at
  debug, while a genuine ffmpeg error still warns. Added a Troubleshooting entry
  for cameras that connect with a blank picture.

## [2.8.8]

### Changed
- **Library floor raised to `python-aidot-cameras[webrtc]>=0.11.8`.** A camera the
  cloud reports offline (e.g. an unplugged or dead camera) no longer drips
  repeated "open failed" warnings into the log; those expected failures now log at
  debug while the device is offline. A genuine failure on an online camera still
  warns.

## [2.8.7]

### Changed
- **Library floor raised to `python-aidot-cameras[webrtc]>=0.11.7`.** This ships
  two fixes surfaced from a live log review:
  - a blocking file read (the SDES sprop cache) no longer runs on the event loop,
    so Home Assistant no longer flags a blocking call "causing stability issues";
  - the vendored aiortc per-packet RTP loggers are capped by default, so enabling
    debug logging on the `aidot` logger no longer floods the log with thousands of
    packet lines per second (useful DTLS/ICE/SCTP debug still flows).

## [2.8.6]

### Changed
- **Library floor raised to `python-aidot-cameras[webrtc]>=0.11.6`.** This ships
  the camera-module correctness hardening from a whole-module library audit:
  - a snapshot taken during a live view no longer briefly interrupts that view;
  - a transient MQTT broker drop no longer ends a camera stream's signaling;
  - a cancelled cold open no longer leaks sockets/threads/temp files (which could
    eventually reach "Too many open files");
  - event-video and thumbnail fetches now refresh an expired token and retry;
  - truncated H.264 parameter sets are no longer cached corrupt.

  The two concurrency/reconnect fixes were verified live against real cameras.

### Fixed
- The hub **Reload** button now shows an `mdi:reload` icon.

## [2.8.5]

### Fixed
- **The integration no longer reloads itself on every token refresh.** The
  library persists a refreshed account token back into the config entry
  (`async_update_entry`), and the update listener fired on that data write too,
  reloading the whole integration on each token refresh. Every reload churned
  all entities, **re-primed the camera motion poll** - so a motion event landing
  in the window right after a reload was dropped and occupancy reset to off - and
  interrupted active streams. The listener now reloads only when the *options*
  actually change. (This is why motion/occupancy could appear stuck and why the
  integration seemed to restart on its own.)

### Added
- **A Reload button on the AiDot hub device.** One-click reload of the
  integration (unload + set up again) - handy after a network change or to
  re-prime the motion poll without restarting Home Assistant. The entry's
  built-in Reload (its `...` menu) continues to work as well.

## [2.8.4]

### Changed
- **Library floor raised to `python-aidot-cameras[webrtc]>=0.11.5`.** This ships
  two library improvements to users:
  - **Battery cameras stay awake for the whole live view.** A battery model's
    low-power timer used to return it to sleep ~25 s into a view, dropping the
    stream mid-view; the library now renews the cloud keep-alive every 20 s for
    the duration of a battery stream (app parity). Mains cameras are unaffected.
  - The library's `paho-mqtt` floor was lowered to `>=1.6.1`, which resolves the
    dependency conflict with Home Assistant's custom-component test tooling
    (`pytest-homeassistant-custom-component` pins `paho-mqtt==1.6.1`).

## [2.8.3]

### Added
- **CI now runs HACS + hassfest validation.** A `hacs/action` job (default
  branch / weekly schedule - the action validates the published default branch,
  not a feature ref) and a hassfest job keep the custom-repo structure and the
  manifest honest. The `brands` check is skipped by design: the `aidot` brand
  belongs to the core integration this repo overrides. The README and CI now
  document that domain override explicitly.

### Fixed
- **Two exception messages were invalid per Home Assistant's translation rules.**
  `ptz_failed` and `talk_no_audio` wrapped their `{direction}`/`{media}`
  placeholders in single quotes, which HA reserves for literal-quote escaping;
  hassfest rejected them. Unquoted (surfaced by the new hassfest job).
- **`ffmpeg` is now declared in `after_dependencies`.** The clip-transcode proxy
  uses Home Assistant's `ffmpeg` component but never declared it - hassfest flags
  undeclared component use.
- **`hacs.json` no longer carries manifest-only keys.** It had `integration_type`
  and `config_flow` (which belong in `manifest.json`), so HACS flagged the file
  as invalid. Reduced to the valid minimal form.

## [2.8.2]

> Version note: this release deliberately numbers **above** the abandoned
> `2.8.0`/`2.8.1` tags (an old, since-superseded branch that was renumbered back
> to the 2.7.x line). Those orphans sit at higher semver than 2.7.5, so HACS -
> which resolves by version, not publish date - could offer them as "newest"
> even though they predate and lack every 2.7.2->2.7.5 fix. Releasing the
> current code as 2.8.2 makes the newest semver the current, correct code for
> everyone, without deleting history.

### Security
- **Signed clip URL no longer leaked to the debug log.** The clip-transcode
  proxy logged the full ffmpeg argv at debug, which included the signed,
  time-limited CloudFront/HLS media URL (a bearer credential). The URL is now
  redacted in that log, matching the integration's existing signed-URL
  redaction policy.

### Fixed
- **Clip cache could be corrupted by a lock-eviction race.** The per-event
  transcode lock was evicted on a bare `not lock.locked()` check, which can
  drop a lock while a woken waiter is still queued (release wakes it before
  `locked()` flips) - letting two ffmpeg encodes race the same cache file. The
  eviction now also requires no queued waiter.
- **Custom stream-port base is cleared when unset.** `AIDOT_SERVE_PORT_BASE`
  was applied from the option but never cleared, so removing the option left
  the stale process-global port until a Home Assistant restart. It is now
  cleared on reload when the option is absent.

### Changed
- **Library floor raised to `python-aidot-cameras[webrtc]>=0.11.3`**, pulling in
  the library's hardening pass (mqttPassword no longer logged; atomic 0600
  token-cache write; corrupt-cache and several DTLS/SDES/playback error-path
  fixes).

## [2.7.5]

### Fixed
- **A token refresh could silently fail to persist.** `token_fresh_cb`
  persisted `login_info` into the config entry via a shallow `.copy()`.
  `login_info` also doubles as the account-shared cache for the
  persistent-MQTT connection and its guarding `asyncio.Lock` (persistent
  MQTT is on by default), so once that connection existed, the same live
  Lock ended up in `config_entry.data` too - which Home Assistant later
  serializes to JSON when it persists config entries to disk. This is the
  exact bug `python-aidot-cameras` 0.11.2 fixed for its own standalone CLI;
  found here as the natural next place the same `login_info` object gets
  persisted. Now uses `AidotClient.serializable_login_info()` (new in
  0.11.2, hence the bumped floor below) instead.
- **The SDES push serve toggle now has a proper label and description.** The
  `sdes_push` option shipped in 2.7.4 without a `strings.json`/`en.json`
  entry, so it rendered in the options dialog as a bare `sdes_push` key with
  no explanation. Added its label and description alongside the other SDES
  options.

### Changed
- Bumped the `python-aidot-cameras` floor to `>=0.11.2` - now required, not
  just recommended, since `serializable_login_info()` only exists there.

## [2.7.4]

### Fixed
- **SDES cameras (A001513/A001064) stream reliably under Home Assistant: serve
  mode is now PUSH.** The legacy pull chain - a single-connection ffmpeg
  `-listen` socket behind the serve-port relay that go2rtc PULLs - could jam:
  an eager go2rtc pull dialed during the 25-70 s SDES cold window, went stale
  in ffmpeg's one connection slot, ffmpeg died on the stale disconnect, the
  watchdog restarted cold, and the two sides kept missing each other - no
  viewer ever got media (reproduced live on HA 2026.7.1; go2rtc could not pull
  a single frame in any mode while the library logged healthy media). SDES
  cameras now PUBLISH into HA's go2rtc over RTSP (`sdes_push`, default on):
  ffmpeg pushes outbound - no listen slot, no relay, no pull-timing race - and
  go2rtc natively fans out to every viewer. Validated live end-to-end on a
  real A001513: H264 (1280x960) + PCMA tracks in go2rtc and frame grabs within
  seconds. DTLS cameras keep the proven pull serve.
- go2rtc only creates streams that have a source and rejects publish to
  unknown names (verified live), so push mode still registers the legacy
  serve URL as an inert placeholder - nothing listens on it, a consumer
  attach costs one instantly-refused dial - and the RTSP publish feeds the
  stream.
- Note: in push mode the library cannot observe viewer connections, so the
  no-viewer idle release does not apply - the session stays warm until
  stopped. Ideal for powered cameras; turn `sdes_push` off for battery-only
  SDES cameras if standby drain matters more than view latency.

## [2.7.3]

### Changed
- **Library floor raised to `python-aidot-cameras[webrtc]>=0.11.1`.** Pulls in the
  offline-keepalive fix: reconnect loops no longer chase cloud-offline cameras on
  the normal backoff cadence (each dead-camera retry held an open-gate slot for
  the full 30 s signaling timeout; observed live, two unpowered cameras pushed a
  healthy camera's cold open past two minutes). Retries pause while a device is
  cloud-offline and resume within ~30 s of it coming back online.

## [2.7.2]

### Fixed
- **Platinum quality scale re-earned.** Strict typing had drifted since v2.4.7
  (13 pyright-strict errors against HA 2026.2.3 + library 0.11.0): import
  locations that moved (`TALK_PCM_*` from `aidot.camera.constants`,
  `CameraDeviceInformation`/`CameraStatusData` from `aidot.camera.models`,
  `MediaClass`/`SirenEntityFeature`/`async_process_play_media_url` from their
  defining Home Assistant submodules), `resolve_connection_mode` now accepts any
  `Mapping` (config-entry options are a `MappingProxyType`), and the camera-only
  floodlight/siren properties narrow `coordinator.data` to `CameraStatusData`
  before touching camera attributes. pyright strict: 0 errors; 56 tests pass.
  `quality_scale.yaml` marks `strict-typing: done` and the manifest claims
  **platinum**.

## [2.7.1]

### Changed
- **Library floor raised to `python-aidot-cameras[webrtc]>=0.11.0`.** Pulls in two
  fixes validated live: relay-only SDES (battery) cameras stream again (the
  late-arriving relay candidates are now nominated - library #112), and the
  deferred security-review hardening (self-scoped DTLS 1.0 floor, MQTT command
  truthfulness, opt-in playback TLS, LAN de-eligibility - library #113).

### Fixed
- **Quality-scale claim restored.** The integration earned its way up the quality
  ladder (Bronze -> Silver -> Gold, with Platinum strict typing done in v2.4.7),
  but the manifest claim stayed `bronze` and the `quality_scale.yaml` checklist
  was lost in a repository re-plant. The checklist is restored with truthful
  statuses (`repair-issues` exempt - its flow was removed; `strict-typing` todo -
  drifted since v2.4.7) and the manifest now claims **gold**.

## [2.7.0]

### Fixed
- **Concurrent cold-open failures on startup.** Mains-powered cameras are warmed
  in the background at setup (staggered; battery cameras excluded), so multiple
  cameras loading at once no longer serialize through the library's open gate
  past Home Assistant's stream deadline. (#52)

## [2.6.4]

### Fixed
- **Corrected the recommended dashboard card config.** The README recommended the
  Advanced Camera Card with `live.provider: go2rtc`. For a non-Frigate camera the
  card resolves no go2rtc stream unless `live.go2rtc.url` and `live.go2rtc.stream`
  are set by hand, so tiles pinned to bare `go2rtc` start inconsistently or never
  start. The guidance now uses `provider: ha` -- the native Home Assistant path
  this integration already wires to go2rtc WebRTC -- and adds a static `16:9`
  `dimensions` block so tiles keep a fixed size instead of ballooning when a
  stream reconnects. Documentation only; no code change.

## [2.6.3]

### Fixed
- **Choppy camera audio under packet loss (DTLS cameras).** Raises the
  `python-aidot-cameras` floor to `>=0.9.2`, which locks the camera audio stream
  to its RTP clock and conceals lost packets with silence instead of letting the
  audio timeline compress and drift ahead of the video. No integration code
  change; the fix lives in the library and installs on restart.

## [2.6.2]

### Fixed
- **Documentation / Report-issue links in the distributed integration were
  broken.** The publish tooling's repo-slug rewrite was not idempotent: once the
  source already used the public slug, it double-appended, so the shipped
  `manifest.json` (the **Documentation** / **Report issue** buttons in Home
  Assistant) and the HACS install step pointed at a non-existent
  `.../hass-aidot-cameras-cameras` URL. The rewrite now optionally consumes an
  existing `-cameras` suffix, and the published links resolve correctly.

## [2.6.1]

Hygiene, robustness, and a security fix; no change to streaming behaviour.

### Fixed
- **User-facing repo links pointed at a stale URL.** `documentation` and
  `issue_tracker` (the **Documentation** / **Report issue** buttons in Home
  Assistant) and the HACS custom-repo install step in the README resolved to a
  repository slug that 404s; they now point at the correct public distribution
  repository.

### Security
- **Clip-playback proxy URLs are now signed.** The `/api/aidot/video` view is
  unauthenticated (the media-browser `<video>` element sends no HA auth), so it
  was gated only by the unguessable event id -- replayable indefinitely. The
  media source now mints a URL signed with an HMAC over `device + event +
  expiry` (per-process secret, never persisted), verified in the view with a
  constant-time compare and a 6 h expiry.

### Changed
- **`iot_class`** corrected from `cloud_polling` to `cloud_push` (the
  integration receives MQTT signaling and cloud motion-event push), and
  **`loggers: ["aidot"]`** added so HA can surface the library logger in the UI.
- **Coordinator background tasks** (LAN-control attach, stop-streaming /
  stop-motion on device removal, per-coordinator init) moved from
  `hass.async_create_task` to `config_entry.async_create_background_task` -- now
  tracked, named in diagnostics, and cancelled on entry unload.
- **Library floor raised to `>=0.9.1`** (camera-log fix + dependency floors).

### Internal
- Added unit tests for the camera entity (serve-port math, connection options,
  the `stream_source()` state machine, the stale-stream eviction watchdog, the
  status-overlay TTL) and for the signed-URL helpers.
- CI now installs the library at the shipped manifest floor.

## [2.6.0]

Baseline release prior to this changelog: go2rtc WebRTC streaming for AiDot /
Leedarson cameras (DTLS + SDES paths), L2 battery-camera support via cloud
pre-connect, two-way audio, PTZ, cloud event-clip playback, and the camera
control entities (siren, floodlight, night vision, motion sensitivity, ...).
