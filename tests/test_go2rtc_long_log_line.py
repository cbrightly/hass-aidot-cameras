"""A log line longer than the reader holds does not end the reading.

With nobody emptying the pipe, the server blocks on its next line once the pipe
is full."""

import asyncio
from collections import deque
from types import SimpleNamespace

from custom_components.aidot import go2rtc_server


async def test_the_log_is_read_on_after_a_line_that_is_too_long():
    stream = asyncio.StreamReader(limit=64)
    lines = deque()
    server = SimpleNamespace(_lines=lines)
    server_class = next(
        c
        for c in vars(go2rtc_server).values()
        if isinstance(c, type) and "_read_log" in vars(c)
    )
    reading = asyncio.ensure_future(
        server_class._read_log(server, SimpleNamespace(stdout=stream))
    )
    stream.feed_data(b"first\n" + b"x" * 500 + b"\n")
    await asyncio.sleep(0)
    stream.feed_data(b"last\n")
    stream.feed_eof()
    await asyncio.wait_for(reading, 2)
    assert lines[0] == "first" and lines[-1] == "last"
