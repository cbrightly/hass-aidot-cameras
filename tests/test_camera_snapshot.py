"""The camera's still image and its stream-status attribute.

A live JPEG wins while a session runs; otherwise the cloud's newest
thumbnail, fetched at most every five minutes and kept when a fetch fails so
the card never goes blank. The stream status is pushed as a state attribute,
and an error in it expires on its own.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.aidot import camera as camera_mod

from .test_camera import _make_camera

URL = "https://cdn.example.invalid/thumb.jpg"


class _Response:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self._body = body

    async def read(self) -> bytes:
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc) -> None:
        return None


class _Session:
    """The client session the camera downloads a thumbnail with."""

    def __init__(self, status: int = 200, body: bytes = b"jpeg", error=None) -> None:
        self.status = status
        self.body = body
        self.error = error
        self.urls: list[str] = []

    def get(self, url, timeout=None):
        self.urls.append(url)
        if self.error is not None:
            raise self.error
        return _Response(self.status, self.body)


def _cam(url: str | None = URL, session: _Session | None = None):
    cam = _make_camera()
    dc = cam.coordinator.device_client
    dc.latest_jpeg = None
    dc.async_get_latest_thumbnail = AsyncMock(return_value=url)
    cam.async_write_ha_state = MagicMock()
    return cam, session or _Session()


class _Clock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    c = _Clock()
    with patch.object(camera_mod.time, "monotonic", c):
        yield c


async def test_a_live_frame_wins_over_the_cloud_thumbnail(clock):
    cam, session = _cam()
    cam.coordinator.device_client.latest_jpeg = b"live-frame"
    with patch.object(camera_mod, "async_get_clientsession", return_value=session):
        assert await cam.async_camera_image() == b"live-frame"
    assert session.urls == []
    cam.coordinator.device_client.async_get_latest_thumbnail.assert_not_awaited()


async def test_the_thumbnail_is_fetched_then_served_from_cache_for_five_minutes(
    clock,
):
    cam, session = _cam()
    with patch.object(camera_mod, "async_get_clientsession", return_value=session):
        assert await cam.async_camera_image() == b"jpeg"
        assert session.urls == [URL]
        clock.now += 299
        session.body = b"newer"
        assert await cam.async_camera_image() == b"jpeg"
        assert session.urls == [URL]  # not asked again inside the window
        clock.now += 2
        assert await cam.async_camera_image() == b"newer"
        assert session.urls == [URL, URL]


async def test_a_failed_download_keeps_the_last_image(clock):
    cam, session = _cam()
    with patch.object(camera_mod, "async_get_clientsession", return_value=session):
        assert await cam.async_camera_image() == b"jpeg"
        clock.now += 301
        session.error = OSError("cdn down")
        assert await cam.async_camera_image() == b"jpeg"


async def test_a_non_200_answer_keeps_the_last_image(clock):
    cam, session = _cam()
    with patch.object(camera_mod, "async_get_clientsession", return_value=session):
        assert await cam.async_camera_image() == b"jpeg"
        clock.now += 301
        session.status = 403  # an expired signed URL, say
        session.body = b"error page"
        assert await cam.async_camera_image() == b"jpeg"


async def test_no_thumbnail_url_answers_the_cached_image_or_nothing(clock):
    cam, session = _cam(url=None)
    with patch.object(camera_mod, "async_get_clientsession", return_value=session):
        assert await cam.async_camera_image() is None
    assert session.urls == []


async def test_a_cloud_error_asking_for_the_thumbnail_is_not_fatal(clock):
    cam, session = _cam()
    cam.coordinator.device_client.async_get_latest_thumbnail = AsyncMock(
        side_effect=RuntimeError("cloud down")
    )
    with patch.object(camera_mod, "async_get_clientsession", return_value=session):
        assert await cam.async_camera_image() is None
    assert session.urls == []


async def test_the_prefetch_caches_the_thumbnail_and_tells_home_assistant(clock):
    cam, session = _cam()
    with patch.object(camera_mod, "async_get_clientsession", return_value=session):
        await cam._prefetch_thumbnail()
        cam.async_write_ha_state.assert_called_once()
        # The prefetched bytes are what the card's first request is served.
        session.body = b"other"
        assert await cam.async_camera_image() == b"jpeg"
    assert session.urls == [URL]


async def test_a_failed_prefetch_leaves_nothing_cached_and_does_not_raise(clock):
    cam, session = _cam(session=_Session(error=OSError("cdn down")))
    with patch.object(camera_mod, "async_get_clientsession", return_value=session):
        await cam._prefetch_thumbnail()
    cam.async_write_ha_state.assert_not_called()
    assert cam._cached_image is None


async def test_a_prefetch_with_no_thumbnail_downloads_nothing(clock):
    cam, session = _cam(url=None)
    with patch.object(camera_mod, "async_get_clientsession", return_value=session):
        await cam._prefetch_thumbnail()
    assert session.urls == []
    cam.async_write_ha_state.assert_not_called()


# --------------------------------------------------------------------------- #
# The stream_status attribute
# --------------------------------------------------------------------------- #


def test_no_status_means_no_attribute(clock):
    cam, _ = _cam()
    assert cam.extra_state_attributes is None


def test_a_progress_status_is_pushed_and_stays_until_cleared(clock):
    cam, _ = _cam()
    cam._set_stream_status("Buffering...")
    cam.async_write_ha_state.assert_called_once()
    clock.now += 3600
    assert cam.extra_state_attributes == {"stream_status": "Buffering..."}
    cam._set_stream_status(None)
    assert cam.extra_state_attributes is None


def test_an_error_status_expires_after_its_ttl(clock):
    cam, _ = _cam()
    cam._set_stream_status("Stream failed", error=True)
    clock.now += cam._STATUS_ERROR_TTL - 1
    assert cam.extra_state_attributes == {"stream_status": "Stream failed"}
    clock.now += 2
    assert cam.extra_state_attributes is None
    assert cam._stream_status is None


def test_a_status_set_before_the_entity_is_added_is_kept(clock):
    # Writing state needs the entity added; the status is held regardless.
    cam, _ = _cam()
    cam.async_write_ha_state = MagicMock(side_effect=RuntimeError("not added"))
    cam._set_stream_status("Negotiating...")
    assert cam.extra_state_attributes == {"stream_status": "Negotiating..."}
