"""The flip switch, the automatic light's duration and the colour night mode."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.aidot.number import CAMERA_NUMBERS
from custom_components.aidot.select import CAMERA_SELECTS, AidotCameraSelect
from custom_components.aidot.switch import CAMERA_SWITCHES


def _of(descriptions, key):
    return next(d for d in descriptions if d.key == key)


def _select(key, *, color=False, **data):
    coordinator = MagicMock()
    coordinator.data = SimpleNamespace(online=True, **data)
    coordinator.device_client.has_color_night_vision = color
    entity = AidotCameraSelect(coordinator, _of(CAMERA_SELECTS, key))
    entity._attr_name = key
    entity.async_write_ha_state = lambda: None
    return entity


async def test_the_flip_switch_reads_and_writes_the_picture():
    switch = _of(CAMERA_SWITCHES, "picture_flipped")
    assert switch.get_is_on(SimpleNamespace(picture_flipped=True)) is True
    client = SimpleNamespace(async_set_picture_flipped=AsyncMock())
    await switch.async_turn_on_fn(client)
    await switch.async_turn_off_fn(client)
    calls = client.async_set_picture_flipped.await_args_list
    assert [c.args for c in calls] == [(True,), (False,)]


async def test_the_light_duration_is_an_option_in_seconds():
    entity = _select("auto_light_duration", auto_light_duration=60)
    assert entity.current_option == "60"
    entity.device_client.async_set_auto_light_duration = AsyncMock(return_value=True)
    await entity.async_select_option("90")
    entity.device_client.async_set_auto_light_duration.assert_awaited_once_with(90)
    assert (
        _select("auto_light_duration", auto_light_duration=None).current_option is None
    )


@pytest.mark.parametrize("reported, offered", [(30, True), (None, False)])
def test_the_light_duration_is_only_where_the_camera_reports_it(reported, offered):
    gate = _of(CAMERA_SELECTS, "auto_light_duration").is_supported
    assert gate(SimpleNamespace(auto_light_duration=reported), None) is offered


def test_colour_is_offered_only_where_the_camera_has_it():
    ptz = _select("night_vision", color=True, night_vision_mode="color")
    assert ptz.options == ["auto", "on", "off", "color"]
    assert ptz.current_option == "color"
    other = _select("night_vision", night_vision_mode="auto")
    assert other.options == ["auto", "on", "off"]


def test_the_volume_has_the_cameras_steps():
    volume = _of(CAMERA_NUMBERS, "speaker_volume")
    assert (volume.native_max_value, volume.native_step) == (100, 25)
