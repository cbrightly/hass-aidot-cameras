"""A hidden panel that plays one event clip inside the Home Assistant app.

A notification's tap can only name a path. The clip's own link opens in Safari
on an iPhone, and a media-browser deep link does not survive the app (it
escapes the link's percent-encoding a second time). This panel lives at
``/aidot-clip/<device id>/<event uuid>`` - a path with nothing to encode - and
resolves and plays the clip through the integration's media source, as the
media browser would. It is not in the sidebar.
"""

from __future__ import annotations

from pathlib import Path

from homeassistant.components.frontend import async_register_built_in_panel
from homeassistant.core import HomeAssistant

from .const import CLIP_PANEL_URL_PATH, DOMAIN

_STATIC_URL = "/aidot_static"
_REGISTERED = f"{DOMAIN}_panels_registered"


async def async_register_hidden_panel(
    hass: HomeAssistant, *, webcomponent: str, url_path: str, require_admin: bool
) -> None:
    """Serve ``frontend/<webcomponent>.js`` and register it as a panel that is
    not in the sidebar, once per process."""
    registered: set[str] = hass.data.setdefault(_REGISTERED, set())
    if url_path in registered:
        return
    directory = Path(__file__).parent / "frontend"
    if not registered:
        # Public here on every supported Home Assistant; newer ones define it in
        # http.server, which the oldest supported one does not have.
        from homeassistant.components.http import (
            StaticPathConfig,  # pyright: ignore[reportPrivateImportUsage]
        )

        # Cached for good: the script's URL carries its modification time, so an
        # update is a new URL, and a tap needs no round trip to revalidate it.
        await hass.http.async_register_static_paths(
            [StaticPathConfig(_STATIC_URL, str(directory), cache_headers=True)]
        )
    script = directory / f"{webcomponent}.js"
    version = script.stat().st_mtime_ns if script.exists() else 0
    async_register_built_in_panel(
        hass,
        component_name="custom",
        frontend_url_path=url_path,
        config={
            "_panel_custom": {
                "name": webcomponent,
                "module_url": f"{_STATIC_URL}/{script.name}?v={version}",
                "embed_iframe": False,
                "trust_external": False,
            }
        },
        require_admin=require_admin,
    )
    registered.add(url_path)


async def async_register_clip_panel(hass: HomeAssistant) -> None:
    """Register the clip panel, once per process."""
    await async_register_hidden_panel(
        hass,
        webcomponent="aidot-clip-panel",
        url_path=CLIP_PANEL_URL_PATH,
        require_admin=False,
    )
