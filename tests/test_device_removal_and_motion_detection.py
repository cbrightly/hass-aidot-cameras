"""Deleting a device that left the account; camera motion-detection hooks.

A device that leaves the account is removed on the next refresh, except one
the user disabled (it has no coordinator, so the purge skips it). Without
async_remove_config_entry_device that one could never be deleted. The hook
must refuse the account itself and anything the account still has, which
would only come back.

camera.enable_motion_detection / disable_motion_detection drive the same
library call as the Motion detection switch.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.exceptions import HomeAssistantError

import custom_components.aidot as integration
from custom_components.aidot import coordinator as coord_mod
from custom_components.aidot.const import DOMAIN

from .test_camera import _make_camera


def _entry(account_ids):
    return SimpleNamespace(
        entry_id="entry1",
        runtime_data=SimpleNamespace(account_device_ids=account_ids),
    )


def _device(*idents):
    return SimpleNamespace(identifiers={(DOMAIN, i) for i in idents})


async def test_a_device_gone_from_the_account_can_be_deleted():
    entry = _entry({"cam1", "bulb1"})
    assert await integration.async_remove_config_entry_device(
        None, entry, _device("left-the-account")
    )


@pytest.mark.parametrize(
    ("account_ids", "ident"),
    [
        ({"cam1"}, "cam1"),  # still on the account: it would come straight back
        ({"cam1"}, "entry1"),  # the account (hub) device itself
        (None, "left-the-account"),  # no refresh yet: cannot tell
    ],
)
async def test_removal_is_refused(account_ids, ident):
    assert not await integration.async_remove_config_entry_device(
        None, _entry(account_ids), _device(ident)
    )


async def test_another_integrations_identifier_does_not_decide():
    # A device can carry identifiers from other integrations too; only this
    # integration's say whether it is still on the account.
    device = SimpleNamespace(identifiers={("other", "cam1"), (DOMAIN, "gone")})
    assert await integration.async_remove_config_entry_device(
        None, _entry({"cam1"}), device
    )


async def test_an_unloaded_entry_refuses():
    entry = SimpleNamespace(entry_id="entry1")  # no runtime_data
    assert not await integration.async_remove_config_entry_device(
        None, entry, _device("x")
    )


async def test_a_refresh_records_what_the_account_has_disabled_devices_included():
    mgr = coord_mod.AidotDeviceManagerCoordinator.__new__(
        coord_mod.AidotDeviceManagerCoordinator
    )
    mgr.account_device_ids = None
    mgr.camera_coordinators = {}
    mgr.client = SimpleNamespace(
        async_get_all_device=AsyncMock(
            return_value={"device_list": [{"id": "cam1"}, {"id": "bulb1"}]}
        )
    )
    for name in (
        "_note_unclaimed",
        "_sync_light_coordinators",
        "_sync_camera_coordinators",
        "_follow_firmware_updates",
        "_refresh_camera_attributes",
    ):
        setattr(mgr, name, MagicMock())
    mgr.hass = SimpleNamespace(loop=SimpleNamespace(time=lambda: 0.0))
    await mgr._async_update_data()
    assert mgr.account_device_ids == {"cam1", "bulb1"}


# -- motion detection ------------------------------------------------------- #


def _cam(motion=None, result=True):
    cam = _make_camera()
    cam.coordinator.data = SimpleNamespace(motion_detection=motion)
    cam.coordinator.device_client.async_set_motion_detection = AsyncMock(
        return_value=result
    )
    return cam


@pytest.mark.parametrize(
    ("motion", "shown"), [(True, True), (False, False), (None, False)]
)
def test_motion_detection_enabled_reads_the_cameras_setting(motion, shown):
    assert _cam(motion).motion_detection_enabled is shown


async def test_enable_and_disable_drive_the_library_and_refresh_listeners():
    cam = _cam(False)
    await cam.async_enable_motion_detection()
    await cam.async_disable_motion_detection()
    calls = cam.coordinator.device_client.async_set_motion_detection.await_args_list
    assert [c.args for c in calls] == [(True,), (False,)]
    assert cam.coordinator.async_update_listeners.call_count == 2


async def test_a_rejected_change_is_an_error_not_a_silent_success():
    cam = _cam(False, result=False)
    with pytest.raises(HomeAssistantError) as err:
        await cam.async_enable_motion_detection()
    assert err.value.translation_key == "command_rejected"
    cam.coordinator.async_update_listeners.assert_not_called()


async def test_a_library_failure_is_reported():
    cam = _cam(False)
    cam.coordinator.device_client.async_set_motion_detection.side_effect = OSError("x")
    with pytest.raises(HomeAssistantError) as err:
        await cam.async_disable_motion_detection()
    assert err.value.translation_key == "command_failed"
