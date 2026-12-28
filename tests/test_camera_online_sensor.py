"""The per-camera Online (connectivity) binary sensor.

It reads the cloud's ``online`` flag that the camera's own poll and the
account refresh already fetch, so it costs no request. Unlike the camera's
other entities it stays available while the camera is offline: offline is
what it reports.
"""

import json
import pathlib
from types import SimpleNamespace

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.const import EntityCategory

from custom_components.aidot.binary_sensor import (
    CONNECTIVITY_SENSOR,
    AidotConnectivityBinarySensor,
    AidotOccupancyBinarySensor,
    CAMERA_BINARY_SENSORS,
)

from .test_platform_discovery import _camera

_COMPONENT = (
    pathlib.Path(__file__).resolve().parent.parent / "custom_components" / "aidot"
)


def _sensor(online, *, success=True):
    data = None if online == "no-data" else SimpleNamespace(online=online)
    coord = _camera("cam", data=data)
    coord.last_update_success = success
    return AidotConnectivityBinarySensor(coord, description=CONNECTIVITY_SENSOR)


def test_it_is_a_diagnostic_connectivity_sensor():
    entity = _sensor(True)
    assert entity._attr_unique_id == "cam_online"
    assert entity.device_class == BinarySensorDeviceClass.CONNECTIVITY
    assert entity.entity_category == EntityCategory.DIAGNOSTIC
    assert entity.translation_key == "online"
    # Enabled by default, like the camera's other status entities.
    assert entity.entity_registry_enabled_default is True


def test_it_follows_the_cloud_online_flag():
    assert _sensor(True).is_on is True
    assert _sensor(False).is_on is False
    assert _sensor(None).is_on is None


def test_it_stays_available_while_the_camera_is_offline():
    offline = _sensor(False)
    assert offline.available is True
    # The camera's other entities go unavailable on the same flag.
    occupancy = AidotOccupancyBinarySensor(
        offline.coordinator, description=CAMERA_BINARY_SENSORS[0]
    )
    assert occupancy.available is False


def test_it_is_unavailable_while_the_poll_is_failing_or_has_no_data():
    assert _sensor(True, success=False).available is False
    assert _sensor("no-data").available is False


def test_it_has_a_name_in_every_language_and_an_icon():
    files = ["strings.json"] + [
        f"translations/{p.name}" for p in (_COMPONENT / "translations").glob("*.json")
    ]
    for name in files:
        data = json.loads((_COMPONENT / name).read_text())
        assert data["entity"]["binary_sensor"]["online"]["name"], name
    icons = json.loads((_COMPONENT / "icons.json").read_text())
    assert "online" in icons["entity"]["binary_sensor"]
