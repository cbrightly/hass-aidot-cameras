"""Finding recordings in the media browser by what names them."""

import asyncio
from datetime import timedelta
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from homeassistant.components.media_player.browse_media import SearchMediaQuery
from homeassistant.components.media_player.const import MediaClass
from homeassistant.components.media_source import MediaSourceError
from homeassistant.util import dt as dt_util
import pytest

from custom_components.aidot import media_search, media_source
from custom_components.aidot.media_source import AidotMediaSource
from custom_components.aidot.sd_recordings import (
    SdCache,
    record_days,
    record_local_time,
)

_TARGET = "custom_components.aidot.media_source."


def _noon(days_ago):
    day = dt_util.now().replace(hour=12, minute=0, second=0, microsecond=0)
    return day - timedelta(days=days_ago)


_CODES = {"Person": "4", "Motion": "1", "Pet": "14"}


class _Cloud:
    """One account's events: merged, newest first, filtered, ten a page."""

    def __init__(self):
        self.events = []
        self.asked = []

    def add(self, name, dev_id, events):
        self.events += [
            {
                "deviceId": dev_id,
                "eventUuid": f"{name}-{desc}-{ago}",
                "eventTime": int(_noon(ago).timestamp() * 1000),
                "eventDesc": desc,
                "eventCodes": [_CODES[desc]],
                "eventDescList": [desc],
                "hasVideo": True,
            }
            for desc, ago in events
        ]

    async def async_get_cloud_recordings(
        self, start, end, *, page, page_size, device_ids, event_codes
    ):
        self.asked.append(
            SimpleNamespace(
                start=start, end=end, page=page, ids=device_ids, codes=event_codes
            )
        )
        found = [
            e
            for e in self.events
            if start <= e["eventTime"] < end
            and e["deviceId"] in device_ids
            and (not event_codes or set(event_codes) & set(e["eventCodes"]))
        ]
        found.sort(key=lambda e: e["eventTime"], reverse=True)
        return found[(page - 1) * page_size : page * page_size]


def _camera(cloud, name, dev_id, account="a"):
    client = SimpleNamespace(
        info=SimpleNamespace(name=name),
        status=SimpleNamespace(),
        device_id=dev_id,
        async_get_cloud_recordings=lambda *a, **k: cloud.async_get_cloud_recordings(
            *a, **k
        ),
    )
    return SimpleNamespace(
        device_client=client,
        sd_cache=None,
        config_entry=SimpleNamespace(entry_id=account),
    )


@pytest.fixture(autouse=True)
def late_in_the_day(monkeypatch):
    """Noon today is an event's time, and nothing is asked for past now."""
    evening = dt_util.now().replace(hour=20, minute=0, second=0)
    monkeypatch.setattr(dt_util, "now", lambda time_zone=None: evening)


@pytest.fixture
def cloud():
    held = _Cloud()
    held.add("Front Door", "d1", [("Person", 0), ("Motion", 0), ("Person", 1)])
    held.add("Garden", "d2", [("Person", 0), ("Pet", 2)])
    return held


@pytest.fixture
def search(hass, cloud, late_in_the_day):
    coords = {
        "d1": _camera(cloud, "Front Door", "d1"),
        "d2": _camera(cloud, "Garden", "d2"),
    }

    async def _search(text, where=None, **query):
        source = AidotMediaSource(hass)
        with (
            patch(_TARGET + "get_camera_coordinators", return_value=coords),
            patch(_TARGET + "async_prewarm_events") as prewarm,
        ):
            answer = await source.async_search_media(
                SimpleNamespace(identifier=where),
                SearchMediaQuery(search_query=text, **query),
            )
        # A search converts no clips.
        prewarm.assert_not_called()
        return [r.identifier.split("/")[1].split("@")[0] for r in answer.result]

    _search.coords = coords
    return _search


async def test_every_word_has_to_fit_and_the_newest_come_first(search):
    found = await search("person")
    assert sorted(found[:2]) == ["Front Door-Person-0", "Garden-Person-0"]
    assert found[2:] == ["Front Door-Person-1"]
    assert await search("PERSON front") == [
        "Front Door-Person-0",
        "Front Door-Person-1",
    ]
    assert await search("person cellar") == []
    assert await search("  ") == []


async def test_a_day_is_named_by_date_or_word_and_only_it_is_asked_for(search, cloud):
    day = _noon(1).date()
    for word in ("yesterday", day.isoformat(), day.strftime("%A")):
        cloud.asked.clear()
        assert await search(f"person {word}") == ["Front Door-Person-1"]
        (asked,) = cloud.asked
        assert dt_util.as_local(dt_util.utc_from_timestamp(asked.start / 1000)) == (
            _noon(1).replace(hour=0)
        )
        assert asked.end - asked.start == 86_400_000
    assert await search("today motion 12:00") == ["Front Door-Motion-0"]


@pytest.mark.parametrize(
    "text, ids, codes",
    [
        ("person", ["d1", "d2"], ["4"]),
        ("pet today", ["d1", "d2"], ["14", "25"]),
        ("garden", ["d2"], None),
        ("person front", ["d1"], ["4"]),
        ("alarm", ["d1", "d2"], None),
        ("nowhere", ["d1", "d2"], None),
        ("today", ["d1", "d2"], None),
    ],
)
async def test_the_cloud_is_asked_once_and_only_for_what_fits(
    search, cloud, text, ids, codes
):
    """It was asked for each camera and day apart, for up to 20 s."""
    await search(text)
    assert [(a.ids, a.codes, a.page) for a in cloud.asked] == [(ids, codes, 1)]


async def test_a_camera_named_like_a_kind_is_still_found(search, cloud):
    search.coords["d2"].device_client.info.name = "Pet House"
    assert sorted(await search("pet")) == ["Garden-Person-0", "Garden-Pet-2"]
    assert cloud.asked[-1].codes is None


async def test_a_person_who_is_titled_as_something_else_is_found(search, cloud):
    """A person who also tripped a linkage: codes 10 and 4, titled as the first."""
    event = cloud.events[0]
    event.update(
        eventDesc="Sensor trigger alarm",
        eventCodes=["10", "4"],
        eventDescList=["Linkage Event", "Person"],
    )
    assert "Front Door-Person-0" in await search("person")


async def test_a_search_stays_below_the_folder_it_starts_in(search):
    today = _noon(0).date().isoformat()
    assert len(await search("person", "d1")) == 2
    assert await search("person", "d2|cloud") == ["Garden-Person-0"]
    assert await search("person", f"d1|cloud|{today}") == ["Front Door-Person-0"]
    assert await search("person", "d1|sd") == []
    with pytest.raises(MediaSourceError):
        await search("person", "gone")


async def test_only_videos_are_found(search):
    assert await search("person", media_filter_classes=[MediaClass.MUSIC]) == []
    assert await search("person", media_filter_classes=[MediaClass.VIDEO])


async def test_each_account_is_asked_for_its_own_cameras(search, cloud):
    other = _Cloud()
    other.add("Barn", "d3", [("Person", 0)])
    search.coords["d3"] = _camera(other, "Barn", "d3", account="b")
    assert "Barn-Person-0" in await search("person")
    assert (cloud.asked[0].ids, other.asked[0].ids) == (["d1", "d2"], ["d3"])
    # One that cannot be read does not lose the other's.
    cloud.async_get_cloud_recordings = AsyncMock(side_effect=OSError)
    assert await search("person") == ["Barn-Person-0"]


async def test_the_card_is_searched_in_the_list_that_was_fetched(search):
    from aidot_cameras.camera.sd_events import SdEvent

    at = dt_util.as_utc(_noon(0))
    record = SdEvent(*at.timetuple()[:6], 0, 1, 0)
    search.coords["d1"].sd_cache = SdCache(records=[record], fetched_at=time.time())
    with patch(_TARGET + "sd_playable", return_value=True):
        assert len(await search("recording today", "d1")) == 1


async def test_a_day_of_the_card_is_sorted_out_once(search, monkeypatch):
    """Each hour of round-the-clock recordings went through the whole list again:
    0.8 s in which Home Assistant did nothing else, with 5 cameras of 2,100."""
    from aidot_cameras.camera.sd_events import SdEvent

    noon = _noon(1)
    stamps = [
        dt_util.as_utc(noon.replace(hour=h, minute=m)).timetuple()[:6]
        for h in range(24)
        for m in (5, 35)
    ]
    records = [SdEvent(*at, 0, 1, i, continuous=True) for i, at in enumerate(stamps)]
    event = SdEvent(*dt_util.as_utc(noon).timetuple()[:6], 0, 1, 99)
    search.coords["d1"].sd_cache = SdCache(
        records=[*records, event], fetched_at=time.time()
    )
    days, times = Mock(wraps=record_days), Mock(wraps=record_local_time)
    monkeypatch.setattr(media_source, "record_days", days)
    monkeypatch.setattr(media_source, "record_local_time", times)
    with patch(_TARGET + "sd_playable", return_value=True):
        found = await search("recording yesterday", "d1|sd")
    assert len(found) == len(set(found)) == 49
    assert days.call_count == 1
    # To find its hour, and for its title.
    assert times.call_count <= 2 * 49


async def test_a_search_shows_a_bounded_number(search, monkeypatch):
    monkeypatch.setattr(media_search, "MAX_RESULTS", 1)
    assert len(await search("person")) == 1


async def test_a_time_is_its_start_and_not_its_minutes(search, cloud):
    """`07:` found 11:07 too, before 07:59."""
    first = cloud.events[3]
    first["eventTime"] += (5 * 60 + 12) * 1000  # 12:05:12
    assert await search("today person 12:") != []
    assert await search("today garden 12:05") == ["Garden-Person-0"]
    assert await search("today person 05:") == []
    assert await search("today person 5:") == []


@pytest.mark.parametrize(
    "word, clock, fits",
    [("07:", "07:59:01", True), ("7:", "07:59:01", True), ("7:5", "07:59:01", True)]
    + [("07:", "11:07:30", False), ("7:", "17:07:07", False), ("17:", "17:00:00", True)]
    + [("1:", "11:00:00", False), ("camera", "07:59:01", True)],
)
def test_which_times_a_word_names(word, clock, fits):
    assert media_search._fits(word, clock, "camera - 07:59:01") is fits


async def test_what_was_read_before_time_ran_out_is_shown(search, cloud, monkeypatch):
    monkeypatch.setattr(media_search, "SEARCH_SECONDS", 0.2)
    cloud.add("Front Door", "d1", [("Person", 3)] * 25)
    read = cloud.async_get_cloud_recordings

    async def _later_pages_hang(start, end, *, page, **query):
        if page > 1:
            await asyncio.Event().wait()
        return await read(start, end, page=page, **query)

    cloud.async_get_cloud_recordings = _later_pages_hang
    assert len(await search("person front")) == 10


async def test_card_and_cloud_are_shown_in_one_order(search):
    from aidot_cameras.camera.sd_events import SdEvent

    records = [
        SdEvent(*dt_util.as_utc(_noon(ago)).timetuple()[:6], 0, 1, ago)
        for ago in (1, 3)
    ]
    search.coords["d1"].sd_cache = SdCache(records=records, fetched_at=time.time())
    with patch(_TARGET + "sd_playable", return_value=True):
        found = await search("front")
    days = [f[-1] if "Front" in f else "card" for f in found]
    assert days[:2] == ["0", "0"] and sorted(days[2:4]) == ["1", "card"]
    assert days[4:] == ["card"]


async def test_a_word_that_names_nothing_does_not_read_the_whole_week(search, cloud):
    """It took all the 20 s and 300 requests to find nothing."""
    cloud.add("Front Door", "d1", [("Person", 3)] * 1000)
    assert await search("persom") == []
    assert len(cloud.asked) < 30
    # Only a card has these.
    cloud.asked.clear()
    assert await search("recording") == []
    assert len(cloud.asked) < 30
    # An event titled with a word that is not known here is still found.
    cloud.events[0]["eventDesc"] = "Bear"
    assert await search("bear") == ["Front Door-Person-0"]


async def test_a_card_is_not_gone_through_for_what_it_cannot_hold(search, monkeypatch):
    read = AsyncMock(return_value=[])
    monkeypatch.setattr(AidotMediaSource, "async_card_recordings_of_day", read)
    await search("person")
    read.assert_not_called()
    await search("garden yesterday")
    assert [c.args for c in read.call_args_list] == [
        ("d2", _noon(1).date().isoformat())
    ]
    read.reset_mock()
    await search("recording today 07:")
    assert read.call_count == 2


async def test_a_time_asks_for_that_part_of_each_day_only(search, cloud):
    found = await search("12:")
    assert found == await search("12:0") and len(found) == 5
    asked = cloud.asked[: len(cloud.asked) // 2]
    assert len(asked) == media_search.CLOUD_LOOKBACK_DAYS
    for n, one in enumerate(asked):
        start = _noon(n)
        assert one.start == start.timestamp() * 1000
        assert one.end == (start + timedelta(hours=1)).timestamp() * 1000


async def test_a_time_still_to_come_today_is_not_asked_for(search, cloud):
    assert await search("today 21:") == []
    assert cloud.asked == []


@pytest.mark.parametrize(
    ("text", "first", "last"),
    [
        ("07:", "07:00:00", "07:59:59"),
        ("7:3", "07:30:00", "07:39:59"),
        ("17:05", "17:05:00", "17:05:59"),
        ("17:05:", "17:05:00", "17:05:59"),
        ("17:05:1", "17:05:10", "17:05:19"),
        ("17:05:12", "17:05:12", "17:05:12"),
        ("17: 17:05", "17:05:00", "17:05:59"),
        ("person", "00:00:00", "23:59:59"),
    ],
)
def test_the_part_of_a_day_that_times_name(text, first, last):
    span = media_search._between(text.split())
    assert [t.isoformat() for t in span] == [first, last]


@pytest.mark.parametrize("text", ["25:", "07:9", "07::", "07: 08:", "07:30:155"])
async def test_a_time_there_is_none_of_finds_nothing(search, cloud, text):
    assert await search(text) == []
    assert cloud.asked == []


async def test_an_hour_the_clocks_go_through_twice_is_searched_whole(hass, cloud):
    from datetime import date, time as dt_time
    from zoneinfo import ZoneInfo

    zone = ZoneInfo("America/New_York")
    source = AidotMediaSource(hass)
    coords = {"d1": _camera(cloud, "Front Door", "d1")}
    with (
        patch.object(dt_util, "DEFAULT_TIME_ZONE", zone),
        patch(_TARGET + "get_camera_coordinators", return_value=coords),
    ):
        for day, hours in ((date(2026, 11, 1), 2), (date(2026, 11, 2), 1)):
            span = dt_time(1, 0, 0), dt_time(1, 59, 59)
            assert [
                e async for e in source.async_cloud_clips(["d1"], day, day, None, span)
            ] == []
            assert cloud.asked[-1].end - cloud.asked[-1].start == hours * 3_600_000
