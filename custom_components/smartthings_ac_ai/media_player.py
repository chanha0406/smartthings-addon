"""Media player platform for SmartThings audio speakers (e.g., Galaxy Home Mini)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType

from . import get_smartthings_data_entries
from .base import find_capability_key, get_cap_attr_value, has_active_capability

_LOGGER = logging.getLogger(__name__)

_PLAYBACK_STATE_MAP = {
    "playing": MediaPlayerState.PLAYING,
    "paused": MediaPlayerState.PAUSED,
    "stopped": MediaPlayerState.IDLE,
    "buffering": MediaPlayerState.BUFFERING,
}


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Set up SmartThings speaker media players (e.g., Galaxy Home Mini)."""
    entities: list[MediaPlayerEntity] = []
    for data in get_smartthings_data_entries(hass):
        for device in data.devices.values():
            # Skip TVs / monitors (they have tvChannel or samsungvd.mediaInputSource)
            if has_active_capability(device, "main", "tvChannel") or has_active_capability(
                device, "main", "samsungvd.mediaInputSource"
            ):
                continue
            if not (
                has_active_capability(device, "main", "audioVolume", "volume")
                and has_active_capability(device, "main", "mediaPlayback", "playbackStatus")
            ):
                continue
            entities.append(SmartThingsSpeakerMediaPlayer(data.client, device))
    if entities:
        async_add_entities(entities)
        _LOGGER.info("Added %d SmartThings speaker media players", len(entities))


class SmartThingsSpeakerMediaPlayer(MediaPlayerEntity):
    """Media player for SmartThings OCF speakers such as Galaxy Home Mini."""

    _attr_has_entity_name = False
    _attr_should_poll = False
    _attr_device_class = MediaPlayerDeviceClass.SPEAKER
    _attr_supported_features = (
        MediaPlayerEntityFeature.VOLUME_SET
        | MediaPlayerEntityFeature.VOLUME_STEP
        | MediaPlayerEntityFeature.VOLUME_MUTE
        | MediaPlayerEntityFeature.PLAY
        | MediaPlayerEntityFeature.PAUSE
        | MediaPlayerEntityFeature.STOP
        | MediaPlayerEntityFeature.NEXT_TRACK
        | MediaPlayerEntityFeature.PREVIOUS_TRACK
    )

    def __init__(self, client: Any, device: Any) -> None:
        self._client = client
        self._device = device
        self._attr_name = device.device.label
        self._attr_unique_id = f"{device.device.device_id}_main_speaker_media_player"
        self._attr_device_info = DeviceInfo(
            identifiers={("smartthings", device.device.device_id)},
        )
        self._attr_available = getattr(device, "online", True)
        self._cache: dict[tuple[str, str], Any] = {}

    def _cap_key(self, cap_name: str) -> Any:
        comp_status = self._device.status.get("main", {})
        return find_capability_key(comp_status, cap_name) or cap_name

    def _read(self, cap_name: str, attr_name: str) -> Any:
        if (cap_name, attr_name) in self._cache:
            return self._cache[(cap_name, attr_name)]
        return get_cap_attr_value(self._device, "main", cap_name, attr_name)

    async def _cmd(self, cap_name: str, command: str, argument: Any = None) -> None:
        kwargs: dict[str, Any] = {}
        if argument is not None:
            kwargs["argument"] = argument
        await self._client.execute_device_command(
            self._device.device.device_id,
            self._cap_key(cap_name),
            command,
            "main",
            **kwargs,
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        for cap_name in ("audioVolume", "audioMute", "mediaPlayback"):
            cap_key = self._cap_key(cap_name)
            self.async_on_remove(
                self._client.add_device_capability_event_listener(
                    self._device.device.device_id,
                    "main",
                    cap_key,
                    lambda ev, c=cap_name: self._handle_event(c, ev),
                )
            )
        self.async_on_remove(
            self._client.add_device_availability_event_listener(
                self._device.device.device_id,
                self._handle_availability,
            )
        )

    def _handle_event(self, cap_name: str, event: Any) -> None:
        attr = getattr(event, "attribute", None)
        attr_str = getattr(attr, "value", attr)
        if attr_str is not None:
            self._cache[(cap_name, str(attr_str))] = getattr(event, "value", None)
        self.async_write_ha_state()

    def _handle_availability(self, event: Any) -> None:
        status = getattr(event, "status", None)
        status_str = getattr(status, "value", str(status))
        self._attr_available = str(status_str).upper() == "ONLINE"
        self.async_write_ha_state()

    @property
    def state(self) -> MediaPlayerState | None:
        raw = self._read("mediaPlayback", "playbackStatus")
        return _PLAYBACK_STATE_MAP.get(str(raw), MediaPlayerState.IDLE) if raw else MediaPlayerState.IDLE

    @property
    def volume_level(self) -> float | None:
        vol = self._read("audioVolume", "volume")
        if vol is None:
            return None
        try:
            return max(0.0, min(1.0, float(vol) / 100.0))
        except (TypeError, ValueError):
            return None

    @property
    def is_volume_muted(self) -> bool | None:
        mute = self._read("audioMute", "mute")
        return mute == "muted" if mute is not None else None

    async def async_set_volume_level(self, volume: float) -> None:
        await self._cmd("audioVolume", "setVolume", int(round(volume * 100)))

    async def async_volume_up(self) -> None:
        await self._cmd("audioVolume", "volumeUp")

    async def async_volume_down(self) -> None:
        await self._cmd("audioVolume", "volumeDown")

    async def async_mute_volume(self, mute: bool) -> None:
        await self._cmd("audioMute", "mute" if mute else "unmute")

    async def async_media_play(self) -> None:
        await self._cmd("mediaPlayback", "play")

    async def async_media_pause(self) -> None:
        await self._cmd("mediaPlayback", "pause")

    async def async_media_stop(self) -> None:
        await self._cmd("mediaPlayback", "stop")

    async def async_media_next_track(self) -> None:
        await self._cmd("mediaTrackControl", "nextTrack")

    async def async_media_previous_track(self) -> None:
        await self._cmd("mediaTrackControl", "previousTrack")
