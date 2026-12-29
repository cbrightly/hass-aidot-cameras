"""Each camera's speaker as a media player.

So ``tts.speak``, announcements and the media browser can play through a
camera: everything goes through the same path as the ``aidot.talk`` action
(talk.py) - resolved, transcoded to 8 kHz mono, streamed over the camera's
audio channel. Playing while it speaks, idle otherwise, off while the camera
is switched off. Volume is the camera's speaker volume, where it reports one.
"""

from __future__ import annotations

import asyncio
from typing import Any

from aidot_cameras.camera.models import CameraStatusData
from homeassistant.components import media_source

# MediaPlayerDeviceClass is defined in the package in HA 2026.2 and in const in
# 2026.10 (re-exported by the package): the package import works in both, and
# pyright, reading 2026.10, takes the re-export for a private one.
from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,  # pyright: ignore[reportPrivateImportUsage]
    MediaPlayerEntity,
)
from homeassistant.components.media_player.browse_media import BrowseMedia
from homeassistant.components.media_player.const import (
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import talk
from .coordinator import AidotCameraUpdateCoordinator, AidotConfigEntry
from .entity import AidotCameraEntity, async_add_per_camera

# 0, unlike the other command platforms: a clip is awaited to its end (up to
# MAX_SECONDS), and under a platform-wide limit every other camera's speaker,
# and this one's volume, would wait behind it. Each camera speaks over its own
# session, as two aidot.talk actions already do side by side. Two clips on ONE
# camera still take turns (AidotCameraSpeaker._play_lock).
PARALLEL_UPDATES = 0

#: Longest clip played: the same ceiling as aidot.talk's max_seconds.
MAX_SECONDS = talk.MAX_SECONDS


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AidotConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up a speaker for each camera."""
    async_add_per_camera(entry, async_add_entities, lambda c: [AidotCameraSpeaker(c)])


class AidotCameraSpeaker(AidotCameraEntity, MediaPlayerEntity):
    """The camera's speaker."""

    _attr_translation_key = "speaker"
    _attr_device_class = MediaPlayerDeviceClass.SPEAKER
    _attr_media_content_type = MediaType.MUSIC
    # The camera has five steps. Home Assistant's own 0.1 is always rounded
    # back to the step it is on, so volume up and down did nothing.
    _attr_volume_step = 0.25

    def __init__(self, coordinator: AidotCameraUpdateCoordinator) -> None:
        super().__init__(coordinator, key="speaker")
        self._speaking = False
        # One clip at a time down this camera's audio channel.
        self._play_lock = asyncio.Lock()

    def _status(self) -> CameraStatusData | None:
        data = self.coordinator.data
        return data if isinstance(data, CameraStatusData) else None

    @property
    def supported_features(self) -> MediaPlayerEntityFeature:
        features = (
            MediaPlayerEntityFeature.PLAY_MEDIA
            | MediaPlayerEntityFeature.BROWSE_MEDIA
            | MediaPlayerEntityFeature.MEDIA_ANNOUNCE
        )
        status = self._status()
        if status is not None and status.speaker_volume is not None:
            features |= MediaPlayerEntityFeature.VOLUME_SET
        return features

    @property
    def state(self) -> MediaPlayerState:
        status = self._status()
        if status is not None and status.powered is False:
            return MediaPlayerState.OFF
        return MediaPlayerState.PLAYING if self._speaking else MediaPlayerState.IDLE

    @property
    def volume_level(self) -> float | None:
        status = self._status()
        if status is None or status.speaker_volume is None:
            return None
        return max(0, min(100, status.speaker_volume)) / 100

    async def async_set_volume_level(self, volume: float) -> None:
        await self.async_run_command(
            self.device_client.async_set_speaker_volume(round(volume * 100)),
            f"set {self.name} volume",
        )

    async def async_play_media(
        self, media_type: MediaType | str, media_id: str, **kwargs: Any
    ) -> None:
        """Speak ``media_id`` (a media-source id or an http(s) URL)."""
        async with self._play_lock:
            self._speaking = True
            self.async_write_ha_state()
            try:
                await talk.speak(
                    self.hass,
                    self.device_client,
                    media_id,
                    max_seconds=MAX_SECONDS,
                    entity_id=self.entity_id,
                )
            finally:
                self._speaking = False
                self.async_write_ha_state()

    async def async_browse_media(
        self,
        media_content_type: MediaType | str | None = None,
        media_content_id: str | None = None,
    ) -> BrowseMedia:
        """The media browser, audio only."""
        return await media_source.async_browse_media(
            self.hass,
            media_content_id,
            content_filter=lambda item: item.media_content_type.startswith("audio/"),
        )
