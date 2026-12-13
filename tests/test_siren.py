"""The camera siren: what it reports, and that a command is never optimistic.

The siren is its own entity (not a switch) so blanket switch automations
cannot set it off; these pin how it reads the camera's state and how a
command the camera refuses, or a library error, reaches the user.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from aidot_cameras.camera.models import CameraStatusData
from homeassistant.components.siren.const import SirenEntityFeature
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError

from custom_components.aidot.siren import AidotCameraSiren


def _siren(data=None) -> tuple[AidotCameraSiren, list[int]]:
    device_client = MagicMock()
    device_client.info = SimpleNamespace(
        dev_id="cam-1", model_id="A000088.x", name="cam-1", mac="", hw_version=""
    )
    device_client.async_set_siren = AsyncMock(return_value=True)
    coordinator = MagicMock()
    coordinator.device_client = device_client
    coordinator.config_entry = None
    coordinator.data = data
    entity = AidotCameraSiren(coordinator)
    # The translated name a platform would give it; the command's wording
    # (what a failure tells the user) is built from it.
    entity._attr_name = "Siren"
    writes: list[int] = []
    entity.async_write_ha_state = lambda: writes.append(1)
    return entity, writes


def _status(siren: bool) -> CameraStatusData:
    status = CameraStatusData()
    status.online = True
    status.siren = siren
    return status


def test_the_siren_is_a_config_entity_that_turns_on_and_off():
    entity, _ = _siren()
    assert entity.unique_id == "cam-1_siren"
    assert entity.entity_category is EntityCategory.CONFIG
    assert entity.supported_features == (
        SirenEntityFeature.TURN_ON | SirenEntityFeature.TURN_OFF
    )


@pytest.mark.parametrize("on", [True, False])
def test_is_on_follows_the_camera_status(on):
    entity, _ = _siren(_status(on))
    assert entity.is_on is on


def test_is_on_is_unknown_without_a_camera_status():
    # No poll yet, or a status that is not a camera's: nothing to report.
    assert _siren(None)[0].is_on is None
    assert _siren(SimpleNamespace(siren=True))[0].is_on is None


async def test_turn_on_and_off_ask_the_camera_and_write_the_state():
    entity, writes = _siren(_status(False))
    await entity.async_turn_on()
    entity.device_client.async_set_siren.assert_awaited_once_with(True)
    assert writes == [1]

    await entity.async_turn_off()
    assert entity.device_client.async_set_siren.await_args.args == (False,)
    assert writes == [1, 1]


async def test_a_refused_siren_command_raises_and_writes_nothing():
    entity, writes = _siren(_status(False))
    entity.device_client.async_set_siren = AsyncMock(return_value=False)
    with pytest.raises(HomeAssistantError) as err:
        await entity.async_turn_on()
    assert err.value.translation_key == "command_rejected"
    assert err.value.translation_placeholders == {"action": "turn on Siren"}
    assert writes == []


async def test_a_library_error_is_reported_as_a_failed_command():
    entity, writes = _siren(_status(True))
    entity.device_client.async_set_siren = AsyncMock(side_effect=OSError("down"))
    with pytest.raises(HomeAssistantError) as err:
        await entity.async_turn_off()
    assert err.value.translation_key == "command_failed"
    assert err.value.translation_placeholders["error"] == "down"
    assert writes == []
