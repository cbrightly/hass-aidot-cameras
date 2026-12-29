"""What a camera's card holds, in the shapes the browser needs it.

Separate from media_source.py for the same reason recordings.py is: the rules
here are about the cards and the clock, and they are worth testing without Home
Assistant's browse types in the way.

The tree is built from the records alone. The HASLISTEVENT occupancy map is
not shown: it names no recording to play, the app only uses it to mark days on
a calendar, and measured 2026-08-11 one A000088 returned four real recordings
and an all-zero map for the same window.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, tzinfo
from typing import Optional

from aidot_cameras.camera.sd_events import SdEvent

from .const import (
    SD_CACHE_TTL_S,
    SD_PLAYBACK_BATTERY_FLOOR_PCT,
    SD_PLAYBACK_CAP_S,
    SD_PLAYBACK_IDLE_S,
    SD_PLAYBACK_MARGIN_S,
    SD_PLAYBACK_MODELS,
    SD_PLAYBACK_STALL_S,
    SD_UNANSWERED_TTL_S,
)

#: Prefix of a playable recording's key, the part of its media identifier
#: after ``<device>/``. Cloud event ids look like ``v1:<uuid>``, so the two
#: cannot be confused.
SD_KEY_PREFIX = "sd-"


@dataclass
class SdCache:
    """One camera's last on-device listing, and when it was taken."""

    records: list[SdEvent] = field(default_factory=list)
    #: Did the camera reply to either request? An empty ``records`` is only a
    #: statement about the card when this is True. Carried through from the
    #: library rather than re-derived, because nothing on this side can tell
    #: silence from an empty card after the fact.
    answered: bool = True
    complete: bool = True
    #: Did the camera also say what it recorded round the clock? A listing over
    #: somebody's view does not ask for that.
    continuous_listed: bool = True
    fetched_at: float = 0.0
    #: Pictures the camera gave for its newest recordings, keyed by
    #: sd_record_key, when a session was there to ask through.
    thumbnails: dict[str, bytes] = field(default_factory=dict)

    def is_stale(self, now: float) -> bool:
        """Is this listing old enough to be worth replacing?

        Asymmetric on purpose. A camera that ANSWERED gave a reading, and
        re-taking it costs a session. A camera that said nothing gave no
        reading at all - the same "we learned nothing" as having had no session,
        which deliberately leaves the cache untouched - so it expires far sooner
        and the next session that happens along retries it. One flat window,
        not a backoff for repeated silence.

        The asymmetry lives here rather than at the callers so that every path
        that consults staleness inherits it and none of them can disagree.
        """
        ttl = SD_CACHE_TTL_S if self.answered else SD_UNANSWERED_TTL_S
        return (now - self.fetched_at) > ttl


def record_local_time(record: SdEvent, tz: tzinfo) -> datetime:
    """A record's UTC stamp on the user's clock.

    The record is UTC - the vendor's own field is named startutctime - and the
    day folders are local, because a user browsing "2026-08-11" means their day.
    """
    return datetime(*sd_record_stamp(record), tzinfo=UTC).astimezone(tz)


def record_days(
    records: Iterable[SdEvent], tz: tzinfo
) -> list[tuple[str, list[SdEvent]]]:
    """Group records into local day folders, newest day and record first.

    Days with nothing in them do not appear at all - an empty day folder is a
    thing a user has to open to learn nothing, and this browser exists to stop
    exactly that.
    """
    by_day: dict[str, list[tuple[datetime, SdEvent]]] = {}
    for record in records:
        try:
            when = record_local_time(record, tz)
        except ValueError:
            # A record whose date cannot exist is a decode that went wrong, and
            # dropping it is better than filing a recording under year 0. The
            # rest of the page is still real.
            continue
        by_day.setdefault(when.strftime("%Y-%m-%d"), []).append((when, record))
    out: list[tuple[str, list[SdEvent]]] = []
    for label in sorted(by_day, reverse=True):
        rows = sorted(by_day[label], key=lambda r: r[0], reverse=True)
        out.append((label, [record for _when, record in rows]))
    return out


def sd_card_known_absent(
    cache: Optional[SdCache], card_present: Optional[bool]
) -> bool:
    """Do we actually know there is no card in this camera?

    Shared by the folder's title and the note inside it so the two cannot come
    to different conclusions about the same camera.

    Two guards, and both are load-bearing. ``None`` is not absence: four of the
    seven cameras measured 2026-08-12 report nothing about their slot, including
    an A000088 - the same model as all three that do report - so a missing
    reading says nothing about the hardware. And a camera that ANSWERED outranks
    the flag: it is a cloud attribute that lags a card inserted a moment ago,
    while a reply is first-hand evidence that something was there to reply about.
    """
    return card_present is False and (cache is None or not cache.answered)


def sd_empty_message(
    cache: Optional[SdCache],
    card_present: Optional[bool] = None,
    card_recording: Optional[str] = None,
) -> str:
    """Why an on-device folder has nothing in it, in words a user can act on.

    Several conditions produce no items and they call for different actions. An
    empty folder that means four things is how this project's own diagnosis kept
    going in circles.

    ``card_present`` is the library's tri-state reading of the slot, and only
    an explicit False says anything here. None means nobody reported - four of
    seven measured cameras look like that, including an A000088, the same model
    as every camera that does report - so it is NOT evidence that a model cannot
    answer, and must leave the wording exactly as it was.

    There is still deliberately no "this model does not report its card
    contents" case. A listing can only prove support, and silence looks
    identical for a dead channel, a missing session and an empty slot. What the
    silent case CAN say is that we asked and got nothing - true, actionable, and
    it does not blame the card.
    """
    if sd_card_known_absent(cache, card_present):
        # Measured 2026-08-12: an online, healthy A000088 reporting
        # SDcardExistFlag false was being told the camera did not answer and to
        # press Refresh - three wrong claims and an action that cannot help.
        return "There is no SD card in this camera."
    if cache is None:
        return "Not listed yet - press the 'Refresh on-device recordings' button."
    if not cache.answered:
        # Never "nothing is on the card": the camera did not say that, and
        # saying it for them is how an unexplained empty folder gets read as a
        # fact.
        #
        # This used to add "some models do not report their card contents", on
        # the strength of an A001064 that answered nothing to five asks over
        # 84 s. That reading was wrong. The camera did reply; the reply is a few
        # KB and arrives as several SCTP fragments, and the SDES receive path
        # parsed each fragment as a whole frame - so the first was refused as
        # truncated and the rest decoded as noise. Fixed in library 1.0.0b34.
        # No model on the reference fleet is known to lack these commands, so
        # the message no longer sends anyone hunting a model limitation that
        # may not exist.
        return (
            "The camera did not answer when asked what it holds. It may "
            "have been offline or busy - try Refresh again."
        )
    if not cache.complete:
        return (
            "The camera sent a partial list - there may be more on the "
            "card than is shown."
        )
    if card_recording == "continuous" and not cache.continuous_listed:
        # Such a camera makes no recording of an event, so a listing that asked
        # for those alone found none on a card that was nearly full.
        return (
            "This camera records all day. Press the 'Refresh on-device "
            "recordings' button to list those recordings."
        )
    return "The camera reports nothing recorded on its card in this window."


def sd_record_stamp(record: SdEvent) -> tuple[int, int, int, int, int, int]:
    """A recording's UTC start to the second: (year, month, day, hour, minute,
    second), which orders recordings and compares with a datetime's
    ``timetuple()[:6]``."""
    return (
        record.year,
        record.month,
        record.day,
        record.hour,
        record.minute,
        record.second,
    )


def is_continuous(record: SdEvent) -> bool:
    """Whether this is one of the recordings a camera makes round the clock."""
    return bool(getattr(record, "continuous", False))


def sd_record_key(record: SdEvent) -> str:
    """A recording's stable key: its UTC start and event type.

    Not its position in the list: a refresh that finds a new recording shifts
    every index, and a key that moves would play a different clip than the one
    tapped.
    """
    return (
        f"{SD_KEY_PREFIX}{record.year:04d}{record.month:02d}{record.day:02d}"
        f"T{record.hour:02d}{record.minute:02d}{record.second:02d}"
        f"-{int(getattr(record, 'event', 0) or 0)}"
    )


def sd_record_start(key: str) -> Optional[datetime]:
    """The UTC start a key from sd_record_key carries, or None if ``key`` is
    not one. Its inverse, kept beside it so the two cannot drift apart."""
    if not key.startswith(SD_KEY_PREFIX):
        return None
    stamp = key[len(SD_KEY_PREFIX) :].split("-", 1)[0]
    if len(stamp) != 15 or not stamp.isascii():
        return None
    try:
        return datetime.strptime(stamp, "%Y%m%dT%H%M%S").replace(tzinfo=UTC)
    except ValueError:
        return None


def find_sd_record(cache: Optional[SdCache], key: str) -> SdEvent | None:
    """The listed recording ``key`` names, or None.

    Only a recording the camera itself listed can be played: the key comes in
    on an unauthenticated URL, and must not be a way to make a camera play an
    arbitrary time.
    """
    if cache is None or not cache.answered or not key.startswith(SD_KEY_PREFIX):
        return None
    return next((r for r in cache.records if sd_record_key(r) == key), None)


def sd_playable_model(model_id: Optional[str]) -> bool:
    """Has this model played a recording end to end? (SD_PLAYBACK_MODELS)"""
    return any(m in (model_id or "") for m in SD_PLAYBACK_MODELS)


def sd_playable(device_client: object) -> bool:
    """``sd_playable_model`` for a device client, whatever it has for info."""
    return sd_playable_model(
        getattr(getattr(device_client, "info", None), "model_id", None)
    )


def sd_battery_too_low(is_battery: bool, battery_pct: Optional[int]) -> bool:
    """Would playing wake a battery camera that is too low to spare it?

    An unknown charge is allowed: most cameras report none, and refusing them
    all would refuse the feature, not protect a battery.
    """
    return (
        bool(is_battery)
        and battery_pct is not None
        and battery_pct < SD_PLAYBACK_BATTERY_FLOOR_PCT
    )


def sd_capture_done(
    *,
    now: float,
    opened_at: float,
    first_bytes_at: Optional[float],
    last_growth_at: Optional[float],
    clip_seconds: Optional[int],
    ended: bool = False,
    gathering: bool = False,
) -> Optional[str]:
    """Whether a capture has everything it will get; why, or None to go on.

    Four ways to end, checked in this order:

    * ``ended`` - the camera marked the end of the recording (its PLAY_END,
      or on SDES the all-ones frame time): the capture is whole, however
      little wall-clock time it took. It wins over everything below, which
      are fallbacks for firmware that never marks the end.
    * ``cap`` - the hard ceiling, from the open, whatever else is true.
    * ``clip`` - the clip's own length (from the camera's PLAY_START reply)
      plus margin, counted from the first byte, has been captured.
    * ``idle`` - something arrived and then nothing more for
      SD_PLAYBACK_IDLE_S: the clip ended, or the camera stopped. While what
      arrived is still short of the clip's length, a stall is waited out for
      SD_PLAYBACK_STALL_S instead, since the clip has not ended.

    ``gathering``: the picture is had and the library is going back for the
    rest of the sound, which takes about as long as the clip and says itself
    when it is done. The clip's length is then no reason to stop.
    """
    if ended:
        return "ended"
    if now - opened_at >= SD_PLAYBACK_CAP_S:
        return "cap"
    if first_bytes_at is None:
        return None
    if (
        clip_seconds
        and not gathering
        and now - first_bytes_at >= clip_seconds + SD_PLAYBACK_MARGIN_S
    ):
        return "clip"
    if last_growth_at is None:
        return None
    short_of_clip = gathering or (
        bool(clip_seconds) and last_growth_at - first_bytes_at < 0.9 * clip_seconds
    )
    quiet = SD_PLAYBACK_STALL_S if short_of_clip else SD_PLAYBACK_IDLE_S
    if now - last_growth_at >= quiet:
        return "idle"
    return None
