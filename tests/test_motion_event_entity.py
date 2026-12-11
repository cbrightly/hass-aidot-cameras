"""The Motion event entity: what it fires, and what it keeps out of history.

It is not an AidotEntity (see event.py): its availability does not follow the
camera, and it keeps showing the last event it fired. These pin what a cloud
event becomes on the entity, and that it follows the camera's motion stream
for exactly as long as it is added.
"""

from __future__ import annotations

from types import SimpleNamespace

from homeassistant.const import STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from pytest_homeassistant_custom_component.common import (
    MockEntityPlatform,
    mock_restore_cache_with_extra_data,
)

from custom_components.aidot.event import EVENT_TYPES, AidotMotionEvent
from custom_components.aidot.notify_dispatch import KIND_MOTION

ENTITY_ID = "event.cam_motion"


class _Camera:
    """What the entity reads off a camera coordinator: its device and stream."""

    def __init__(self) -> None:
        self.device_client = SimpleNamespace(
            info=SimpleNamespace(
                dev_id="cam-1",
                model_id="A000088.x",
                name="cam-1",
                mac="",
                hw_version="",
            )
        )
        self.config_entry = None
        self.listeners: list = []

    def add_motion_listener(self, cb):
        self.listeners.append(cb)
        return lambda: self.listeners.remove(cb)

    def fire(self, event: dict) -> None:
        for cb in list(self.listeners):
            cb(event)


async def _added(hass: HomeAssistant) -> tuple[AidotMotionEvent, _Camera]:
    camera = _Camera()
    entity = AidotMotionEvent(camera)
    entity.entity_id = ENTITY_ID
    platform = MockEntityPlatform(hass, domain="event", platform_name="aidot")
    await platform.async_add_entities([entity])
    return entity, camera


async def test_a_cloud_event_fires_the_entity_with_its_kind_and_details(hass):
    entity, camera = await _added(hass)
    assert entity.unique_id == "cam-1_motion"
    assert camera.listeners == [entity._on_motion]

    camera.fire(
        {
            "eventUuid": "uuid-1",
            "picUrl": "https://example.invalid/pic.jpg",
            "eventDesc": "Person detected",
            "eventCode": "15",
        }
    )
    state = hass.states.get(ENTITY_ID)
    assert state is not None
    assert state.state != STATE_UNKNOWN  # the fire time
    assert state.attributes["event_type"] in EVENT_TYPES
    assert state.attributes["event_type"] != KIND_MOTION  # a person event
    assert state.attributes["event_uuid"] == "uuid-1"
    assert state.attributes["pic_url"] == "https://example.invalid/pic.jpg"
    assert state.attributes["description"] == "Person detected"


async def test_an_event_without_a_known_kind_fires_as_plain_motion(hass):
    entity, camera = await _added(hass)
    camera.fire({})
    state = hass.states.get(ENTITY_ID)
    assert state.attributes["event_type"] == KIND_MOTION
    # Missing details are reported as absent rather than failing the event.
    assert state.attributes["event_uuid"] is None
    assert state.attributes["pic_url"] is None


async def test_removal_stops_following_the_camera(hass):
    entity, camera = await _added(hass)
    await entity.async_remove()
    assert camera.listeners == []


async def test_the_single_use_event_details_stay_out_of_the_recorder():
    # The signed picture URL expires and the uuid is unique per event: history
    # would hold values nobody can use again.
    assert {"event_uuid", "pic_url", "description"} <= (
        AidotMotionEvent._unrecorded_attributes
    )


async def test_the_last_event_is_restored_after_a_restart(hass):
    # The entity is a RestoreEntity through EventEntity: a restart shows the
    # last event rather than "unknown" (motion polling primes past the
    # backlog, so nothing re-fires it).
    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State(ENTITY_ID, "2026-12-01T10:00:00.000+00:00"),
                {
                    "last_event_type": KIND_MOTION,
                    "last_event_attributes": {"event_uuid": "uuid-0"},
                },
            )
        ],
    )
    entity, _ = await _added(hass)
    state = hass.states.get(ENTITY_ID)
    assert state.state == "2026-12-01T10:00:00.000+00:00"
    assert state.attributes["event_type"] == KIND_MOTION
    assert state.attributes["event_uuid"] == "uuid-0"
