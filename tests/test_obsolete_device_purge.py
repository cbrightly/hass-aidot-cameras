"""A device that left the account is removed, without the parameter HA retires.

The purge used to detach the config entry from the device
(``async_update_device(remove_config_entry_id=...)``), which deleted it because
the entry was its only one. Home Assistant now gives every device a single
config entry and warns that the add/remove-entry parameters stop working in
2027.8.0 (logged on the box 2026-11-20 when a camera left the account). The
purge removes the device with ``async_remove_device`` instead. The parameter is
refused here whatever the installed Home Assistant does with it, because the
test environment is pinned behind the versions users run.
"""

from unittest.mock import MagicMock

from homeassistant.helpers import device_registry as dr
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.aidot import coordinator as coord_mod
from custom_components.aidot.const import DOMAIN

RETIRED = (
    "add_config_entry_id",
    "remove_config_entry_id",
    "add_config_subentry_id",
    "remove_config_subentry_id",
)


def _coordinator_for(dev_id):
    c = MagicMock()
    c.device_client.info.dev_id = dev_id
    return c


@pytest.fixture
def refuse_retired_parameters(monkeypatch):
    real = dr.DeviceRegistry.async_update_device

    def update(self, device_id, **kwargs):
        used = sorted(set(kwargs) & set(RETIRED))
        assert not used, f"async_update_device called with {used}"
        return real(self, device_id, **kwargs)

    monkeypatch.setattr(dr.DeviceRegistry, "async_update_device", update)


async def test_a_device_that_left_the_account_is_removed(
    hass, refuse_retired_parameters
):
    entry = MockConfigEntry(domain=DOMAIN, data={"id": "u"})
    entry.add_to_hass(hass)
    reg = dr.async_get(hass)

    def make(ident, **kw):
        return reg.async_get_or_create(
            config_entry_id=entry.entry_id, identifiers={(DOMAIN, ident)}, **kw
        )

    hub = make(entry.entry_id, name="hub")
    light = make("light1", name="light")
    camera = make("cam1", name="camera")
    gone = make("cam2", name="gone")
    disabled = make("cam3", name="disabled")
    reg.async_update_device(disabled.id, disabled_by=dr.DeviceEntryDisabler.USER)

    mgr = coord_mod.AidotDeviceManagerCoordinator.__new__(
        coord_mod.AidotDeviceManagerCoordinator
    )
    mgr.hass = hass
    mgr.config_entry = entry
    mgr.device_coordinators = {"light1": _coordinator_for("light1")}
    mgr.camera_coordinators = {"cam1": _coordinator_for("cam1")}

    mgr._purge_deleted_entries()

    assert reg.async_get(gone.id) is None
    for kept in (hub, light, camera, disabled):
        assert reg.async_get(kept.id) is not None, kept.name
