"""The endpoint go2rtc delivers a viewer's microphone to (talk_endpoint).

go2rtc speaks to it as it does to a Hikvision camera's two-way audio: a GET
for the channel list, PUTs to close and open the channel, and a last PUT
after which it writes G.711 A-law bytes down the same connection. These tests
make those requests over real loopback sockets; scripts/card_talk_check.py
has a real go2rtc make them.
"""

import asyncio
import struct

import pytest

from custom_components.aidot import talk_endpoint as te


class _Sink:
    def __init__(self) -> None:
        self.pcm = bytearray()
        self.ends = 0

    def feed(self, pcm: bytes) -> None:
        self.pcm += pcm

    def end(self) -> None:
        self.ends += 1


@pytest.fixture
async def listener(socket_enabled):
    sink = _Sink()
    it = te.TalkListener("aidot_x", sink)
    await it.async_start()
    it.sink = sink
    yield it
    await it.async_stop()


async def _request(port: int, method: str, path: str) -> tuple[bytes, bool]:
    """(what came back, whether the far end closed) for one request."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(
        f"{method} {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
        "User-Agent: Go-http-client/1.1\r\nContent-Length: 0\r\n\r\n".encode()
    )
    await writer.drain()
    try:
        data = await asyncio.wait_for(reader.read(-1), 2)
        closed = True
    except TimeoutError:
        data, closed = b"", False
    writer.close()
    return data, closed


async def _until(condition, seconds=2.0):
    for _ in range(int(seconds / 0.01)):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("did not happen")


# --------------------------------------------------------------------------- #
# the codec                                                                    #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("alaw", "sample"),
    [
        (0xD5, 8),  # the quietest positive step: what silence encodes to
        (0x55, -8),
        (0xAA, 32256),  # full scale
        (0x2A, -32256),
        (0x80, 5504),
        (0xFF, 848),
    ],
)
def test_a_law_decodes_to_the_g711_values(alaw, sample):
    assert struct.unpack("<h", te.alaw_to_pcm(bytes([alaw])))[0] == sample


def test_decoding_keeps_order_and_doubles_the_length():
    pcm = te.alaw_to_pcm(bytes([0xD5, 0xAA, 0x2A]))
    assert struct.unpack("<3h", pcm) == (8, 32256, -32256)
    assert te.alaw_to_pcm(b"") == b""


def test_every_byte_has_the_sign_its_top_bit_says():
    for value in range(256):
        (sample,) = struct.unpack("<h", te.alaw_to_pcm(bytes([value])))
        assert (sample > 0) == bool((value ^ 0x55) & 0x80)


# --------------------------------------------------------------------------- #
# the requests go2rtc makes                                                    #
# --------------------------------------------------------------------------- #


async def test_the_source_url_names_the_listener_s_loopback_port(listener):
    assert listener.port > 0
    assert listener.url == f"isapi://127.0.0.1:{listener.port}/"


async def test_the_channel_list_offers_one_a_law_channel(listener):
    """go2rtc reads the codec and the channel id out of this by tag."""
    data, closed = await _request(
        listener.port, "GET", "/ISAPI/System/TwoWayAudio/channels"
    )
    head, body = data.split(b"\r\n\r\n", 1)
    assert head.startswith(b"HTTP/1.1 200 OK")
    assert b"<audioCompressionType>G.711alaw<" in body
    assert b"<id>1<" in body
    assert f"Content-Length: {len(body)}".encode() in head
    assert closed


@pytest.mark.parametrize("action", ["open", "close"])
async def test_open_and_close_are_answered_and_the_connection_closed(listener, action):
    """Closed every time: go2rtc must dial afresh for the audio request, and
    takes the audio connection from that dial."""
    data, closed = await _request(
        listener.port, "PUT", f"/ISAPI/System/TwoWayAudio/channels/1/{action}"
    )
    assert data.startswith(b"HTTP/1.1 200 OK")
    assert b"Connection: close" in data
    assert closed
    assert listener.sink.pcm == b"" and listener.sink.ends == 0


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/"),
        ("GET", "/ISAPI/System/TwoWayAudio/channels/1/audioData"),
        ("PUT", "/ISAPI/System/TwoWayAudio/channels/2/audioData"),
        ("POST", "/ISAPI/System/TwoWayAudio/channels/1/open"),
        ("GET", "/ISAPI/System/deviceInfo"),
    ],
)
async def test_anything_else_is_not_found(listener, method, path):
    data, closed = await _request(listener.port, method, path)
    assert data.startswith(b"HTTP/1.1 404")
    assert closed and listener.sink.pcm == b""


async def test_audio_written_after_the_answer_reaches_the_sink_as_pcm(listener):
    reader, writer = await asyncio.open_connection("127.0.0.1", listener.port)
    writer.write(
        b"PUT /ISAPI/System/TwoWayAudio/channels/1/audioData HTTP/1.1\r\n"
        b"Host: x\r\nContent-Type: application/octet-stream\r\n"
        b"Content-Length: 0\r\n\r\n"
    )
    # Answered at once, with no length: go2rtc waits for these headers
    # before it sends a byte, and must not be given the connection back.
    head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 2)
    assert head.startswith(b"HTTP/1.1 200 OK")
    assert b"Content-Length" not in head and b"Connection: close" in head

    writer.write(bytes([0xD5]) * 160)
    await writer.drain()
    await _until(lambda: len(listener.sink.pcm) == 320)
    writer.write(bytes([0xAA, 0x2A]))
    await writer.drain()
    await _until(lambda: len(listener.sink.pcm) == 324)
    assert struct.unpack("<2h", listener.sink.pcm[-4:]) == (32256, -32256)
    assert listener.sink.ends == 0  # still open

    writer.close()
    await _until(lambda: listener.sink.ends == 1)


async def _open_audio(listener):
    reader, writer = await asyncio.open_connection("127.0.0.1", listener.port)
    writer.write(b"PUT /ISAPI/System/TwoWayAudio/channels/1/audioData HTTP/1.1\r\n\r\n")
    await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 2)
    return reader, writer


async def test_a_second_audio_connection_is_kept_beside_the_first(listener):
    """go2rtc can hold two; closing one for the other sets them fighting."""
    first_reader, first_writer = await _open_audio(listener)
    second_reader, second_writer = await _open_audio(listener)
    # Neither was closed from this end.
    for reader in (first_reader, second_reader):
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(reader.read(1), 0.2)
    # Audio is taken from either.
    second_writer.write(bytes([0xD5]) * 8)
    await second_writer.drain()
    await _until(lambda: len(listener.sink.pcm) == 16)
    first_writer.write(bytes([0xD5]) * 8)
    await first_writer.drain()
    await _until(lambda: len(listener.sink.pcm) == 32)
    first_writer.close()
    second_writer.close()
    await _until(lambda: listener.sink.ends >= 1)


async def test_an_idle_connection_closing_does_not_end_the_talk(listener):
    _, idle_writer = await _open_audio(listener)
    _, talking_writer = await _open_audio(listener)
    talking_writer.write(bytes([0xD5]) * 8)
    await talking_writer.drain()
    await _until(lambda: len(listener.sink.pcm) == 16)
    idle_writer.close()
    await asyncio.sleep(0.1)
    assert listener.sink.ends == 0
    talking_writer.close()
    await _until(lambda: listener.sink.ends == 1)


async def test_clients_that_dial_again_when_closed_do_not_fight(listener):
    """What go2rtc does with a closed audio connection is dial again at once.

    Two such clients, as a stream defined again under a reader leaves, opened
    some 150 connections a second while each new one closed the other's.
    """
    opened = 0
    stop = asyncio.Event()

    async def _client():
        nonlocal opened
        while not stop.is_set():
            reader, writer = await _open_audio(listener)
            opened += 1
            closed = asyncio.create_task(reader.read(1))
            stopped = asyncio.create_task(stop.wait())
            await asyncio.wait({closed, stopped}, return_when=asyncio.FIRST_COMPLETED)
            closed.cancel()
            stopped.cancel()
            writer.close()

    clients = [asyncio.create_task(_client()) for _ in range(2)]
    await asyncio.sleep(0.5)
    stop.set()
    await asyncio.gather(*clients)
    assert opened == 2


async def test_a_connection_that_says_nothing_is_dropped(listener, monkeypatch):
    monkeypatch.setattr(te, "_REQUEST_TIMEOUT_S", 0.2)
    reader, writer = await asyncio.open_connection("127.0.0.1", listener.port)
    assert await asyncio.wait_for(reader.read(), 2) == b""
    writer.close()


@pytest.mark.parametrize("junk", [b"\r\n", b"hello\r\n\r\n", b"GET /x\r\n\r\n"])
async def test_what_is_not_http_is_dropped_without_an_answer(listener, junk):
    reader, writer = await asyncio.open_connection("127.0.0.1", listener.port)
    writer.write(junk)
    await writer.drain()
    assert await asyncio.wait_for(reader.read(), 2) == b""
    writer.close()


async def test_stopping_closes_the_port_and_an_open_audio_connection(socket_enabled):
    sink = _Sink()
    it = te.TalkListener("aidot_x", sink)
    await it.async_start()
    port = it.port
    await it.async_start()  # a second start changes nothing
    assert it.port == port
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(b"PUT /ISAPI/System/TwoWayAudio/channels/1/audioData HTTP/1.1\r\n\r\n")
    await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 2)

    await it.async_stop()
    await it.async_stop()  # and a second stop

    assert await asyncio.wait_for(reader.read(), 2) == b""
    writer.close()
    await _until(lambda: sink.ends == 1)
    with pytest.raises(OSError):
        await asyncio.open_connection("127.0.0.1", port)


def test_the_whole_table_is_the_one_ffmpeg_decodes_with():
    """All 256 values, compared once against ffmpeg's alaw decoder
    (``ffmpeg -f alaw -ar 8000 -i ... -f s16le``) and pinned by its hash."""
    import hashlib

    assert (
        hashlib.sha256(te.alaw_to_pcm(bytes(range(256)))).hexdigest()
        == "e04788d110e58ff8c70c93b8480190d973e3b67876b6119abbaec766cc75c174"
    )
