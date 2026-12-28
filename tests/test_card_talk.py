"""Talking to a camera from Home Assistant's camera card (card_talk).

Home Assistant 2026.12 shows a microphone button on a camera's live view
when the camera declares two-way audio and the "Two-way audio" preview
feature is on. The microphone then reaches this integration through go2rtc
(talk_endpoint) and is played through the camera's speaker over the session
the viewer is watching. With the preview feature off, nothing about a
camera's stream changes.
"""

import asyncio
import logging
import sys
import types
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest
from aidot_cameras.camera.go2rtc import PLACEHOLDER_SOURCE
from homeassistant.components import camera as camera_component
from homeassistant.components.stream import Orientation

from custom_components.aidot import camera as cam_mod
from custom_components.aidot import card_talk as ct
from custom_components.aidot import go2rtc_server as gs
from custom_components.aidot import go2rtc_target as gt

from .go2rtc_double import Go2rtcDouble
from .test_camera import _make_camera

FRAME = 320


class _Capabilities:
    def __init__(self, *, two_way_audio: bool = False) -> None:
        self.two_way_audio = two_way_audio


@pytest.fixture
def two_way(monkeypatch):
    """A Home Assistant with two-way audio, switched on; ``["on"]`` flips it.

    The declaration and the preview feature are 2026.12's, and the suite also
    runs on older releases, so both are supplied here under their real names.
    """
    state = {"on": True}
    monkeypatch.setattr(
        camera_component,
        "CameraEntityCapabilities",
        getattr(camera_component, "CameraEntityCapabilities", _Capabilities),
        raising=False,
    )
    labs = types.ModuleType("homeassistant.components.labs")

    def _enabled(hass, domain, feature):
        return state["on"] and (domain, feature) == ("camera", "two_way_audio")

    labs.async_is_preview_feature_enabled = _enabled
    monkeypatch.setitem(sys.modules, "homeassistant.components.labs", labs)
    return state


def _frames(*values: int) -> bytes:
    return b"".join(bytes([v]) * FRAME for v in values)


class _Speaker:
    """A device client whose speak runs until the talk says it is over."""

    def __init__(self, result=True) -> None:
        self.result = result
        self.calls: list[dict] = []
        self.played: list[bytes] = []
        self.release = asyncio.Event()
        self.provider = None

    async def async_speak(self, provider, **kwargs):
        self.provider = provider
        self.calls.append(kwargs)
        if isinstance(self.result, Exception):
            raise self.result
        if not self.result:
            return False
        await self.release.wait()
        return True


async def _settle():
    for _ in range(5):
        await asyncio.sleep(0)


# --------------------------------------------------------------------------- #
# whether it is in use                                                         #
# --------------------------------------------------------------------------- #


def test_the_names_are_home_assistant_s_own():
    """Where this Home Assistant has them; card_talk spells them itself so it
    loads on one that does not."""
    from homeassistant.components.camera import const

    assert ct._LABS_DOMAIN == camera_component.DOMAIN
    assert ct._LABS_FEATURE == getattr(
        const, "PREVIEW_FEATURE_TWO_WAY_AUDIO", ct._LABS_FEATURE
    )


def test_a_camera_declares_two_way_audio_where_home_assistant_has_it(two_way):
    declared = ct.capabilities()
    assert declared is not None and declared.two_way_audio is True
    if hasattr(cam_mod.Camera, "_attr_camera_entity_capabilities"):
        assert cam_mod.AidotCamera._attr_camera_entity_capabilities.two_way_audio


def test_switched_off_no_button_is_asked_for(two_way, monkeypatch):
    """The button would have nothing behind it."""
    monkeypatch.setenv(ct.ENV, "0")
    assert ct.capabilities() is None


def test_nothing_is_declared_on_an_older_home_assistant(monkeypatch):
    monkeypatch.delattr(camera_component, "CameraEntityCapabilities", raising=False)
    assert ct.capabilities() is None
    assert ct.wanted(MagicMock()) is False


def test_it_is_in_use_only_while_the_preview_feature_is_on(hass, two_way, monkeypatch):
    assert ct.wanted(hass) is True
    two_way["on"] = False
    assert ct.wanted(hass) is False
    two_way["on"] = True
    monkeypatch.setenv(ct.ENV, "0")
    assert ct.wanted(hass) is False


def test_a_home_assistant_without_preview_features_does_not_use_it(
    hass, two_way, monkeypatch
):
    monkeypatch.setitem(sys.modules, "homeassistant.components.labs", None)
    assert ct.wanted(hass) is False


class _Resolved:
    """``Camera.camera_capabilities`` as Home Assistant 2026.12 resolves it:
    our declaration, WebRTC and, while it is one, the preview feature."""

    def __init__(self, *, webrtc=True, preview=None) -> None:
        self.webrtc = webrtc
        self.preview = preview
        self.asked = 0

    @property
    def camera_capabilities(self):
        self.asked += 1
        declared = cam_mod.AidotCamera._attr_camera_entity_capabilities
        allowed = self.preview is None or self.preview["on"]
        return types.SimpleNamespace(
            two_way_audio=declared.two_way_audio and self.webrtc and allowed
        )


@pytest.fixture
def declared(two_way, monkeypatch):
    monkeypatch.setattr(
        cam_mod.AidotCamera,
        "_attr_camera_entity_capabilities",
        ct.capabilities(),
        raising=False,
    )
    return two_way


def test_it_stays_in_use_when_it_is_no_longer_a_preview_feature(hass, declared):
    """Labs says off for a feature it does not know; the button is there."""
    declared["on"] = False
    assert ct.wanted(hass, _Resolved()) is True
    assert ct.wanted(hass, _Resolved(webrtc=False)) is False, "no button on HLS"
    assert ct.wanted(hass) is False


def test_a_preview_feature_switched_off_is_off_for_every_camera(hass, declared):
    declared["on"] = False
    assert ct.wanted(hass, _Resolved(preview=declared)) is False


def test_switched_on_it_counts_before_the_camera_has_webrtc(hass, declared):
    """The first definition of a stream can be made before Home Assistant has
    chosen a provider, and needs the return-audio source then too."""
    camera = _Resolved(webrtc=False, preview=declared)
    assert ct.wanted(hass, camera) is True
    assert camera.asked == 0


def test_the_environment_switch_outranks_the_camera(hass, declared, monkeypatch):
    declared["on"] = False
    monkeypatch.setenv(ct.ENV, "0")
    assert ct.wanted(hass, _Resolved()) is False


def test_a_camera_that_does_not_say_is_not_in_use(hass, declared):
    """Home Assistant before 2026.12 resolves no two-way audio."""
    declared["on"] = False
    older = types.SimpleNamespace(camera_capabilities=types.SimpleNamespace())
    assert ct.wanted(hass, older) is False
    assert ct.wanted(hass, object()) is False


async def test_a_real_camera_entity_can_be_asked(hass, declared, monkeypatch):
    """This Home Assistant's own property, on our entity: it returns, and does
    not come back here. Where it knows two-way audio it says what we declare."""
    cam = _make_camera()
    cam.hass = hass
    cam._webrtc_provider = MagicMock()
    asked = MagicMock(wraps=ct.wanted)
    monkeypatch.setattr(ct, "wanted", asked)
    resolved = cam.camera_capabilities
    asked.assert_not_called()
    declared["on"] = False
    assert ct.wanted(hass, cam) is (getattr(resolved, "two_way_audio", False) is True)


# --------------------------------------------------------------------------- #
# audio in, a talk out                                                         #
# --------------------------------------------------------------------------- #


async def test_audio_starts_a_talk_on_the_camera_s_session(hass, caplog):
    caplog.set_level(logging.INFO)
    speaker = _Speaker()
    talk = ct.CardTalk(hass, "aidot_x", speaker)
    assert not talk.talking

    talk.feed(_frames(1, 2, 3, 4))
    await _settle()

    assert talk.talking
    # A clip's ceiling; one try and a short wait when no session is open,
    # since someone is holding a button.
    assert speaker.calls == [
        {"max_seconds": 300, "open_timeout": ct._OPEN_TIMEOUT_S, "retries": 1}
    ]
    assert [speaker.provider()[0] for _ in range(4)] == [1, 2, 3, 4]
    assert "talk from the card started" in caplog.text

    talk.end()
    assert speaker.provider() is None  # the view closed and nothing is left
    speaker.release.set()
    await _settle()
    assert not talk.talking
    assert "talk from the card ended" in caplog.text


async def test_audio_arrives_in_pieces_and_leaves_in_20_ms_frames(hass):
    speaker = _Speaker()
    talk = ct.CardTalk(hass, "aidot_x", speaker)
    data = _frames(1, 2, 3)
    for i in range(0, len(data), 100):  # nothing like a frame boundary
        talk.feed(data[i : i + 100])
    await _settle()
    got = [speaker.provider() for _ in range(3)]
    assert got == [bytes([1]) * FRAME, bytes([2]) * FRAME, bytes([3]) * FRAME]
    speaker.release.set()


async def test_playing_waits_for_a_little_in_hand_and_again_after_running_dry(hass):
    """The camera is fed on its own clock; with nothing in hand every late
    packet would be a gap in what is said."""
    speaker = _Speaker()
    talk = ct.CardTalk(hass, "aidot_x", speaker)
    talk.feed(_frames(1))
    await _settle()
    assert speaker.provider() == b""  # one frame is not enough yet
    talk.feed(_frames(2, 3))
    assert [speaker.provider()[0] for _ in range(3)] == [1, 2, 3]
    assert speaker.provider() == b""  # ran dry: silence, not an end
    talk.feed(_frames(4))
    assert speaker.provider() == b""  # and waits again
    talk.feed(_frames(5, 6))
    assert speaker.provider()[0] == 4
    speaker.release.set()


async def test_a_backlog_drops_the_oldest_so_speech_does_not_fall_behind(hass):
    speaker = _Speaker()
    talk = ct.CardTalk(hass, "aidot_x", speaker)
    talk.feed(_frames(*range(1, ct._MAX_FRAMES + 11)))
    await _settle()
    assert speaker.provider()[0] == 11  # the first ten are gone
    speaker.release.set()


async def test_the_button_released_ends_the_talk(hass, monkeypatch):
    """The card stops sending and keeps its connection."""
    clock = [100.0]
    monkeypatch.setattr(ct.time, "monotonic", lambda: clock[0])
    speaker = _Speaker()
    talk = ct.CardTalk(hass, "aidot_x", speaker)
    talk.feed(_frames(1, 2, 3, 4))
    await _settle()
    assert speaker.provider()[0] == 1
    clock[0] += ct._QUIET_END_S + 0.1
    assert speaker.provider() is None
    speaker.release.set()
    await _settle()
    assert not talk.talking

    # Pressed again: a new talk.
    speaker.release = asyncio.Event()
    talk.feed(_frames(7, 8, 9))
    await _settle()
    assert talk.talking and len(speaker.calls) == 2
    assert speaker.provider()[0] == 7  # nothing left over from the first
    speaker.release.set()


async def test_a_camera_that_will_not_talk_is_said_once_and_not_hammered(
    hass, monkeypatch, caplog
):
    clock = [100.0]
    monkeypatch.setattr(ct.time, "monotonic", lambda: clock[0])
    speaker = _Speaker(result=False)
    talk = ct.CardTalk(hass, "aidot_x", speaker)

    talk.feed(_frames(1, 2, 3))
    await _settle()
    assert not talk.talking and len(speaker.calls) == 1
    talk.feed(_frames(4))  # still talking into it
    await _settle()
    assert len(speaker.calls) == 1  # not asked again yet

    clock[0] += ct._RETRY_S + 0.1
    talk.feed(_frames(5))
    await _settle()
    assert len(speaker.calls) == 2

    said = [r for r in caplog.records if "could not be played" in r.getMessage()]
    assert [r.levelno for r in said] == [logging.WARNING, logging.DEBUG]


async def test_a_failure_inside_the_library_does_not_escape(hass, caplog):
    speaker = _Speaker(result=RuntimeError("boom"))
    talk = ct.CardTalk(hass, "aidot_x", speaker)
    talk.feed(_frames(1, 2, 3))
    await _settle()
    assert not talk.talking
    assert "talk from the card failed" in caplog.text


async def test_stopping_ends_a_talk_and_closes_the_endpoint(hass, socket_enabled):
    speaker = _Speaker()
    talk = ct.CardTalk(hass, "aidot_x", speaker)
    source = await talk.async_source()
    assert source.startswith("isapi://127.0.0.1:") and source.endswith("/")
    assert await talk.async_source() == source  # the same port every time
    talk.feed(_frames(1, 2, 3))
    await _settle()
    assert talk.talking

    await talk.async_stop()
    await _settle()

    assert not talk.talking
    port = int(source.rsplit(":", 1)[1].rstrip("/"))
    with pytest.raises(OSError):
        await asyncio.open_connection("127.0.0.1", port)


# --------------------------------------------------------------------------- #
# the camera's stream                                                          #
# --------------------------------------------------------------------------- #

_OWN_RTSP = 41002


def _target(client, kind=gt.KIND_MANAGED, *, ha_reads=False):
    """The cameras' go2rtc: this integration's own unless ``kind`` says not."""
    port = _OWN_RTSP if kind == gt.KIND_MANAGED else 8554
    api = "http://127.0.0.1:41001" if kind == gt.KIND_MANAGED else gt.DEFAULT_BASE_URL
    target = gt.Go2rtcTarget(
        api, MagicMock(), "127.0.0.1", port, kind, ha_reads=ha_reads
    )
    return patch.multiple(
        cam_mod,
        resolve_go2rtc_target=AsyncMock(return_value=target),
        _GO2RTC_ENABLED=True,
    ), patch.object(gt, "Go2rtcClient", return_value=client)


@pytest.fixture(autouse=True)
def orientation(monkeypatch):
    """The camera's orientation setting in Home Assistant; none set."""
    prefs = types.SimpleNamespace(orientation=Orientation.NO_TRANSFORM)
    monkeypatch.setattr(
        cam_mod, "get_dynamic_camera_stream_settings", AsyncMock(return_value=prefs)
    )
    return prefs


class _Relay:
    """This integration's own go2rtc beside another one, as camera.py sees it."""

    def __init__(self, *, running=True) -> None:
        self.running = running
        self.go2rtc = Go2rtcDouble("http://127.0.0.1:41001")

    def client(self, timeout=5.0):
        return self.go2rtc

    def rtsp_url(self, name):
        return f"rtsp://127.0.0.1:{_OWN_RTSP}/{name}"


@pytest.fixture
def relay(monkeypatch):
    server = _Relay()
    server.start = AsyncMock(return_value=server)
    monkeypatch.setattr(gs, "async_get_or_start", server.start)
    return server


async def test_with_the_feature_off_the_stream_is_defined_as_it_always_was():
    cam = _make_camera(is_sdes=True)
    client = Go2rtcDouble()
    a, b = _target(client)
    with a, b:
        url = await cam._publish_to_go2rtc()
    assert url == f"rtsp://127.0.0.1:{_OWN_RTSP}/" + cam._go2rtc_name
    assert client.ensure_stream.await_args == call(cam._go2rtc_name, PLACEHOLDER_SOURCE)
    assert cam._card_talk is None  # no endpoint was opened
    assert await cam._with_return_audio(url) == url


async def test_switched_on_the_stream_gets_the_return_audio_source_after_its_media(
    two_way, socket_enabled
):
    cam = _make_camera(is_sdes=True)
    client = Go2rtcDouble()
    a, b = _target(client)
    try:
        with a, b:
            url = await cam._publish_to_go2rtc()
        source = await cam._card_talk.async_source()
        assert client.ensure_stream.await_args == call(
            cam._go2rtc_name, PLACEHOLDER_SOURCE, source
        )
        client.remove_stream.assert_not_awaited()
        # What Home Assistant's go2rtc is handed asks for the return channel...
        assert await cam._with_return_audio(url) == url + "?backchannel=1"
        # ...until the feature is switched off again.
        two_way["on"] = False
        assert await cam._with_return_audio(url) == url
    finally:
        await cam.async_will_remove_from_hass()
    assert cam._card_talk is None and cam._card_talk_rtsp is None


async def test_a_pulled_camera_keeps_its_serve_first(two_way, socket_enabled):
    cam = _make_camera(is_sdes=False)
    client = Go2rtcDouble()
    a, b = _target(client)
    try:
        with a, b:
            await cam._publish_to_go2rtc("http://127.0.0.1:18700/x.ts")
        source = await cam._card_talk.async_source()
        assert client.ensure_stream.await_args == call(
            cam._go2rtc_name, "http://127.0.0.1:18700/x.ts", source
        )
    finally:
        await cam.async_will_remove_from_hass()


async def test_a_recreated_definition_is_removed_before_it_is_made(
    two_way, socket_enabled
):
    cam = _make_camera(is_sdes=True)
    client = Go2rtcDouble()
    order = MagicMock()
    order.attach_mock(client.remove_stream, "remove")
    order.attach_mock(client.ensure_stream, "put")
    a, b = _target(client)
    try:
        with a, b, patch.object(cam_mod, "_sprop_is_unstable", return_value=True):
            await cam._publish_to_go2rtc()
        assert [c[0] for c in order.mock_calls] == ["remove", "put"]
    finally:
        await cam.async_will_remove_from_hass()


@pytest.mark.parametrize(
    ("put", "present", "asks"),
    [(True, True, True), (False, True, False), (False, False, False)],
)
async def test_the_view_asks_for_the_return_channel_only_if_go2rtc_took_the_source(
    two_way, socket_enabled, put, present, asks
):
    """A rejected PUT with the stream still there keeps the definition go2rtc
    had, and that one may be from before the feature was switched on: it has
    no source to take the audio. With the stream gone there is nothing to
    ask of at all."""
    cam = _make_camera(is_sdes=True)
    client = Go2rtcDouble()
    client.ensure_stream.return_value = put
    client.list_streams.return_value = {cam._go2rtc_name: {}} if present else {}
    a, b = _target(client)
    try:
        with a, b:
            url = await cam._publish_to_go2rtc()
        assert (url is not None) is present
        assert (cam._card_talk_rtsp is not None) is asks
        if url is not None:
            assert (await cam._with_return_audio(url) != url) is asks
    finally:
        await cam.async_will_remove_from_hass()


@pytest.mark.parametrize(
    "url",
    [None, "http://127.0.0.1:18700/x.ts", "rtsp://127.0.0.1:8554/x?video&audio=aac"],
)
async def test_only_a_plain_go2rtc_url_is_given_the_return_channel(two_way, url):
    cam = _make_camera()
    cam._card_talk_rtsp = "rtsp://127.0.0.1:8554/x"
    assert await cam._with_return_audio(url) == url


async def test_a_camera_with_an_orientation_set_is_not_given_the_return_channel(
    two_way, orientation
):
    """Home Assistant's go2rtc reads such a camera through ffmpeg, to turn the
    picture. Nothing travels back through that, and ffmpeg would be handed a
    track that carries nothing."""
    cam = _make_camera()
    cam.entity_id = "camera.x"
    plain = "rtsp://127.0.0.1:8554/x"
    cam._card_talk_rtsp = plain
    assert await cam._with_return_audio(plain) == plain + "?backchannel=1"
    cam_mod.get_dynamic_camera_stream_settings.assert_awaited_with(cam.hass, "camera.x")
    orientation.orientation = Orientation.ROTATE_180
    assert await cam._with_return_audio(plain) == plain


async def test_the_hls_path_is_never_given_the_return_channel(two_way):
    """Its readers are not go2rtc: they would be offered a track that
    carries nothing."""
    cam = _make_camera(is_sdes=True)
    plain = "rtsp://127.0.0.1:8554/" + cam._go2rtc_name
    cam._card_talk_rtsp = plain
    with (
        patch.object(cam, "_resolve_stream_source", AsyncMock(return_value=plain)),
        patch.object(cam, "_hls_ts_url", return_value=None),
        patch.object(cam_mod, "_hls_audio_enabled", return_value=False),
    ):
        assert await cam.stream_source() == plain + "?backchannel=1"
        token = cam_mod._STREAM_SOURCE_HLS.set(True)
        try:
            assert await cam.stream_source() == plain
        finally:
            cam_mod._STREAM_SOURCE_HLS.reset(token)


async def test_an_endpoint_that_cannot_open_leaves_the_stream_as_it_was(
    two_way, caplog
):
    cam = _make_camera(is_sdes=True)
    client = Go2rtcDouble()
    a, b = _target(client)
    with (
        a,
        b,
        patch.object(ct.CardTalk, "async_source", AsyncMock(side_effect=OSError("no"))),
    ):
        url = await cam._publish_to_go2rtc()
    assert client.ensure_stream.await_args == call(cam._go2rtc_name, PLACEHOLDER_SOURCE)
    assert await cam._with_return_audio(url) == url
    assert "could not open the endpoint" in caplog.text


# --------------------------------------------------------------------------- #
# beside a go2rtc other machines can reach                                     #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("kind", [gt.KIND_ADDON, gt.KIND_EXPLICIT])
async def test_a_reachable_go2rtc_is_never_given_the_source_that_takes_a_microphone(
    two_way, socket_enabled, relay, kind
):
    """Whoever can open a stream that has it can speak through the camera, and
    an add-on's go2rtc usually answers the whole network with no password.
    The source goes on this integration's own server instead, on a stream
    that reads the camera from the other one."""
    cam = _make_camera(is_sdes=True)
    name = cam._go2rtc_name
    client = Go2rtcDouble()
    a, b = _target(client, kind)
    try:
        with a, b:
            url = await cam._publish_to_go2rtc()
            source = await cam._card_talk.async_source()
            # The cameras' go2rtc has the definition it always had.
            assert client.ensure_stream.await_args == call(name, PLACEHOLDER_SOURCE)
            assert url == f"rtsp://127.0.0.1:8554/{name}"
            # This integration's own: the camera as the other serves it, then
            # the source that takes the audio.
            assert relay.go2rtc.ensure_stream.await_args_list == [
                call(name, url, extra_sources=(source,))
            ]
            # Home Assistant's go2rtc is sent there for a view that can talk.
            there = f"rtsp://127.0.0.1:{_OWN_RTSP}/{name}"
            assert await cam._with_return_audio(url) == there + "?backchannel=1"
            two_way["on"] = False
            assert await cam._with_return_audio(url) == url
            two_way["on"] = True

            # The next view finds it defined and leaves it: a definition
            # replaced under a reader leaves that reader on the old one.
            relay.go2rtc.list_streams.return_value = {name: {}}
            await cam._publish_to_go2rtc()
            assert relay.go2rtc.ensure_stream.await_count == 1
            # A server that lost it (it was restarted) is given it again.
            relay.go2rtc.list_streams.return_value = {}
            await cam._publish_to_go2rtc()
            assert relay.go2rtc.ensure_stream.await_count == 2

            # Removed with the camera's stream, and before it.
            order = MagicMock()
            order.attach_mock(relay.go2rtc.remove_stream, "relay")
            order.attach_mock(client.remove_stream, "target")
            await cam._unpublish_from_go2rtc()
            assert order.mock_calls == [call.relay(name), call.target(name)]
            assert cam._talk_relay is None
    finally:
        await cam.async_will_remove_from_hass()


@pytest.mark.parametrize("why", ["no program", "not running", "refused"])
async def test_with_no_relay_the_view_has_no_return_channel(
    two_way, socket_enabled, relay, monkeypatch, why
):
    """Home Assistant Core has no go2rtc program to run one from, and
    AIDOT_GO2RTC_MANAGED=0 says not to (both are go2rtc_server answering
    None). The stream is as it always was and the button does nothing; the
    source still never goes on the other one."""
    if why == "no program":
        relay.start.return_value = None
    elif why == "not running":
        relay.running = False
    else:
        relay.go2rtc.ensure_stream.return_value = False
    cam = _make_camera(is_sdes=True)
    client = Go2rtcDouble()
    a, b = _target(client, gt.KIND_ADDON)
    try:
        with a, b:
            url = await cam._publish_to_go2rtc()
        assert client.ensure_stream.await_args == call(
            cam._go2rtc_name, PLACEHOLDER_SOURCE
        )
        assert url is not None and await cam._with_return_audio(url) == url
        assert cam._talk_relay is None
    finally:
        await cam.async_will_remove_from_hass()


async def test_a_go2rtc_home_assistant_reads_gets_no_return_channel_at_all(
    two_way, relay
):
    """The view is then made by Home Assistant on that server, which other
    machines can reach; and nothing may be added to what it reads there."""
    cam = _make_camera(is_sdes=False)
    client = Go2rtcDouble()
    a, b = _target(client, gt.KIND_ADDON, ha_reads=True)
    with a, b:
        url = await cam._publish_to_go2rtc("http://127.0.0.1:18700/x.ts")
    assert client.ensure_stream.await_args == call(
        cam._go2rtc_name, "http://127.0.0.1:18700/x.ts"
    )
    assert cam._card_talk is None  # no endpoint was opened
    relay.start.assert_not_awaited()
    assert await cam._with_return_audio(url) == url


# --------------------------------------------------------------------------- #
# a talk nothing is playing                                                    #
# --------------------------------------------------------------------------- #


async def test_a_talk_that_is_no_longer_played_is_ended_so_the_next_can_start(
    hass, monkeypatch, caplog
):
    """The session carrying a talk can go away under it (released, or taken
    by a clip), and nothing then asks for its frames. The talk held its place
    until its time limit, and the button did nothing for up to five minutes."""
    caplog.set_level(logging.INFO)
    clock = [100.0]
    monkeypatch.setattr(ct.time, "monotonic", lambda: clock[0])
    speaker = _Speaker()
    talk = ct.CardTalk(hass, "aidot_x", speaker)
    talk.feed(_frames(1, 2, 3))
    await _settle()
    assert speaker.provider()[0] == 1  # being played

    # Still spoken into, and nobody has taken a frame for a while.
    clock[0] += ct._STALLED_S - 0.5
    talk.feed(_frames(4))
    assert talk.talking and "no longer being played" not in caplog.text
    clock[0] += 1.0
    talk.feed(_frames(5))
    await _settle()
    assert not talk.talking
    assert "no longer being played" in caplog.text

    # What is said next starts another talk.
    talk.feed(_frames(6, 7, 8))
    await _settle()
    assert talk.talking and len(speaker.calls) == 2
    speaker.release.set()


async def test_a_talk_still_opening_its_session_is_not_taken_for_stalled(
    hass, monkeypatch
):
    """Nothing asks for a frame until the camera's session is up, which can
    take longer than the stall time. That is waited for."""
    clock = [100.0]
    monkeypatch.setattr(ct.time, "monotonic", lambda: clock[0])
    speaker = _Speaker()
    talk = ct.CardTalk(hass, "aidot_x", speaker)
    talk.feed(_frames(1, 2, 3))
    await _settle()
    clock[0] += ct._STALLED_S * 3
    talk.feed(_frames(4))
    await _settle()
    assert talk.talking and len(speaker.calls) == 1
    speaker.release.set()
