"""The zone actions, and the page that draws zones."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from aidot_cameras.camera.zones import Zone
from homeassistant.exceptions import HomeAssistantError
import pytest
import voluptuous as vol

from custom_components.aidot import zone_actions, zones_panel
from custom_components.aidot.camera import AidotCamera

DOOR = {"left": 10, "top": 20, "right": 40, "bottom": 60}


def _camera(**client):
    cam = object.__new__(AidotCamera)
    cam.coordinator = SimpleNamespace(device_client=SimpleNamespace(**client))
    return cam


async def test_zones_read_in_per_cent():
    cam = _camera(
        async_get_privacy_zones=AsyncMock(return_value=[Zone(0.1, 0.2, 0.4, 0.6)]),
        async_get_detection_zones=AsyncMock(return_value=[Zone(0, 0, 0.29, 1)]),
    )
    assert await cam.async_get_zones() == {
        "privacy_zones": [DOOR],
        "detection_zones": [{"left": 0, "top": 0, "right": 29, "bottom": 100}],
        "max_zones": 4,
    }


@pytest.mark.parametrize("silent", ["privacy", "detection"])
async def test_a_camera_that_does_not_answer_is_not_a_camera_without_zones(silent):
    cam = _camera(
        async_get_privacy_zones=AsyncMock(
            return_value=None if silent == "privacy" else []
        ),
        async_get_detection_zones=AsyncMock(
            return_value=None if silent == "detection" else []
        ),
    )
    with pytest.raises(HomeAssistantError) as err:
        await cam.async_get_zones()
    assert err.value.translation_key == "zones_unanswered"
    # The question that takes the cover off the picture is only put to a camera
    # that is there to hear that it goes back on.
    asked = cam.coordinator.device_client.async_get_privacy_zones.await_count
    assert asked == (1 if silent == "privacy" else 0)


async def test_zones_are_set_as_they_were_given():
    cam = _camera(
        async_set_privacy_zones=AsyncMock(return_value=True),
        async_set_detection_zones=AsyncMock(return_value=True),
    )
    client = cam.coordinator.device_client
    await cam.async_set_privacy_zones([DOOR])
    client.async_set_privacy_zones.assert_awaited_once_with([Zone(0.1, 0.2, 0.4, 0.6)])
    await cam.async_set_detection_zones([])
    client.async_set_detection_zones.assert_awaited_once_with([])


async def test_a_change_the_camera_did_not_take_is_an_error():
    cam = _camera(async_set_privacy_zones=AsyncMock(return_value=False))
    with pytest.raises(HomeAssistantError):
        await cam.async_set_privacy_zones([DOOR])


def test_what_the_actions_take():
    assert zone_actions.ZONES_SCHEMA([]) == []
    assert zone_actions.ZONES_SCHEMA(DOOR) == [DOOR]
    for bad in (
        [DOOR] * 5,
        [{**DOOR, "right": 10}],
        [{**DOOR, "bottom": 101}],
        [{"left": 1}],
    ):
        with pytest.raises(vol.Invalid):
            zone_actions.ZONES_SCHEMA(bad)


async def test_both_pages_are_registered_and_the_scripts_served_once(hass):
    from custom_components.aidot.clip_panel import async_register_clip_panel

    hass.http = MagicMock()
    hass.http.async_register_static_paths = AsyncMock()
    with patch(
        "custom_components.aidot.clip_panel.async_register_built_in_panel"
    ) as reg:
        for _ in range(2):
            await async_register_clip_panel(hass)
            await zones_panel.async_register_zones_panel(hass)
    assert hass.http.async_register_static_paths.await_count == 1
    pages = {c.kwargs["frontend_url_path"]: c.kwargs for c in reg.call_args_list}
    assert reg.call_count == 2
    zones = pages["aidot-zones"]
    # Changing what a camera records is for administrators.
    assert zones["require_admin"] is True
    assert zones.get("sidebar_title") is None
    # The version comes from the file, so 0 would mean it is not there.
    url = zones["config"]["_panel_custom"]["module_url"]
    assert url.startswith("/aidot_static/aidot-zones-panel.js?v=")
    assert not url.endswith("=0")
    assert zones_panel.panel_url("cam1") == "homeassistant://aidot-zones/cam1"
