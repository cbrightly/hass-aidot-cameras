"""The camera actions are registered once, by the integration's async_setup.

They used to be registered by the camera platform, so they existed only while
an entry was loaded: an entry retrying its setup (the cloud down at start-up)
or waiting for reauthentication had no aidot.talk, aidot.ptz, aidot.wake and so
on, and every automation calling one failed with "action not found" until the
entry came back.
"""

from unittest.mock import patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.entity import Entity
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockEntityPlatform,
)

from custom_components.aidot.const import DOMAIN

ACTIONS = ("talk", "ptz", "stop_sd_playback", "wake", "sleep", "delete_sd_recording")


async def test_the_actions_exist_without_a_loaded_entry(hass):
    assert await async_setup_component(hass, DOMAIN, {})
    for name in ACTIONS:
        assert hass.services.has_service(DOMAIN, name), name


async def test_the_actions_exist_while_the_entry_retries_its_setup(hass):
    entry = MockConfigEntry(domain=DOMAIN, data={"id": "user-1"})
    entry.add_to_hass(hass)
    with patch(
        "custom_components.aidot.async_setup_entry",
        side_effect=ConfigEntryNotReady("cloud unreachable"),
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY
    for name in ACTIONS:
        assert hass.services.has_service(DOMAIN, name), name


class _Camera(Entity):
    """Stands in for AidotCamera: records the action methods it is sent."""

    _attr_name = "Front"
    _attr_unique_id = "cam1"

    def __init__(self):
        self.calls = []

    async def async_ptz(self, **kwargs):
        self.calls.append(("ptz", kwargs))

    async def async_wake(self, **kwargs):
        self.calls.append(("wake", kwargs))

    async def async_delete_sd_recording(self, **kwargs):
        self.calls.append(("delete_sd_recording", kwargs))


async def test_an_action_still_reaches_the_camera_entity(hass):
    assert await async_setup_component(hass, DOMAIN, {})
    platform = MockEntityPlatform(hass, domain="camera", platform_name=DOMAIN)
    cam = _Camera()
    await platform.async_add_entities([cam])
    assert cam.entity_id == "camera.front"

    await hass.services.async_call(
        DOMAIN,
        "ptz",
        {"entity_id": cam.entity_id, "direction": "left"},
        blocking=True,
    )
    await hass.services.async_call(
        DOMAIN, "wake", {"entity_id": cam.entity_id}, blocking=True
    )
    await hass.services.async_call(
        DOMAIN,
        "delete_sd_recording",
        {"entity_id": cam.entity_id, "key": "sd-1"},
        blocking=True,
    )
    # The schemas still apply their defaults on the way through.
    assert cam.calls == [
        ("ptz", {"direction": "left", "speed": 4}),
        ("wake", {"hold": 60}),
        ("delete_sd_recording", {"key": "sd-1"}),
    ]
