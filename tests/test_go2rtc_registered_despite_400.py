"""A rejected go2rtc register call does not mean go2rtc cannot serve the stream.

``_publish_to_go2rtc()`` treated any falsy ``ensure_stream()`` as "registration
failed" and returned None, which sends the camera down ``stream_source()``'s
fallback to the local serve - Home Assistant's HLS pipeline - instead of
go2rtc's low-latency path.

go2rtc can reject the PUT while still holding the stream. Observed on the box
2026-09-22: a duplicate stream key in go2rtc's own ``go2rtc.yaml`` made it
answer EVERY ``PUT /api/streams`` with ``400 yaml: unmarshal errors: mapping
key "<name>" already defined``, so the streams stayed registered while every
registration call reported failure - taking all cameras off the low-latency
path at once, not just the one that owned the key. Nothing errored, so the only
symptom was a camera that appeared to play slower than real time.

``has_stream()`` settles it, so the fallback is reserved for a stream that is
genuinely absent.
"""

from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.aidot import camera as cam_mod

from .go2rtc_double import Go2rtcDouble


def _cam(dev_id="dev-1"):
    c = MagicMock()
    c.coordinator.device_client.device_id = dev_id
    c._go2rtc_name = "aidot_dev1"
    c._rtsp_name = "aidot_dev1"
    c.hass = MagicMock()
    # The real answer for talk from the card: off unless Home Assistant's
    # two-way audio is switched on, so the definition is the one below.
    c._card_talk_source = lambda target: cam_mod.AidotCamera._card_talk_source(
        c, target
    )
    c._push_mode = AsyncMock(return_value=False)
    # The real target lookup, so the client is the one the resolved go2rtc
    # builds (conftest: the add-on).
    c._go2rtc_target = lambda: cam_mod.AidotCamera._go2rtc_target(c)
    return c


def _client(*, ensure, present):
    client = Go2rtcDouble()
    client.ensure_stream = AsyncMock(return_value=ensure)
    client.has_stream = AsyncMock(return_value=present)
    client.remove_stream = AsyncMock(return_value=True)
    return client


async def _publish(client):
    with (
        patch.object(cam_mod, "_GO2RTC_ENABLED", True),
        patch(
            "custom_components.aidot.go2rtc_target.Go2rtcClient", return_value=client
        ),
        patch.object(cam_mod, "async_get_clientsession", MagicMock()),
        patch.object(cam_mod, "_sprop_is_unstable", return_value=False),
    ):
        return await cam_mod.AidotCamera._publish_to_go2rtc(
            _cam(), "http://127.0.0.1:1/x.ts"
        )


async def test_rejected_put_still_uses_go2rtc_when_the_stream_is_registered():
    """The defect: this returned None and dropped the camera to HLS."""
    client = _client(ensure=False, present=True)

    assert await _publish(client) == "rtsp://127.0.0.1:8554/aidot_dev1"
    client.has_stream.assert_awaited_once()


async def test_rejected_put_falls_back_when_the_stream_is_absent():
    """The preserved path: a real registration failure still falls back."""
    client = _client(ensure=False, present=False)

    assert await _publish(client) is None


async def test_a_rejected_put_raises_a_repair_and_a_successful_one_clears_it(hass):
    """Nothing in the UI said why every live view had fallen back: the
    duplicate key in go2rtc's config was visible only in the log. A repair
    issue names it in Settings, and goes away once a registration succeeds."""
    from homeassistant.helpers import issue_registry as ir

    from custom_components.aidot.const import DOMAIN

    cam = _cam()
    cam.hass = hass
    with (
        patch.object(cam_mod, "_GO2RTC_ENABLED", True),
        patch(
            "custom_components.aidot.go2rtc_target.Go2rtcClient",
            return_value=_client(ensure=False, present=True),
        ),
        patch.object(cam_mod, "async_get_clientsession", MagicMock()),
        patch.object(cam_mod, "_sprop_is_unstable", return_value=False),
    ):
        await cam_mod.AidotCamera._publish_to_go2rtc(cam, "http://127.0.0.1:1/x.ts")
    issue = ir.async_get(hass).async_get_issue(DOMAIN, "go2rtc_rejects_stream_updates")
    assert issue is not None and issue.severity == ir.IssueSeverity.WARNING
    assert issue.translation_placeholders["stream"] == "aidot_dev1"
    with (
        patch.object(cam_mod, "_GO2RTC_ENABLED", True),
        patch(
            "custom_components.aidot.go2rtc_target.Go2rtcClient",
            return_value=_client(ensure=True, present=True),
        ),
        patch.object(cam_mod, "async_get_clientsession", MagicMock()),
        patch.object(cam_mod, "_sprop_is_unstable", return_value=False),
    ):
        await cam_mod.AidotCamera._publish_to_go2rtc(cam, "http://127.0.0.1:1/x.ts")
    assert (
        ir.async_get(hass).async_get_issue(DOMAIN, "go2rtc_rejects_stream_updates")
        is None
    )
