"""The battery mode, clip settings and what goes on the card."""

from types import SimpleNamespace


from custom_components.aidot.number import CAMERA_NUMBERS
from custom_components.aidot.select import CAMERA_SELECTS

_SETTINGS = {
    d.key: d
    for d in (*CAMERA_SELECTS, *CAMERA_NUMBERS)
    if d.key in ("battery_mode", "card_recording", "clip_length", "clip_pause")
}


def _status(**kw):
    values = {
        "battery_mode": "saver",
        "card_recording": "events",
        "clip_length": 60,
        "clip_pause": 0,
    }
    return SimpleNamespace(**{**values, **kw})


def _offered(status, *, battery):
    client = SimpleNamespace(is_battery_camera=battery)
    return {k for k, d in _SETTINGS.items() if d.is_supported(status, client)}


def test_each_camera_gets_the_settings_that_do_something_on_it():
    """An A000088 reports a battery mode too, and a battery camera records
    nothing worth having all day long."""
    assert _offered(_status(), battery=True) == {
        "battery_mode",
        "clip_length",
        "clip_pause",
    }
    assert _offered(_status(), battery=False) == {"card_recording"}
    unknown = SimpleNamespace()
    assert _offered(unknown, battery=True) == _offered(unknown, battery=False) == set()


def test_a_mode_that_is_not_known_reads_as_unknown():
    read = _SETTINGS["battery_mode"].get_current_option
    assert read(_status()) == "saver"
    assert read(_status(battery_mode="7")) is None


def test_what_wears_the_card_or_shortens_clips_is_off_until_enabled():
    enabled = {k for k, d in _SETTINGS.items() if d.entity_registry_enabled_default}
    assert enabled == {"battery_mode"}
