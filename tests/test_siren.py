"""The camera siren: what it reports, and that a command is never optimistic.

The siren is its own entity (not a switch) so blanket switch automations
cannot set it off; these pin how it reads the camera's state and how a
command the camera refuses, or a library error, reaches the user.
"""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from aidot_cameras.camera.models import CameraStatusData
from homeassistant.components.siren.const import SirenEntityFeature
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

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
    entity.hass = None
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
        SirenEntityFeature.TURN_ON
        | SirenEntityFeature.TURN_OFF
        | SirenEntityFeature.DURATION
    )


@pytest.mark.parametrize("on", [True, False])
def test_is_on_follows_the_camera_status(on):
    entity, _ = _siren(_status(on))
    assert entity.is_on is on


def test_is_on_is_unknown_without_a_camera_status():
    # No poll yet, or a status that is not a camera's: nothing to report.
    assert _siren(None)[0].is_on is None
    assert _siren(SimpleNamespace(siren=True))[0].is_on is None


async def test_turn_on_and_off_ask_the_camera_and_write_the_state(hass):
    entity, writes = _siren(_status(False))
    entity.hass = hass
    await entity.async_turn_on()
    entity.device_client.async_set_siren.assert_awaited_once_with(True, 30)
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


# --------------------------------------------------------------------------- #
# It stops by itself after 30 s
# --------------------------------------------------------------------------- #


@pytest.fixture
async def ringing(hass):
    """A siren switched on, its state writes, and what advances the clock."""
    entity, writes = _siren(_status(False))
    entity.hass = hass

    async def _set(on, seconds=30):
        entity.coordinator.data.siren = on
        return True

    entity.device_client.async_set_siren = _set
    await entity.async_turn_on()
    writes.clear()

    async def _advance(seconds):
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
        await hass.async_block_till_done()

    yield entity, writes, _advance
    entity._cancel_lapse()


async def test_an_on_lapses_when_the_camera_never_says_it_stopped(ringing):
    entity, writes, advance = ringing
    await advance(29)
    assert entity.is_on is True and writes == []
    await advance(33)
    assert entity.is_on is False and writes == [1]


async def test_the_cameras_own_report_ends_it_at_once(ringing):
    entity, writes, advance = ringing
    entity.coordinator.data.siren = False
    entity._handle_coordinator_update()
    assert entity.is_on is False and writes == [1]
    await advance(33)
    assert writes == [1]


async def test_one_the_camera_started_by_itself_lapses_too(ringing):
    entity, writes, advance = ringing
    await entity.async_turn_off()
    assert entity._lapse_unsub is None
    entity.coordinator.data.siren = True  # the camera's report
    entity._handle_coordinator_update()
    first = entity._lapse_unsub
    entity._handle_coordinator_update()  # another report does not put it off
    assert first is not None and entity._lapse_unsub is first
    # For how long it was asked is not known here: only the camera can say.
    await advance(33)
    assert entity.is_on is True
    await advance(603)
    assert entity.is_on is False


async def test_a_longer_siren_lapses_later(ringing):
    entity, writes, advance = ringing
    entity.device_client.async_set_siren = AsyncMock(return_value=True)
    entity.coordinator.data.siren = True
    await entity.async_turn_on(duration=45)
    entity.device_client.async_set_siren.assert_awaited_once_with(True, 45)
    writes.clear()
    await advance(50)
    assert entity.is_on is True and writes == []
    await advance(63)
    assert entity.is_on is False
