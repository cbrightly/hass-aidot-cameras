"""What the zone actions take and answer (``aidot.get_zones`` and the two that
set them): rectangles in whole per cent of the picture, which is as fine as a
camera keeps them."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from aidot_cameras.camera.zones import MAX_ZONES, Zone
from aidot_cameras.device_client import CameraDeviceClient
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN

if TYPE_CHECKING:
    # See repairs.py: what Home Assistant 2026.10 makes of voluptuous.
    import probatio as vol
else:
    import voluptuous as vol

_EDGES = ("left", "top", "right", "bottom")


def _has_an_area(zone: dict[str, int]) -> dict[str, int]:
    if zone["right"] <= zone["left"] or zone["bottom"] <= zone["top"]:
        raise vol.Invalid("right must be more than left, and bottom more than top")
    return zone


_PERCENT = vol.All(vol.Coerce(int), vol.Range(min=0, max=100))
ZONES_SCHEMA = vol.All(
    cv.ensure_list,
    [vol.All({vol.Required(edge): _PERCENT for edge in _EDGES}, _has_an_area)],
    vol.Length(max=MAX_ZONES),
)


def as_zones(zones: Iterable[dict[str, int]]) -> list[Zone]:
    """The library's zones for what an action was given."""
    return [Zone(*(zone[edge] / 100 for edge in _EDGES)) for zone in zones]


def _in_percent(zones: Iterable[Zone]) -> list[dict[str, int]]:
    return [
        {edge: round(value * 100) for edge, value in zone.as_dict().items()}
        for zone in zones
    ]


async def async_read(client: CameraDeviceClient) -> dict[str, Any]:
    """Both kinds of zones, asked of the camera now (a battery camera is
    woken). Raises when it does not answer: "no zones" would be a guess.

    Not to be polled: asking for the privacy zones takes them off the picture
    until the library, right after the answer, has set them again."""
    detection = await client.async_get_detection_zones(wake=True)
    # A camera that said nothing is not asked the question that uncovers it.
    privacy = None if detection is None else await client.async_get_privacy_zones()
    if detection is None or privacy is None:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="zones_unanswered"
        )
    return {
        "privacy_zones": _in_percent(privacy),
        "detection_zones": _in_percent(detection),
        "max_zones": MAX_ZONES,
    }
