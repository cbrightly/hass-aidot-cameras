"""A device that left the account is removed, without the parameter HA retires.

The purge used to detach the config entry from the device
(``async_update_device(remove_config_entry_id=...)``), which deleted it because
the entry was its only one. Home Assistant now gives every device a single
config entry and warns that the add/remove-entry parameters stop working in
2027.8.0 (logged on the box 2026-11-20 when a camera left the account). The
purge removes the device with ``async_remove_device`` instead. The parameter is
refused here whatever the installed Home Assistant does with it, because the
test environment is pinned behind the versions users run.

The oldest supported Home Assistant still lets several config entries share a
device (another integration that registered the same MAC address, say). There
the device is not this entry's to delete: the purge detaches this entry and
leaves the device, and what the other integration put on it, in place.
"""

from types import SimpleNamespace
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


def _manager(hass, entry, *, lights=(), cameras=()):
    mgr = coord_mod.AidotDeviceManagerCoordinator.__new__(
        coord_mod.AidotDeviceManagerCoordinator
    )
    mgr.hass = hass
    mgr.config_entry = entry
    mgr.device_coordinators = {d: _coordinator_for(d) for d in lights}
    mgr.camera_coordinators = {d: _coordinator_for(d) for d in cameras}
    return mgr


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

    mgr = _manager(hass, entry, lights=["light1"], cameras=["cam1"])

    mgr._purge_deleted_entries()

    assert reg.async_get(gone.id) is None
    for kept in (hub, light, camera, disabled):
        assert reg.async_get(kept.id) is not None, kept.name


async def test_the_purge_reads_nothing_home_assistant_is_retiring(hass, caplog):
    # A Home Assistant whose devices have one config entry reports every read
    # of the old several-entries property, naming this integration.
    entry = MockConfigEntry(domain=DOMAIN, data={"id": "u"})
    entry.add_to_hass(hass)
    reg = dr.async_get(hass)
    gone = reg.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, "cam2")}
    )

    _manager(hass, entry)._purge_deleted_entries()

    assert reg.async_get(gone.id) is None
    assert "deprecated" not in caplog.text


async def test_another_integration_s_device_on_the_same_mac_survives(hass):
    # Whatever the installed Home Assistant does with two integrations that
    # register one MAC address (one shared device, or one device each), the
    # other integration still has its device after the camera left the account.
    mac = {(dr.CONNECTION_NETWORK_MAC, "aa:bb:cc:00:00:01")}
    other = MockConfigEntry(domain="router")
    other.add_to_hass(hass)
    entry = MockConfigEntry(domain=DOMAIN, data={"id": "u"})
    entry.add_to_hass(hass)
    reg = dr.async_get(hass)
    reg.async_get_or_create(config_entry_id=other.entry_id, connections=mac)
    reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, "cam2")},
        connections=mac,
    )

    _manager(hass, entry)._purge_deleted_entries()

    assert dr.async_entries_for_config_entry(reg, entry.entry_id) == []
    theirs = dr.async_entries_for_config_entry(reg, other.entry_id)
    assert [d.connections for d in theirs] == [mac]


class _RegistryWithSharedDevices:
    """The device registry of a Home Assistant whose devices can belong to
    several config entries: a device has ``config_entries`` and no single
    ``config_entry_id``. Records what the purge asks of it."""

    def __init__(self, *devices):
        self.devices = list(devices)
        self.removed = []
        self.detached = []

    def async_remove_device(self, device_id):
        self.removed.append(device_id)

    def async_update_device(self, device_id, **changes):
        assert list(changes) == ["remove_config_entry_id"], changes
        self.detached.append((device_id, changes["remove_config_entry_id"]))


def _shared_registry(monkeypatch, entry, *other_entries):
    device = SimpleNamespace(
        id="device-1",
        name="gone",
        disabled_by=None,
        identifiers={(DOMAIN, "cam2")},
        config_entries={entry.entry_id, *other_entries},
    )
    reg = _RegistryWithSharedDevices(device)
    monkeypatch.setattr(coord_mod.dr, "async_get", lambda hass: reg)
    monkeypatch.setattr(
        coord_mod.dr,
        "async_entries_for_config_entry",
        lambda registry, entry_id: list(registry.devices),
    )
    return reg


async def test_a_device_shared_with_another_entry_is_only_detached(hass, monkeypatch):
    entry = MockConfigEntry(domain=DOMAIN, data={"id": "u"})
    entry.add_to_hass(hass)
    reg = _shared_registry(monkeypatch, entry, "another-integration")

    _manager(hass, entry)._purge_deleted_entries()

    assert reg.removed == [], "the other integration's device was deleted"
    assert reg.detached == [("device-1", entry.entry_id)]


async def test_a_device_of_this_entry_alone_is_removed_where_devices_can_be_shared(
    hass, monkeypatch
):
    entry = MockConfigEntry(domain=DOMAIN, data={"id": "u"})
    entry.add_to_hass(hass)
    reg = _shared_registry(monkeypatch, entry)

    _manager(hass, entry)._purge_deleted_entries()

    assert reg.removed == ["device-1"]
    assert reg.detached == []
