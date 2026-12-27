"""The hardware encoder probe is shared by every clip of a Home Assistant run.

Setup starts it from a background task of the config entry, and Home
Assistant cancels that task when the entry is unloaded or its setup fails (a
first refresh that cannot reach the cloud, at boot). Cancelling the task must
not cancel the probe under it: the cancelled probe stayed where every clip
looks for it, and each clip transcode that had no verdict yet ended in a
CancelledError.
"""

from __future__ import annotations

import asyncio
import threading
from unittest.mock import AsyncMock, MagicMock, patch

from aidot_cameras.camera.hwaccel import EncoderPlan
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.aidot import async_setup_entry, proxy
from custom_components.aidot.const import DOMAIN

_QSV = EncoderPlan((), ("-pix_fmt", "yuv420p", "-c:v", "h264_qsv"))


async def _until(condition) -> None:
    async with asyncio.timeout(10):
        while not condition():
            await asyncio.sleep(0.01)


async def test_cancelling_the_warm_task_leaves_the_probe_for_the_clips(hass):
    probing = threading.Event()
    release = threading.Event()

    def probe_encoder(codec="h264", force=False):
        probing.set()
        release.wait(10)
        return _QSV

    entry = MockConfigEntry(domain=DOMAIN, data={"id": "u"}, options={})
    entry.add_to_hass(hass)
    manager = MagicMock()
    manager.async_config_entry_first_refresh = AsyncMock()
    try:
        with (
            patch(
                "custom_components.aidot.AidotDeviceManagerCoordinator",
                return_value=manager,
            ),
            patch("custom_components.aidot.AidotMotionNotifier"),
            patch.object(
                hass.config_entries, "async_forward_entry_setups", AsyncMock()
            ),
            patch("aidot_cameras.camera.hwaccel.probe_decoder", return_value=None),
            patch.object(proxy.hwaccel, "probe_encoder", probe_encoder),
            patch.object(proxy.hwaccel, "cached_encoder", lambda codec="h264": None),
        ):
            assert await async_setup_entry(hass, entry) is True
            await _until(lambda: proxy._HW_PROBE in hass.data and probing.is_set())
            warm = next(
                t for t in asyncio.all_tasks() if t.get_name() == "aidot-decoder-probe"
            )

            # What Home Assistant does to the entry's background tasks when
            # the entry is unloaded or its setup fails.
            warm.cancel()
            await asyncio.wait((warm,))
            assert warm.cancelled()
            assert not hass.data[proxy._HW_PROBE].done(), "the probe went with it"

            release.set()
            view = proxy.AidotVideoProxyView(hass)
            plans = await view._encoder_plans()
            assert [name for name, _in, _out in plans] == ["h264_qsv", "libx264"]
    finally:
        release.set()
