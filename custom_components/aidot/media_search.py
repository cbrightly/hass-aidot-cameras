"""Searching the recordings in the media browser.

Every word of the search has to be in what names a recording: its camera, its
kind ("Person detected"), its day (2026-12-27, "today", "yesterday" or a
weekday) and its time. The cloud holds hundreds of events a camera and gives ten
a request, so as much as can be is left to it, as the app does: all cameras in
one list, newest first, of the days, cameras and kind that the words name. It is
read until there is enough to show.

The card is searched in the list last fetched, as it is browsed: a search
opens no session and wakes no camera.
"""

from __future__ import annotations

import asyncio
from datetime import date, time as dt_time, timedelta
import logging
import re
from typing import TYPE_CHECKING

from homeassistant.components.media_player.browse_media import (
    BrowseMedia,
    SearchMediaQuery,
)
from homeassistant.components.media_player.const import MediaClass
from homeassistant.components.media_source import MediaSourceError, MediaSourceItem
from homeassistant.util import dt as dt_util

from .const import CLOUD_LOOKBACK_DAYS

if TYPE_CHECKING:
    from .media_source import AidotMediaSource

_LOGGER = logging.getLogger(__name__)

#: The most that is shown, and the longest a search goes on for it.
MAX_RESULTS = 100
SEARCH_SECONDS = 20.0
#: How many events are looked at for a word that names nothing known. A week can
#: be thousands, and most such words are typing errors.
UNKNOWN_WORD_EVENTS = 200

_SOURCES = ("cloud", "sd")
#: The kinds the server can pick, by the words of the app's own filter
#: (``eventFilters``, 2026-12-28). It adds sitting pets to pets, too. Motion is
#: left out: that is also what an event without a kind of its own is called.
_KIND_CODES = {
    "person": ["4"],
    "pet": ["14", "25"],
    "vehicle": ["15"],
    "package": ["18"],
    "animal": ["26"],
}
#: What cloud events are titled with, so that such a word is not taken for a
#: camera's. "Recording" is not one: only what is on a card is called that.
_EVENT_TEXT = (
    "person pet sitting vehicle package animal motion sound detected event "
    "lingered linkage sensor trigger alarm glass break smoke baby cry"
)
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
#: "07:", "7:30": the start of a time, not any place where the digits are.
_CLOCK = re.compile(r"\d{1,2}:[\d:]*")
_DIGIT = re.compile(r"\d")
_WEEKDAYS = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)


def day_words(day: date, today: date) -> set[str]:
    """The words that name this day."""
    words = {day.isoformat(), _WEEKDAYS[day.weekday()]}
    if day == today:
        words.add("today")
    elif day == today - timedelta(days=1):
        words.add("yesterday")
    return words


def _names_a_day(word: str) -> bool:
    return word in ("today", "yesterday", *_WEEKDAYS) or bool(_DATE.fullmatch(word))


def _days(words: list[str], only: str | None) -> list[date]:
    """The days to look in, newest first."""
    today = dt_util.now().date()
    wanted = [w for w in words if _names_a_day(w)]
    return [
        day
        for day in (today - timedelta(days=n) for n in range(CLOUD_LOOKBACK_DAYS))
        if (only is None or day.isoformat() == only)
        and all(word in day_words(day, today) for word in wanted)
    ]


def _fits(word: str, clock: str, text: str) -> bool:
    if _CLOCK.fullmatch(word):
        return clock.startswith((word, f"0{word}") if word[1] == ":" else word)
    return word in text


def _between(words: list[str]) -> tuple[dt_time, dt_time] | None:
    """The first and last second of a day that all the times fit; None for none.

    ``07:`` is 07:00:00 to 07:59:59, ``7:3`` 07:30:00 to 07:39:59.
    """
    first, last = "00:00:00", "23:59:59"
    for word in words:
        if _CLOCK.fullmatch(word):
            word = f"0{word}" if word[1] == ":" else word
            first = max(first, word + "00:00:00"[len(word) :])
            last = min(last, word + "23:59:59"[len(word) :])
    try:
        span = dt_time.fromisoformat(first), dt_time.fromisoformat(last)
    except ValueError:
        return None
    return span if span[0] <= span[1] else None


def _known(word: str, names: dict[str, str]) -> bool:
    """Is it a day, a time, or in a camera's name or what events are titled?"""
    return bool(
        word in _EVENT_TEXT
        or _names_a_day(word)
        or _CLOCK.fullmatch(word)
        or any(word in name.casefold() for name in names.values())
    )


def _cameras(words: list[str], names: dict[str, str]) -> dict[str, str]:
    """The cameras whose events the words can name.

    A word that is in a camera's name and in no event's is for that camera.
    """
    for word in words:
        if word in _EVENT_TEXT or _names_a_day(word) or _CLOCK.fullmatch(word):
            continue
        if of_word := {d: n for d, n in names.items() if word in n.casefold()}:
            names = of_word
    return names


def _codes(words: list[str], names: dict[str, str]) -> list[str] | None:
    """The kinds of event to ask for; None for all of them."""
    for word in words:
        if word in _KIND_CODES and not any(
            word in n.casefold() for n in names.values()
        ):
            return _KIND_CODES[word]
    return None


async def async_search(
    source: AidotMediaSource, item: MediaSourceItem, query: SearchMediaQuery
) -> list[BrowseMedia]:
    """The recordings below ``item`` that the query names."""
    words = query.search_query.casefold().split()
    classes = query.media_filter_classes
    if not words or (classes and MediaClass.VIDEO not in classes):
        return []
    parts = (item.identifier or "").split("|")
    names = source.camera_names()
    if parts[0]:
        if parts[0] not in names:
            raise MediaSourceError(f"Camera {parts[0]} not found")
        names = {parts[0]: names[parts[0]]}
    halves = parts[1:2] if parts[1:2] else list(_SOURCES)
    days = _days(words, parts[2] if len(parts) > 2 else None)
    between = _between(words)
    if not days or between is None:
        return []
    today = dt_util.now().date()
    #: Day and time, for the order, and what it is.
    hits: list[tuple[str, str, BrowseMedia]] = []

    def _look_at(
        dev_id: str, day: date, recording: BrowseMedia, more: str = ""
    ) -> bool:
        clock = recording.title.rpartition(" - ")[2]
        text = " ".join(
            (names[dev_id], *day_words(day, today), recording.title, more)
        ).casefold()
        if not all(_fits(word, clock, text) for word in words):
            return False
        label = day.isoformat()
        recording.title = f"{names[dev_id]} - {recording.title} ({label})"
        hits.append((label, clock, recording))
        return True

    # A time is a small part of each day: asked for by itself, day by day, it is
    # a few requests and not the whole week's events.
    timed = any(_CLOCK.fullmatch(word) for word in words)
    spans = [(day, day) for day in days] if timed else [(days[-1], days[0])]

    async def _cloud(cameras: list[str], first: date, last: date) -> None:
        codes, found, looked_at = _codes(words, names), 0, 0
        known = all(_known(word, names) for word in words)
        try:
            async with asyncio.timeout(SEARCH_SECONDS):
                async for at, event, clip in source.async_cloud_clips(
                    cameras, first, last, codes, between if timed else None
                ):
                    # All it is, where the title says one: a person who also
                    # tripped a linkage is titled as that.
                    kinds = " ".join(map(str, event.get("eventDescList") or ()))
                    found += _look_at(event["deviceId"], at.date(), clip, kinds)
                    looked_at += 1
                    if found >= MAX_RESULTS or not (
                        known or found or looked_at < UNKNOWN_WORD_EVENTS // len(spans)
                    ):
                        break
        except TimeoutError:
            _LOGGER.debug("search: the cloud took too long, %d found by then", found)
        except Exception:
            # One account that cannot be read must not lose the others.
            _LOGGER.debug("search: could not read the cloud list", exc_info=True)

    async def _card(dev_id: str) -> None:
        found = 0
        for day in days:
            # A card's recordings are titled "Recording" and their time. Going
            # through a full card to find no person there holds everything up.
            text = f"{names[dev_id]} {' '.join(day_words(day, today))} recording"
            if not all(w in text.casefold() or _DIGIT.search(w) for w in words):
                continue
            await asyncio.sleep(0)
            try:
                recordings = await source.async_card_recordings_of_day(
                    dev_id, day.isoformat()
                )
            except Exception:
                _LOGGER.debug("search: could not read %s of a card", day, exc_info=True)
                continue
            found += sum(_look_at(dev_id, day, r) for r in recordings)
            if found >= MAX_RESULTS:
                break

    if "sd" in halves:
        for dev_id in names:
            await _card(dev_id)
    if "cloud" in halves:
        accounts = source.cameras_by_account(_cameras(words, names))
        await asyncio.gather(
            *(_cloud(cameras, *span) for cameras in accounts for span in spans)
        )
    hits.sort(key=lambda hit: hit[:2], reverse=True)
    return [recording for _, _, recording in hits[:MAX_RESULTS]]
