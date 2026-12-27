"""A Charging sensor on cameras that report charging, and nowhere else.

Battery cameras report `charging` in their cloud properties; the app shows its
charging icon exactly when it equals "1". The library parses it into
CameraStatusData.charging (None where a camera does not report it - every mains
model). The sensor follows that: made once the camera has reported, never on a
mains camera, never left at unknown on a library without the field.
"""

from types import SimpleNamespace

from homeassistant.components.binary_sensor import BinarySensorDeviceClass

from custom_components.aidot import binary_sensor

from .test_platform_discovery import _camera, _keys, _setup


async def test_a_camera_that_reports_charging_gets_the_sensor():
    account, entry, added, add_entities = _setup()
    account.camera_coordinators["bat"] = _camera(
        "bat", data=SimpleNamespace(occupancy=None, charging=False)
    )
    await binary_sensor.async_setup_entry(None, entry, add_entities)
    assert _keys(added) == ["bat_occupancy", "bat_online", "bat_charging"]
    sensor = added[2]
    assert sensor.entity_description.device_class is (
        BinarySensorDeviceClass.BATTERY_CHARGING
    )
    assert sensor.is_on is False
    account.camera_coordinators["bat"].data.charging = True
    assert sensor.is_on is True


async def test_a_mains_camera_and_an_older_library_get_none():
    account, entry, added, add_entities = _setup()
    account.camera_coordinators["mains"] = _camera(
        "mains", data=SimpleNamespace(occupancy=None, charging=None)
    )
    # A library before CameraStatusData.charging has no such attribute.
    account.camera_coordinators["old"] = _camera(
        "old", data=SimpleNamespace(occupancy=None)
    )
    await binary_sensor.async_setup_entry(None, entry, add_entities)
    assert _keys(added) == [
        "mains_occupancy",
        "mains_online",
        "old_occupancy",
        "old_online",
    ]


async def test_the_sensor_appears_once_the_camera_first_reports():
    account, entry, added, add_entities = _setup()
    cam = _camera("bat", data=None)  # no data yet
    account.camera_coordinators["bat"] = cam
    await binary_sensor.async_setup_entry(None, entry, add_entities)
    assert _keys(added) == ["bat_occupancy", "bat_online"]
    cam.data = SimpleNamespace(occupancy=None, charging=False)
    account.refresh()
    account.refresh()  # and only once
    assert _keys(added) == ["bat_occupancy", "bat_online", "bat_charging"]


async def test_home_assistant_names_it_charging_from_its_device_class(hass):
    """No translation key: the device class supplies the name and icon."""
    import datetime
    import logging

    from homeassistant.helpers.entity_platform import EntityPlatform

    from custom_components.aidot.const import DOMAIN

    platform = EntityPlatform(
        hass=hass,
        logger=logging.getLogger(__name__),
        domain="binary_sensor",
        platform_name=DOMAIN,
        platform=None,
        scan_interval=datetime.timedelta(seconds=30),
        entity_namespace=None,
    )
    cam = _camera("bat", data=SimpleNamespace(occupancy=None, charging=True))
    cam.last_update_success = True  # what a real coordinator has
    sensor = binary_sensor.AidotCameraBinarySensor(
        cam, description=binary_sensor.CHARGING_SENSOR
    )
    # What entity setup does first: device-class names come from these.
    await platform.platform_data.async_load_translations()
    await platform.async_add_entities([sensor])
    state = hass.states.get(sensor.entity_id)
    assert state.state == "on"
    assert state.attributes["device_class"] == "battery_charging"
    assert state.attributes["friendly_name"].endswith("Charging")


def test_the_installed_librarys_status_drives_the_sensor():
    """End to end over the real CameraStatusData, whichever library is installed.

    With the field, a battery camera's "1" reads charging and a mains camera
    (no key) gets no sensor; without it (a release before the field) no camera
    gets one. No skip either way: CI fails on skips.
    """
    from aidot_cameras.camera.models import CameraStatusData

    has_field = hasattr(CameraStatusData(), "charging")
    battery = CameraStatusData()
    battery.update_from_camera_attributes({"charging": "1"})
    mains = CameraStatusData()
    mains.update_from_camera_attributes({"Occupancy": "0"})
    bat = _camera("bat", data=battery)
    assert binary_sensor.reports_charging(bat) is has_field
    assert binary_sensor.reports_charging(_camera("mains", data=mains)) is False
    if has_field:
        sensor = binary_sensor.AidotCameraBinarySensor(
            bat, description=binary_sensor.CHARGING_SENSOR
        )
        assert sensor.is_on is True
        battery.update_from_camera_attributes({"charging": "0"})
        assert sensor.is_on is False
