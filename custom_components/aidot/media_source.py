"""AiDot cloud recording media source."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Collection
from datetime import date, datetime, time as dt_time, timedelta, UTC
from typing import Any

from aidot_cameras.device_client import CameraDeviceClient

from homeassistant.components.media_player.browse_media import (
    BrowseMedia,
    SearchMedia,
    SearchMediaQuery,
)
from homeassistant.components.media_player.const import MediaClass
from homeassistant.components.media_source import (
    BrowseMediaSource,
    MediaSource,
    MediaSourceError,
    MediaSourceItem,
    PlayMedia,
    Unresolvable,
)
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from . import media_search
from .const import (
    CLOUD_LOOKBACK_DAYS,
    CLOUD_REQUESTS_AT_ONCE,
    DOMAIN,
    MAX_EVENTS_PER_DAY,
)
from .coordinator import get_camera_coordinators
from .proxy import (
    async_prewarm_events,
    cloud_event_seconds,
    event_time_suffix,
    sign_playback_url,
    split_event_time,
)
from .recordings import (
    day_summaries,
    day_windows,
    empty_cloud_message,
    events_for_window,
    newest_events,
)
from .sd_proxy import (
    describe_refusal,
    async_sd_media,
    play_refusal,
    sign_sd_thumbnail_url,
)
from .sd_recordings import (
    is_continuous,
    SD_KEY_PREFIX,
    SdCache,
    record_local_time,
    find_sd_record,
    record_days,
    sd_card_known_absent,
    sd_empty_message,
    sd_playable,
    sd_record_key,
    sd_record_stamp,
)

_LOGGER = logging.getLogger(__name__)


#: The two halves of a camera's folder. They are kept apart because they differ
#: by three orders of magnitude in cost and have opposite failure modes: the
#: cloud lists a camera that is offline and shows nothing without internet, the
#: card is the other way round.
SOURCE_CLOUD = "cloud"
SOURCE_SD = "sd"


async def async_get_media_source(hass: HomeAssistant) -> MediaSource:
    """Set up AiDot media source."""
    return AidotMediaSource(hass)


def _sd_records_of_day(
    cache: SdCache, day: str
) -> tuple[list[Any], dict[str, list[Any]]]:
    """One local day of a card: the recordings of events, and by their hour
    those made round the clock."""
    tz = dt_util.DEFAULT_TIME_ZONE
    events: list[Any] = []
    hours: dict[str, list[Any]] = {}
    try:
        first = datetime.strptime(day, "%Y-%m-%d").date()
        # Only that day's are sorted: a search asks for one day after another.
        start, end = (
            datetime.combine(d, dt_time.min, tz).astimezone(UTC).timetuple()[:6]
            for d in (first, first + timedelta(days=1))
        )
    except (ValueError, OverflowError):
        return events, hours
    near = [r for r in cache.records if start <= sd_record_stamp(r) < end]
    for record in dict(record_days(near, tz)).get(day) or ():
        if is_continuous(record):
            hour = record_local_time(record, tz).strftime("%H")
            hours.setdefault(hour, []).append(record)
        else:
            events.append(record)
    return events, hours


def _cloud_clip(device_id: str, event: dict[str, Any]) -> BrowseMediaSource:
    """A cloud event, as the browser lists it."""
    title = event.get("eventDesc") or "Event"
    secs = cloud_event_seconds(event)
    if secs:
        local = dt_util.as_local(datetime.fromtimestamp(secs, tz=UTC))
        title = f"{title} - {local.strftime('%H:%M:%S')}"
    return BrowseMediaSource(
        domain=DOMAIN,
        # The event time rides in the identifier (after "@") so the resolve can
        # sign it into the playback URL, which names the downloaded file after
        # the camera and this time.
        identifier=f"{device_id}/{event['eventUuid']}{event_time_suffix(secs)}",
        media_class=MediaClass.VIDEO,
        media_content_type="video/mp4",
        title=title,
        can_play=True,
        can_expand=False,
        thumbnail=event.get("picUrl") or None,
    )


class AidotMediaSource(MediaSource):
    """AiDot cloud recording media source."""

    name = "AiDot"

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(DOMAIN)
        self.hass = hass
        self._cloud_slots = asyncio.Semaphore(CLOUD_REQUESTS_AT_ONCE)

    def _camera_coordinator(self, device_id: str):
        """The camera a browse identifier names, or the error the browser shows."""
        coord = get_camera_coordinators(self.hass).get(device_id)
        if coord is None:
            raise MediaSourceError(f"Camera {device_id} not found")
        return coord

    async def async_resolve_media(self, item: MediaSourceItem) -> PlayMedia:
        """Resolve a recording's identifier to the URL that plays it: an MP4,
        or the playlist of a card recording that is still to be fetched."""
        identifier = item.identifier or ""

        # Only a recording is playable, and its identifier is the one form that
        # uses a slash: device_id/event_uuid for a cloud clip, device_id/sd-...
        # for a card recording. Every other identifier the browse tree emits
        # uses "|" and is a folder or an informational leaf.
        #
        # Home Assistant's media browser resolves ANY non-expandable child when
        # it is tapped (can_play only governs whether the play button is drawn,
        # not whether the tap resolves), so those "|"-identifiers reach here.
        # They must explain themselves, not raise a developer-facing error.
        if "/" not in identifier:
            if f"|{SOURCE_SD}|" in identifier and not identifier.endswith("|none"):
                # A card recording on a model that has not played one end to
                # end (SD_PLAYBACK_MODELS).
                raise Unresolvable(
                    "This recording is on the camera's SD card and cannot be "
                    "played here - open the clip in the AiDot app to watch it."
                )
            if "|" in identifier:
                raise Unresolvable("This is a listing, not a playable recording.")
            raise Unresolvable(f"Invalid identifier: {item.identifier!r}")

        device_id, event_uuid = identifier.split("/", 1)
        event_uuid, event_time = split_event_time(event_uuid)
        coord = get_camera_coordinators(self.hass).get(device_id)
        if coord is None:
            raise Unresolvable(f"Camera {device_id} not found")

        if event_uuid.startswith(SD_KEY_PREFIX):
            # A card recording; "/mp4" after its key asks for the finished file
            # (the clip page, in a browser that cannot play a playlist).
            event_uuid, _, form = event_uuid.partition("/")
            # Nothing is opened here - a resolve fires on a
            # mere tap - only the cheap checks that would make the play fail
            # anyway, said now in words instead of as a broken player. The
            # play itself happens when the player fetches the URL.
            if find_sd_record(getattr(coord, "sd_cache", None), event_uuid) is None:
                raise Unresolvable(
                    "This recording is no longer in the card's list - press "
                    "'Refresh on-device recordings' and open it again."
                )
            refusal = play_refusal(coord)
            if refusal is not None:
                raise Unresolvable(describe_refusal(refusal).capitalize() + ".")
            url, mime_type = await async_sd_media(
                self.hass,
                device_id,
                event_uuid,
                # A cast device is handed the file: not all of them take fMP4
                # segments, and none is asked here.
                as_file=form == "mp4"
                or getattr(item, "target_media_player", None) is not None,
            )
            return PlayMedia(url, mime_type)

        _LOGGER.debug("AiDot resolve_media: device=%s event=%s", device_id, event_uuid)
        # The cloud only offers an HEVC HLS (.m3u8) stream, which browsers can't
        # decode.  Hand the player a same-origin MP4 URL; the proxy resolves the
        # short-lived signed HLS URL from device+event itself and transcodes to
        # H.264.  We deliberately don't embed a CloudFront URL here - keeping it
        # off this unauthenticated endpoint avoids an SSRF/LFI vector.  The URL is
        # signed (HMAC over device+event+expiry) so the proxy can authenticate the
        # otherwise-unauthenticated <video> request.
        return PlayMedia(
            sign_playback_url(device_id, event_uuid, event_time=event_time),
            "video/mp4",
        )

    async def async_browse_media(self, item: MediaSourceItem) -> BrowseMediaSource:
        """Browse: root -> camera -> source -> day -> events."""
        identifier = item.identifier or ""

        if not identifier:
            return self._build_root()

        # The play identifier is the only one with a slash, and it is not
        # browsable - resolve_media handles it.
        if "/" in identifier:
            raise MediaSourceError(f"Not browsable: {identifier!r}")

        parts = identifier.split("|")
        if len(parts) == 1:
            return self._build_sources(parts[0])
        if len(parts) == 2 and parts[1] == SOURCE_CLOUD:
            return await self._build_days(parts[0])
        if len(parts) == 2 and parts[1] == SOURCE_SD:
            return await self._build_sd_days(parts[0])
        if len(parts) == 3 and parts[1] == SOURCE_CLOUD:
            return await self._build_day(parts[0], parts[2])
        if len(parts) == 3 and parts[1] == SOURCE_SD:
            return await self._build_sd_day(parts[0], parts[2])
        # The round-the-clock recordings of one hour, "h07". A bare number there
        # is a recording that cannot be played, and not a folder.
        if len(parts) == 4 and parts[1] == SOURCE_SD and parts[3][:1] == "h":
            return await self._build_sd_day(parts[0], parts[2], hour=parts[3][1:])
        raise MediaSourceError(f"Not browsable: {identifier!r}")

    async def async_search_media(
        self, item: MediaSourceItem, query: SearchMediaQuery
    ) -> SearchMedia:
        """Find recordings below ``item``, the newest first: all cameras, one
        camera, its cloud or card half, or one day (media_search.py)."""
        return SearchMedia(result=await media_search.async_search(self, item, query))

    def camera_names(self) -> dict[str, str]:
        """Every camera's name by device id."""
        return {
            dev_id: coord.device_client.info.name or dev_id
            for dev_id, coord in get_camera_coordinators(self.hass).items()
        }

    def cameras_by_account(self, device_ids: Collection[str]) -> list[list[str]]:
        """These cameras, those of one account together."""
        accounts: dict[str | None, list[str]] = {}
        for dev_id, coord in get_camera_coordinators(self.hass).items():
            if dev_id in device_ids:
                entry = getattr(coord, "config_entry", None)
                accounts.setdefault(getattr(entry, "entry_id", None), []).append(dev_id)
        return list(accounts.values())

    async def async_cloud_clips(
        self,
        device_ids: Collection[str],
        first: date,
        last: date,
        codes: list[str] | None,
        between: tuple[dt_time, dt_time] | None = None,
    ) -> AsyncIterator[tuple[datetime, dict[str, Any], BrowseMedia]]:
        """When, what and the clip of these cameras' cloud events, newest first.

        ``first`` and ``last`` are the days to look in, and ``between`` the first
        and last second to look at, of a single day. The cameras are of one
        account.
        """
        tz = dt_util.DEFAULT_TIME_ZONE
        start = datetime.combine(first, dt_time.min, tz)
        end = datetime.combine(last + timedelta(days=1), dt_time.min, tz)
        if between is not None:
            start = datetime.combine(first, between[0], tz)
            # An hour that the clocks go through twice is wanted both times.
            end = datetime.combine(last, between[1].replace(fold=1), tz)
            end = dt_util.as_local(dt_util.as_utc(end) + timedelta(seconds=1))
        # Not past now: an event that arrives between two pages moves the rest.
        end = min(end, dt_util.now())
        if start.timestamp() >= end.timestamp():
            return
        async for event in newest_events(
            self._camera_coordinator(next(iter(device_ids))).device_client,
            list(device_ids),
            int(start.timestamp() * 1000),
            int(end.timestamp() * 1000),
            codes=codes,
            slots=self._cloud_slots,
        ):
            secs = cloud_event_seconds(event)
            device_id = str(event.get("deviceId"))
            if (
                device_id in device_ids
                and secs
                and event.get("hasVideo")
                and event.get("eventUuid")
            ):
                at = dt_util.as_local(datetime.fromtimestamp(secs, tz=UTC))
                yield at, event, _cloud_clip(device_id, event)

    async def async_card_recordings_of_day(
        self, device_id: str, day: str
    ) -> list[BrowseMedia]:
        """What can be played off the card of one day, as the browser lists it."""
        cache = getattr(self._camera_coordinator(device_id), "sd_cache", None)
        if cache is None:
            return []
        # Sorted out once for all its folders: again for each hour of a full
        # card kept Home Assistant from everything else for most of a second.
        of_day = _sd_records_of_day(cache, day)
        if not any(of_day):
            return []
        found: list[BrowseMedia] = []
        for hour in (None, *of_day[1]):  # the day itself, then its hours
            folder = await self._build_sd_day(device_id, day, hour, of_day)
            found += [c for c in folder.children or () if c.can_play]
        return found

    def _build_root(self) -> BrowseMediaSource:
        children = [
            BrowseMediaSource(
                domain=DOMAIN,
                identifier=dev_id,
                media_class=MediaClass.DIRECTORY,
                media_content_type="",
                title=coord.device_client.info.name or dev_id,
                can_play=False,
                can_expand=True,
                can_search=True,
            )
            for dev_id, coord in get_camera_coordinators(self.hass).items()
        ]
        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=None,
            media_class=MediaClass.APP,
            media_content_type="",
            title="AiDot",
            can_play=False,
            can_expand=True,
            can_search=True,
            children_media_class=MediaClass.DIRECTORY,
            children=children,
        )

    def _build_sources(self, device_id: str) -> BrowseMediaSource:
        """The camera's two sources. Neither is opened to build this."""
        coord = self._camera_coordinator(device_id)

        cache = getattr(coord, "sd_cache", None)
        card_present = getattr(
            getattr(coord.device_client, "status", None), "sd_card_present", None
        )
        if sd_card_known_absent(cache, card_present):
            # Said here and not only inside the folder, because the note inside
            # is one expand away and this is the view a user actually scans. A
            # bare "On device" for an empty slot looks identical to a bare "On
            # device" for a camera nobody has any reading about, which is the
            # collapse of two different answers this subsystem exists to undo.
            sd_title = "On device - no card"
        elif cache is None or not cache.answered:
            # No timestamp when nothing was read. "as of 14:32" asserts that we
            # know what is on the card as of 14:32, and a camera that answered
            # nothing never told us - so the stamp would be the same invented
            # answer that `answered` exists to prevent one level down, just
            # phrased as a time. The folder itself says which of the two it is.
            sd_title = "On device"
        else:
            when = dt_util.as_local(datetime.fromtimestamp(cache.fetched_at, tz=UTC))
            # The age is stated rather than hidden, because browsing this
            # folder deliberately does NOT refresh it - a user looking at a
            # stale list has to be able to see that it is stale.
            #
            # The date appears as soon as the listing is not from today. A bare
            # clock time reads as this morning, and a listing days old is the
            # normal state rather than an edge case: only the button and the
            # piggyback ever take one, so a camera nobody streams and nobody
            # presses Refresh for keeps its listing for the life of the process.
            # A format that cannot express the age is worse than no age at all,
            # because it asserts a reading that did not happen.
            today = dt_util.as_local(dt_util.utcnow()).date()
            stamp = "%H:%M" if when.date() == today else "%Y-%m-%d %H:%M"
            sd_title = f"On device - as of {when.strftime(stamp)}"

        children = [
            BrowseMediaSource(
                domain=DOMAIN,
                identifier=f"{device_id}|{SOURCE_CLOUD}",
                media_class=MediaClass.DIRECTORY,
                media_content_type="",
                title="Cloud",
                can_play=False,
                can_expand=True,
            ),
            BrowseMediaSource(
                domain=DOMAIN,
                identifier=f"{device_id}|{SOURCE_SD}",
                media_class=MediaClass.DIRECTORY,
                media_content_type="",
                title=sd_title,
                can_play=False,
                can_expand=True,
            ),
        ]
        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=device_id,
            media_class=MediaClass.DIRECTORY,
            media_content_type="",
            title=coord.device_client.info.name or device_id,
            can_play=False,
            can_expand=True,
            can_search=True,
            children_media_class=MediaClass.DIRECTORY,
            children=children,
        )

    async def _empty_message(self, dc: CameraDeviceClient) -> str:
        """Why a folder has nothing in it, in words a user can act on.

        Shared by the camera node and the day node: a day folder that opens
        onto nothing is the same failure as a camera that does, and an
        unexplained empty folder is what this browser is here to stop.
        """
        plan = await dc.async_get_cloud_plan()
        return empty_cloud_message(
            plan, int(time.time() * 1000), dt_util.DEFAULT_TIME_ZONE
        )

    async def _day_empty_message(
        self, dc: CameraDeviceClient, total: int | None, fetched: int
    ) -> str:
        """Why a DAY opened onto nothing. Three different reasons, three answers.

        A day the server says holds events, that we then fetched nothing
        for, is a failed request - not an account problem, and pointing the
        user at their subscription sends them to look at the wrong thing.

        A day we DID fetch events for, that has nothing playable in it, is
        not a failure at all: the events exist and none of them carry
        video. Telling that user to try again is telling them to retry a
        request that worked.

        Anything else falls through to the camera-level explanation.
        """
        if fetched:
            return "No playable recordings for this day."
        if total:
            return (
                f"Could not load this day's recordings - the server "
                f"reports {total}. Try again."
            )
        return await self._empty_message(dc)

    async def _build_days(self, device_id: str) -> BrowseMediaSource:
        """The camera's day folders, newest first, empties dropped."""
        coord = self._camera_coordinator(device_id)
        dc = coord.device_client

        now_ms = int(time.time() * 1000)
        windows = day_windows(now_ms, CLOUD_LOOKBACK_DAYS, dt_util.DEFAULT_TIME_ZONE)
        summaries = await day_summaries(dc, windows)

        if summaries:
            children = [
                BrowseMediaSource(
                    domain=DOMAIN,
                    identifier=f"{device_id}|{SOURCE_CLOUD}|{label}",
                    media_class=MediaClass.DIRECTORY,
                    media_content_type="",
                    # The day's TRUE count, from one request, not the number
                    # this browser is willing to fetch. A bare "200" against a
                    # day of 1517 is the silent cap this plan exists to
                    # remove. None means the count could not be obtained -
                    # say nothing rather than imply zero.
                    title=(f"{label}  ({count})" if count is not None else f"{label}"),
                    can_play=False,
                    can_expand=True,
                )
                for label, _s, _e, count in summaries
            ]
        else:
            # Never a bare empty folder: four different conditions produce no
            # events and the user cannot tell them apart without being told.
            children = [
                BrowseMediaSource(
                    domain=DOMAIN,
                    identifier=f"{device_id}|{SOURCE_CLOUD}|none",
                    media_class=MediaClass.DIRECTORY,
                    media_content_type="",
                    title=await self._empty_message(dc),
                    can_play=False,
                    can_expand=False,
                )
            ]

        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=f"{device_id}|{SOURCE_CLOUD}",
            media_class=MediaClass.DIRECTORY,
            media_content_type="",
            title="Cloud",
            can_play=False,
            can_expand=True,
            can_search=True,
            children_media_class=MediaClass.DIRECTORY,
            children=children,
        )

    async def _build_day(
        self,
        device_id: str,
        day: str,
    ) -> BrowseMediaSource:
        """One day's events, paged out of the ten-per-page cap."""
        coord = self._camera_coordinator(device_id)
        dc = coord.device_client

        now_ms = int(time.time() * 1000)
        window = next(
            (
                w
                for w in day_windows(
                    now_ms, CLOUD_LOOKBACK_DAYS, dt_util.DEFAULT_TIME_ZONE
                )
                if w[0] == day
            ),
            None,
        )
        if window is None:
            raise MediaSourceError(f"Not browsable: {day!r}")

        _label, start_ms, end_ms = window
        events, total = await events_for_window(
            dc, start_ms, end_ms, slots=self._cloud_slots
        )

        children = []
        warm_ids: list[str] = []
        for ev in events:
            if not ev.get("hasVideo"):
                continue
            event_uuid = ev.get("eventUuid")
            if not event_uuid:
                continue
            warm_ids.append(event_uuid)

            children.append(_cloud_clip(device_id, ev))

        # Pre-warm the newest clips so tapping one plays instead of waiting
        # on a cold transcode. Bounded: a 200-event day must not warm 200
        # clips.
        if warm_ids:
            self.hass.async_create_task(async_prewarm_events(device_id, warm_ids[:10]))

        # Before any placeholder is substituted: the placeholder is not an
        # event, and counting it as one is how a day with nothing in it came
        # to title itself "(1)".
        event_count = len(children)
        # Truncation means OUR ceiling stopped the fetch. It does not mean
        # some of what we fetched had no video - filtering is not hiding,
        # and reporting it as a cap fires on days where nothing was capped.
        capped = len(events) >= MAX_EVENTS_PER_DAY

        if not children:
            # Reached when the day's count was unknown so the folder could
            # not be dropped up front - an older library, or a failed count.
            # An empty folder here would be exactly the unexplained blank
            # the camera node avoids.
            children = [
                BrowseMediaSource(
                    domain=DOMAIN,
                    identifier=f"{device_id}|{SOURCE_CLOUD}|none",
                    media_class=MediaClass.DIRECTORY,
                    media_content_type="",
                    title=await self._day_empty_message(dc, total, len(events)),
                    can_play=False,
                    can_expand=False,
                )
            ]

        title = f"{day}  ({event_count})"
        if capped and total is not None:
            # A silent cap reads as "this is everything" when it is not. The
            # server's own total is known, so say exactly how much is hidden
            # rather than hinting that something is.
            title = f"{day}  (newest {event_count} of {total})"
        elif capped:
            # The count could not be obtained, but the ceiling was reached,
            # so there is more and we cannot say how much. Saying nothing
            # here would render a capped list as if it were the whole day.
            title = f"{day}  (newest {event_count}, total unknown)"

        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=f"{device_id}|{SOURCE_CLOUD}|{day}",
            media_class=MediaClass.DIRECTORY,
            media_content_type="",
            title=title,
            can_play=False,
            can_expand=True,
            can_search=True,
            children_media_class=MediaClass.VIDEO,
            children=children,
        )

    def _sd_note(self, device_id: str, text: str) -> BrowseMediaSource:
        """A folder that explains itself instead of opening onto nothing.

        Not expandable and not playable: it is a sentence, and a user who
        opens it to find out more finds another empty folder.
        """
        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=f"{device_id}|{SOURCE_SD}|none",
            media_class=MediaClass.DIRECTORY,
            media_content_type="",
            title=text,
            can_play=False,
            can_expand=False,
        )

    async def _build_sd_days(self, device_id: str) -> BrowseMediaSource:
        """Day folders for what the card holds. Reads the cache, nothing else.

        This must never take a listing. Listing costs a WebRTC session - 15-21 s
        on DTLS, 25-70 s cold on SDES - and wakes the camera, where the cloud
        equivalent is one ~200 ms request. The refresh button and the piggyback
        are the only paths that list; browsing reads what they left.
        """
        coord = self._camera_coordinator(device_id)

        cache = getattr(coord, "sd_cache", None)
        tz = dt_util.DEFAULT_TIME_ZONE
        # Whether there is a card in the slot, if anyone said. Read off status
        # the coordinator already polls - no request, no session, no wake - and
        # left as None on an older library, which is the same "nobody said" the
        # tri-state already means.
        status = getattr(coord.device_client, "status", None)
        card_present = getattr(status, "sd_card_present", None)
        empty = sd_empty_message(
            cache, card_present, getattr(status, "card_recording", None)
        )

        children: list[BrowseMediaSource] = []
        if cache is not None:
            # Records only. The occupancy map names no recording to play (the
            # app marks calendar days with it), so a camera that answers the
            # map but lists nothing gets the note below.
            for label, records in record_days(cache.records, tz):
                children.append(
                    BrowseMediaSource(
                        domain=DOMAIN,
                        identifier=f"{device_id}|{SOURCE_SD}|{label}",
                        media_class=MediaClass.DIRECTORY,
                        media_content_type="",
                        title=f"{label}  ({len(records)})",
                        can_play=False,
                        can_expand=True,
                    )
                )
            if children and not cache.complete:
                # A short list that reads as the whole card is the silent cap
                # this browser exists to remove, so it is said out loud and
                # placed where the days are, not hidden in a log.
                children.append(self._sd_note(device_id, empty))

        if not children:
            children = [self._sd_note(device_id, empty)]

        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=f"{device_id}|{SOURCE_SD}",
            media_class=MediaClass.DIRECTORY,
            media_content_type="",
            title="On device",
            can_play=False,
            can_expand=True,
            can_search=True,
            children_media_class=MediaClass.DIRECTORY,
            children=children,
        )

    async def _build_sd_day(
        self,
        device_id: str,
        day: str,
        hour: str | None = None,
        of_day: tuple[list[Any], dict[str, list[Any]]] | None = None,
    ) -> BrowseMediaSource:
        """One local day of what the card holds. Cache only, no session.

        Recordings of events are listed; those made round the clock, one a
        minute, are in a folder for each hour, which ``hour`` opens. ``of_day``
        is ``_sd_records_of_day``, from a caller that has it already.
        """
        coord = self._camera_coordinator(device_id)

        cache = getattr(coord, "sd_cache", None)
        if cache is None:
            raise MediaSourceError(f"Not browsable: {day!r}")
        tz = dt_util.DEFAULT_TIME_ZONE

        children: list[BrowseMediaSource] = []
        events, hours = of_day or _sd_records_of_day(cache, day)
        if hour is None:
            records = events
            children += [
                BrowseMediaSource(
                    domain=DOMAIN,
                    identifier=f"{device_id}|{SOURCE_SD}|{day}|h{label}",
                    media_class=MediaClass.DIRECTORY,
                    media_content_type="",
                    title=f"Continuous {label}:00  ({len(rows)})",
                    can_play=False,
                    can_expand=True,
                )
                for label, rows in hours.items()
            ]
        else:
            records = hours.get(hour, [])
        if not records and not children:
            raise MediaSourceError(f"Not browsable: {day!r}")
        # Played off the card on the models that have played end to end; the
        # rest stay a reference listing that points at the app.
        playable = cache.answered and sd_playable(coord.device_client)
        for index, record in enumerate(records):
            title = f"Recording - {record_local_time(record, tz).strftime('%H:%M:%S')}"
            if playable:
                key = sd_record_key(record)
                children.append(
                    BrowseMediaSource(
                        domain=DOMAIN,
                        # Keyed by the recording, not its place in the list:
                        # a refresh that finds a new recording shifts every
                        # index.
                        identifier=f"{device_id}/{key}",
                        media_class=MediaClass.VIDEO,
                        media_content_type="video/mp4",
                        title=title,
                        thumbnail=(
                            sign_sd_thumbnail_url(device_id, key)
                            if key in cache.thumbnails
                            else None
                        ),
                        can_play=True,
                        can_expand=False,
                    )
                )
                continue
            children.append(
                BrowseMediaSource(
                    domain=DOMAIN,
                    # Not playable on this model. can_play=False keeps the play
                    # button off, but the media browser still resolves this leaf
                    # when a user taps the row, so the identifier IS resolved:
                    # async_resolve_media routes it to the "open it in the AiDot
                    # app" explanation.
                    identifier=f"{device_id}|{SOURCE_SD}|{day}|{index}",
                    media_class=MediaClass.VIDEO,
                    media_content_type="",
                    title=title,
                    can_play=False,
                    can_expand=False,
                )
            )

        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=f"{device_id}|{SOURCE_SD}|{day}"
            + ("" if hour is None else f"|h{hour}"),
            media_class=MediaClass.DIRECTORY,
            media_content_type="",
            title=day if hour is None else f"{day} {hour}:00",
            can_play=False,
            can_expand=True,
            children_media_class=MediaClass.VIDEO,
            children=children,
        )
