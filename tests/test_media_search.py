"""Finding recordings in the media browser by what names them."""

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


class _Client:
    def __init__(self, name, events):
        self.info = SimpleNamespace(name=name)
        self.status = SimpleNamespace()
        self.device_id = name
        self.windows = 0
        self._events = [
            {
                "eventUuid": f"{name}-{desc}-{ago}",
                "eventTime": int(_noon(ago).timestamp() * 1000),
                "eventDesc": desc,
                "hasVideo": True,
            }
            for desc, ago in events
        ]
        self.async_get_cloud_plan = AsyncMock(return_value=None)

    async def async_count_cloud_recordings(self, start, end):
        return sum(start <= e["eventTime"] < end for e in self._events)

    async def async_get_cloud_recordings(self, start, end, *, page=1, page_size=10):
        self.windows += page == 1
        found = [e for e in self._events if start <= e["eventTime"] < end]
        return found[(page - 1) * page_size : page * page_size]


@pytest.fixture
def clients():
    return {
        "d1": _Client("Front Door", [("Person", 0), ("Motion", 0), ("Person", 1)]),
        "d2": _Client("Garden", [("Person", 0), ("Pet", 2)]),
    }


@pytest.fixture
def search(hass, clients):
    coords = {
        dev: SimpleNamespace(device_client=c, sd_cache=None)
        for dev, c in clients.items()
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


async def test_a_day_is_named_by_date_or_word_and_only_it_is_asked_for(search, clients):
    day = _noon(1).date()
    for word in ("yesterday", day.isoformat(), day.strftime("%A")):
        clients["d1"].windows = 0
        assert await search(f"person {word}") == ["Front Door-Person-1"]
        assert clients["d1"].windows == 1
    assert await search("today motion 12:00") == ["Front Door-Motion-0"]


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


async def test_a_camera_that_cannot_be_read_does_not_lose_the_others(search, clients):
    clients["d1"].async_get_cloud_recordings = AsyncMock(side_effect=OSError)
    clients["d1"].async_get_cloud_plan = AsyncMock(side_effect=OSError)
    assert await search("person") == ["Garden-Person-0"]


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


async def test_a_time_is_its_start_and_not_its_minutes(search, clients):
    """`07:` found 11:07 too, before 07:59."""
    first = clients["d2"]._events[0]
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
