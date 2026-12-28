"""Searching the recordings in the media browser.

Every word of the search has to be in what names a recording: its camera, its
kind ("Person detected"), its day (2026-12-27, "today", "yesterday" or a
weekday) and its time. Words that can only be a day choose the days first, as
a day of cloud events is up to twenty requests.

The card is searched in the list last fetched, as it is browsed: a search
opens no session and wakes no camera.
"""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
import logging
import re
import time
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

_SOURCES = ("cloud", "sd")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
#: "07:", "7:30": the start of a time, not any place where the digits are.
_CLOCK = re.compile(r"\d{1,2}:[\d:]*")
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
    today = dt_util.now().date()
    deadline = time.monotonic() + SEARCH_SECONDS

    async def _one(dev_id: str, half: str, day: date) -> list[tuple[str, BrowseMedia]]:
        label = day.isoformat()
        known = f"{names[dev_id].casefold()} {' '.join(day_words(day, today))}"
        found = []
        try:
            async with asyncio.timeout_at(
                asyncio.get_running_loop().time() + max(deadline - time.monotonic(), 0)
            ):
                recordings = await source.async_recordings_of_day(dev_id, half, label)
        except TimeoutError:
            _LOGGER.debug("search: %s of %s took too long", label, half)
            return []
        except Exception:
            # One camera or day that cannot be read must not lose the others.
            _LOGGER.debug("search: could not read %s of %s", label, half, exc_info=True)
            return []
        for recording in recordings:
            clock = recording.title.rpartition(" - ")[2]
            text = f"{known} {recording.title.casefold()}"
            if all(_fits(word, clock, text) for word in words):
                recording.title = f"{names[dev_id]} - {recording.title} ({label})"
                found.append((clock, recording))
        return found

    results: list[BrowseMedia] = []
    for day in days:
        of_day = [
            hit
            for hits in await asyncio.gather(
                *(_one(dev_id, half, day) for dev_id in names for half in halves)
            )
            for hit in hits
        ]
        of_day.sort(key=lambda hit: hit[0], reverse=True)
        results += [recording for _, recording in of_day]
        if len(results) >= MAX_RESULTS or time.monotonic() >= deadline:
            break
    return results[:MAX_RESULTS]
