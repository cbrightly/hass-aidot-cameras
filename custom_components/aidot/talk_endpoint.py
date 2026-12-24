"""Where go2rtc delivers the microphone of someone talking to a camera.

Home Assistant's camera card sends the viewer's microphone to its go2rtc over
WebRTC. That go2rtc reads the camera from this integration's own go2rtc
(the one the cameras publish into, or a relay beside another: camera.py
_talk_relay_url), and passes the microphone back along the same RTSP link. The server at
the far end needs a source that takes audio, and a camera's publisher cannot:
go2rtc gives a return channel only to sources it dials itself.

Of the return-audio sources go2rtc can dial, the simplest is the one it has
for Hikvision cameras (``isapi://host:port/``, pkg/isapi in go2rtc): three
HTTP requests, then the audio as raw G.711 bytes on the last connection. This
module answers those requests, so each camera's stream can list one such
source after its video. go2rtc asks for:

- ``GET  /ISAPI/System/TwoWayAudio/channels``: the channel and its codec,
  each time a consumer joins the stream;
- ``PUT  .../channels/1/close`` then ``.../channels/1/open``: when a consumer
  with a return channel joins;
- ``PUT  .../channels/1/audioData``: answered at once, after which it writes
  A-law bytes to the same connection for as long as that consumer stays.

One listener per camera, on a free loopback port: the URL has no room for a
path, so the port is what names the camera. Every answer closes its
connection, and that matters: go2rtc takes the audio connection from the dial
of that last request, and a request sent down a connection kept from an
earlier one would leave it with none.

go2rtc can hold more than one audio connection to a listener: a stream that
is defined again while a reader with a return channel is attached leaves that
reader, and its connection here, on the old definition. Each is kept until
go2rtc closes it. Closing the older one to make room is what must not be
done: go2rtc answers a closed connection by dialling again, at once, so two
of them would close each other without end (some 150 connections a second,
measured).

Standard library only, so scripts/card_talk_check.py can run it against a
real go2rtc without Home Assistant.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import struct
from typing import Protocol

_LOGGER = logging.getLogger(__name__)

# The go2rtc source kind that reaches this endpoint. go2rtc lists a source it
# has dialed under this name (``format_name``) and without the URL it was given.
SOURCE_FORMAT = "isapi"

_PREFIX = "/ISAPI/System/TwoWayAudio/channels"
_CHANNELS = (
    b'<?xml version="1.0" encoding="UTF-8"?>\n'
    b"<TwoWayAudioChannelList><TwoWayAudioChannel>"
    b"<id>1</id><enabled>true</enabled>"
    b"<audioCompressionType>G.711alaw</audioCompressionType>"
    b"</TwoWayAudioChannel></TwoWayAudioChannelList>\n"
)
#: How long a connection may take to send its request.
_REQUEST_TIMEOUT_S = 5.0
_MAX_HEADER_LINES = 64


def _alaw_to_pcm_table() -> list[bytes]:
    """Each A-law byte as a signed 16-bit little-endian sample (ITU-T G.711).

    The arithmetic of the library's ``aidot_cameras.g711.alaw2linear``, kept
    here so this module needs nothing but the standard library:
    scripts/card_talk_check.py loads it by path, with no library installed.
    """
    table = []
    for value in range(256):
        a = value ^ 0x55
        t = (a & 0x0F) << 4
        seg = (a & 0x70) >> 4
        if seg == 0:
            t += 8
        elif seg == 1:
            t += 0x108
        else:
            t = (t + 0x108) << (seg - 1)
        table.append(struct.pack("<h", t if a & 0x80 else -t))
    return table


_ALAW_TO_PCM = _alaw_to_pcm_table()


def alaw_to_pcm(data: bytes) -> bytes:
    """G.711 A-law bytes as s16le PCM at the same rate (8 kHz, mono)."""
    table = _ALAW_TO_PCM
    return b"".join([table[b] for b in data])


class TalkSink(Protocol):
    """What a listener hands the microphone to. Called in the event loop."""

    def feed(self, pcm: bytes) -> None:
        """8 kHz mono s16le PCM, as it arrives."""

    def end(self) -> None:
        """The connection that carried it has closed."""


class TalkListener:
    """One camera's return-audio endpoint."""

    def __init__(self, name: str, sink: TalkSink) -> None:
        self._name = name
        self._sink = sink
        self._server: asyncio.Server | None = None
        self._audio: set[asyncio.StreamWriter] = set()
        #: The connection the last audio came on.
        self._speaking: asyncio.StreamWriter | None = None
        self.port = 0

    @property
    def url(self) -> str:
        """The go2rtc source for this endpoint."""
        return f"{SOURCE_FORMAT}://127.0.0.1:{self.port}/"

    async def async_start(self) -> None:
        if self._server is not None:
            return
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]

    async def async_stop(self) -> None:
        server, self._server = self._server, None
        if server is None:
            return
        server.close()
        writers, self._audio = self._audio, set()
        for writer in writers:
            writer.close()
        with contextlib.suppress(Exception):
            await server.wait_closed()

    async def _handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            request = await asyncio.wait_for(_read_request(reader), _REQUEST_TIMEOUT_S)
            if request is None:
                return
            method, path = request
            tail = path[len(_PREFIX) :] if path.startswith(_PREFIX) else None
            if method == "GET" and tail in ("", "/"):
                await _answer(writer, 200, _CHANNELS, "application/xml")
            elif method == "PUT" and tail in ("/1/open", "/1/close"):
                await _answer(writer, 200)
            elif method == "PUT" and tail == "/1/audioData":
                await self._take_audio(reader, writer)
            else:
                await _answer(writer, 404)
        except (TimeoutError, ConnectionError, asyncio.IncompleteReadError):
            pass
        except Exception:
            _LOGGER.debug("talk endpoint %s: request failed", self._name, exc_info=True)
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()

    async def _take_audio(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        # No length and "close": the answer has no end, so go2rtc keeps the
        # connection for itself rather than returning it to its pool.
        writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n")
        await writer.drain()
        self._audio.add(writer)
        _LOGGER.debug(
            "talk endpoint %s: audio connection opened (%d open)",
            self._name,
            len(self._audio),
        )
        try:
            while data := await reader.read(4096):
                self._speaking = writer
                self._sink.feed(alaw_to_pcm(data))
        finally:
            self._audio.discard(writer)
            _LOGGER.debug(
                "talk endpoint %s: audio connection closed (%d open)",
                self._name,
                len(self._audio),
            )
            # The talk has ended if this was the connection carrying it, or
            # the last one. An idle one beside it closes unannounced.
            if self._speaking is writer or not self._audio:
                self._speaking = None
                self._sink.end()


async def _read_request(reader: asyncio.StreamReader) -> tuple[str, str] | None:
    """(method, path) of one HTTP request, its headers read and dropped."""
    line = await reader.readline()
    parts = line.decode("latin-1").split()
    if len(parts) != 3 or not parts[2].startswith("HTTP/1."):
        return None
    for _ in range(_MAX_HEADER_LINES):
        header = await reader.readline()
        if header in (b"\r\n", b"\n"):
            return parts[0], parts[1].split("?", 1)[0]
        if not header:
            return None
    return None


async def _answer(
    writer: asyncio.StreamWriter,
    status: int,
    body: bytes = b"",
    content_type: str = "text/plain",
) -> None:
    reason = {200: "OK", 404: "Not Found"}[status]
    writer.write(
        f"HTTP/1.1 {status} {reason}\r\n"
        f"Content-Type: {content_type}\r\n"
        f"Content-Length: {len(body)}\r\n"
        "Connection: close\r\n\r\n".encode("ascii")
        + body
    )
    await writer.drain()
