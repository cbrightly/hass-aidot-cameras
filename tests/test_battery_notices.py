"""A battery camera that has stopped watching says so in Settings."""

import json
import pathlib
import re
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from homeassistant.helpers import issue_registry as ir
import pytest

from custom_components.aidot import battery_issue
from custom_components.aidot.battery_issue import FLAT_KEY, PAUSED_KEY
from custom_components.aidot.const import DOMAIN
from custom_components.aidot.coordinator import AidotCameraUpdateCoordinator

_COMPONENT = pathlib.Path(battery_issue.__file__).parent
_TEXTS = ("strings.json", *sorted((_COMPONENT / "translations").glob("*.json")))


def _status(charge=80, *, mode="saver", motion=True, flat=False, charging=False):
    return SimpleNamespace(
        battery_remaining=charge,
        battery_mode=mode,
        motion_detection=motion,
        battery_flat=flat,
        charging=charging,
    )


def _shown(hass):
    return {
        key
        for key in (FLAT_KEY, PAUSED_KEY)
        if ir.async_get(hass).async_get_issue(DOMAIN, f"{key}_cam1")
    }


@pytest.fixture
def watch(hass):
    return battery_issue.BatteryIssueWatch(hass, "cam1", "Shed")


async def test_the_pause_lasts_from_below_20_until_51(hass, watch):
    seen = []
    for charge in (20, 19, 20, 50, 51, 50, 19):
        watch.note(_status(charge))
        seen.append(PAUSED_KEY in _shown(hass))
    assert seen == [False, True, True, True, False, False, True]


@pytest.mark.parametrize(
    "status",
    [_status(5, mode="custom"), _status(5, mode=None), _status(5, motion=False)]
    + [_status(5, motion=None), _status(None), SimpleNamespace()],
)
async def test_nothing_is_said_that_the_camera_has_not_shown(hass, watch, status):
    watch.note(status)
    assert _shown(hass) == set()


async def test_a_poll_without_the_charge_keeps_what_was_known(hass, watch):
    watch.note(_status(10))
    watch.note(_status(None))
    assert _shown(hass) == {PAUSED_KEY}


async def test_a_flat_battery_is_the_one_notice_until_it_charges(hass, watch):
    watch.note(_status(3))
    watch.note(_status(0, flat=True))
    assert _shown(hass) == {FLAT_KEY}
    watch.note(_status(0, flat=True, charging=True))
    assert _shown(hass) == {PAUSED_KEY}
    watch.note(_status(60, charging=True))
    assert _shown(hass) == set()


async def test_the_notices_go_with_the_camera(hass, watch):
    watch.note(_status(0, flat=True))
    battery_issue.clear_for(hass, ["cam1"])
    assert _shown(hass) == set()


async def test_only_a_battery_camera_is_followed(hass):
    for battery, expected in ((False, set()), (True, {FLAT_KEY})):
        coord = AidotCameraUpdateCoordinator.__new__(AidotCameraUpdateCoordinator)
        coord.hass = hass
        coord.device_client = SimpleNamespace(
            device_id="cam1",
            is_battery_camera=battery,
            status=_status(0, flat=True),
            info=SimpleNamespace(name="Shed"),
        )
        coord._note_battery_issues()
        assert _shown(hass) == expected


@pytest.mark.parametrize("path", _TEXTS, ids=lambda p: pathlib.Path(p).name)
def test_every_placeholder_the_text_uses_is_supplied(path):
    with patch("homeassistant.helpers.issue_registry.async_create_issue") as create:
        battery_issue.BatteryIssueWatch(MagicMock(), "cam1", "Shed").note(_status(5))
    supplied = create.call_args.kwargs["translation_placeholders"]
    issues = json.loads((_COMPONENT / path).read_text())["issues"]
    used = {
        key: set(re.findall(r"\{(\w+)\}", " ".join(issues[key].values())))
        for key in (FLAT_KEY, PAUSED_KEY)
    }
    assert used == {FLAT_KEY: {"name"}, PAUSED_KEY: set(supplied)}
