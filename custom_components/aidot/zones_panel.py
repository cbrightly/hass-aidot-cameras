"""The page a camera's zones are drawn on.

A zone is a rectangle on the camera's picture, which no form of Home
Assistant's can draw. This panel lives at ``/aidot-zones/<device id>`` and is
opened from the "Visit" link of the camera's device page; it is not in the
sidebar. It shows the camera's latest still picture and reads and saves the
zones through this integration's own actions (``aidot.get_zones``,
``aidot.set_privacy_zones``, ``aidot.set_detection_zones``).
"""

from __future__ import annotations

from homeassistant.core import HomeAssistant

from .clip_panel import async_register_hidden_panel
from .const import ZONES_PANEL_URL_PATH


def panel_url(dev_id: str) -> str:
    """The link of a camera's device page."""
    return f"homeassistant://{ZONES_PANEL_URL_PATH}/{dev_id}"


async def async_register_zones_panel(hass: HomeAssistant) -> None:
    """Serve the panel's script and register the panel, once per process."""
    await async_register_hidden_panel(
        hass,
        webcomponent="aidot-zones-panel",
        url_path=ZONES_PANEL_URL_PATH,
        # It changes what the camera records.
        require_admin=True,
    )
