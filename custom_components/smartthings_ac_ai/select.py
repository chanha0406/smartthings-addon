"""Select platform for SmartThings extra capabilities (mat mode, AC optional mode, dispenser, booster)."""

from __future__ import annotations

import logging
from typing import Any

from pysmartthings import Attribute, Capability, Command

from homeassistant.components.select import SelectEntity
from homeassistant.components.smartthings.entity import SmartThingsEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType

from . import get_smartthings_data_entries
from .base import SmartThingsExtraEntity, get_cap_attr_value, has_active_capability

_LOGGER = logging.getLogger(__name__)

# (component, capability, attr, options_attr, cmd, cast_int, suffix, label, icon)
_SELECT_SPECS: tuple[tuple[str, str, str, str, str, bool, str, str, str], ...] = (
    # 거실·침실 에어컨 옵션 모드 (무풍, 취침, 무풍취침, 저소음, 스마트 등)
    ("main", "custom.airConditionerOptionalMode", "acOptionalMode", "supportedAcOptionalMode", "setAcOptionalMode", False, "ac_optional_mode", "옵션 모드", "mdi:weather-windy"),
    # 거실 공기청정기 부스터 무드등 밝기 / 색온도
    ("booster", "samsungce.statefulLamp", "brightnessLevel", "supportedBrightnessLevel", "setBrightnessLevel", False, "booster_brightness", "부스터 밝기", "mdi:brightness-6"),
    ("booster", "samsungce.colorTemperature", "colorTemperature", "supportedColorTemperatures", "setColorTemperature", True, "booster_color_temp", "부스터 색온도", "mdi:thermometer-lines"),
    # 정수기 출수 모드 / 온수 온도
    ("main", "samsungce.waterDispenser", "mode", "supportedModes", "setMode", False, "water_mode", "출수 모드", "mdi:water"),
    ("main", "samsungce.waterDispenser", "hotTemperature", "supportedHotTemperatures", "setHotTemperature", True, "water_hot_temp", "온수 온도", "mdi:thermometer-high"),
    # 냉장고 실내 조명 밝기
    ("main", "samsungce.fridgeInteriorLighting", "brightnessLevel", "supportedBrightnessesLevels", "setBrightnessLevel", False, "fridge_light_brightness", "실내등 밝기", "mdi:brightness-5"),
    # 세탁건조기 건조 정도
    ("main", "custom.dryerDryLevel", "dryerDryLevel", "supportedDryerDryLevel", "setDryerDryLevel", False, "dryer_dry_level", "건조 정도", "mdi:tumble-dryer"),
    # 에어컨 알림음 크기
    ("main", "samsungce.airConditionerAudioFeedback", "volumeLevel", "supportedVolumeLevels", "setVolumeLevel", False, "ac_audio_feedback", "알림음 크기", "mdi:volume-high"),
    # 공기청정기(컴퓨터방) / 스틱청소기 / 인덕션 후드 조명
    ("main", "samsungce.lamp", "brightnessLevel", "supportedBrightnessLevel", "setBrightnessLevel", False, "lamp_brightness", "조명", "mdi:lightbulb-outline"),
    ("hood", "samsungce.lamp", "brightnessLevel", "supportedBrightnessLevel", "setBrightnessLevel", False, "hood_lamp_brightness", "후드 조명", "mdi:lightbulb-outline"),
    # TV / 스마트 모니터 화면 모드 / 사운드 모드 / 입력 소스
    ("main", "custom.picturemode", "pictureMode", "supportedPictureModes", "setPictureMode", False, "picture_mode", "화면 모드", "mdi:television-shimmer"),
    ("main", "custom.soundmode", "soundMode", "supportedSoundModes", "setSoundMode", False, "sound_mode", "사운드 모드", "mdi:surround-sound"),
    ("main", "samsungvd.mediaInputSource", "inputSource", "supportedInputSourcesMap", "setInputSource", False, "input_source", "입력 소스", "mdi:video-input-hdmi"),
)

# Capabilities whose set* command expects the "id" from a companion *Map attribute
# while the state attribute & UI options use the localized "name".
_OPTIONS_MAP_ATTR: dict[str, str] = {
    "custom.picturemode": "supportedPictureModesMap",
    "custom.soundmode": "supportedSoundModesMap",
}


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Set up SmartThings extra select entities."""
    entities: list[SelectEntity] = []
    for data in get_smartthings_data_entries(hass):
        for device in data.devices.values():
            label = device.device.label
            main_status = device.status.get("main", {})

            # Existing Navien mat warm/cool mode select (keep unique_id unchanged)
            if (
                Capability.MODE in main_status
                and Capability.FAN_SPEED not in main_status
                and Attribute.SUPPORTED_MODES in main_status[Capability.MODE]
            ):
                entities.append(SmartThingsModeSelect(data.client, device))

            # Generic custom capability selects
            for (
                comp,
                cap,
                attr,
                opts_attr,
                cmd,
                cast_int,
                suffix,
                ko_label,
                icon,
            ) in _SELECT_SPECS:
                if not has_active_capability(device, comp, cap, attr):
                    continue
                opts = get_cap_attr_value(device, comp, cap, opts_attr)
                if not isinstance(opts, list) or not opts:
                    continue
                entities.append(
                    SmartThingsExtraSelect(
                        data.client,
                        device,
                        comp,
                        cap,
                        attr,
                        opts_attr,
                        cmd,
                        cast_int,
                        suffix,
                        f"{label} {ko_label}",
                        icon,
                    )
                )

    if entities:
        async_add_entities(entities)
        _LOGGER.info("Added %d extra SmartThings selects", len(entities))


class SmartThingsModeSelect(SmartThingsEntity, SelectEntity):
    """Generic Capability.MODE select entity (e.g., Navien heating/cooling mat)."""

    _attr_name = "모드"
    _attr_icon = "mdi:sun-snowflake-variant"

    def __init__(self, client: Any, device: Any) -> None:
        super().__init__(client, device, {Capability.MODE})
        self._attr_unique_id = f"{device.device.device_id}_main_mode_select"

    @property
    def options(self) -> list[str]:
        if Capability.MODE not in self._internal_state:
            return []
        modes = self.get_attribute_value(Capability.MODE, Attribute.SUPPORTED_MODES)
        return list(modes) if isinstance(modes, list) else []

    @property
    def current_option(self) -> str | None:
        if Capability.MODE not in self._internal_state:
            return None
        return self.get_attribute_value(Capability.MODE, Attribute.MODE)

    async def async_select_option(self, option: str) -> None:
        await self.execute_device_command(
            Capability.MODE,
            Command.SET_MODE,
            argument=option,
        )


class SmartThingsExtraSelect(SmartThingsExtraEntity, SelectEntity):
    """Generic select backed by a SmartThings custom capability."""

    def __init__(
        self,
        client: Any,
        device: Any,
        component: str,
        cap_name: str,
        attr_name: str,
        options_attr: str,
        command: str,
        cast_int: bool,
        unique_suffix: str,
        display_name: str,
        icon: str,
    ) -> None:
        super().__init__(client, device, component, cap_name, unique_suffix, display_name)
        self._attr_key = attr_name
        self._options_key = options_attr
        self._command = command
        self._cast_int = cast_int
        self._attr_icon = icon

    @property
    def options(self) -> list[str]:
        raw = self._read_value(self._options_key)
        if not isinstance(raw, list):
            return []
        result: list[str] = []
        for item in raw:
            if isinstance(item, dict) and "id" in item:
                result.append(str(item["id"]))
            else:
                result.append(str(item))
        return result

    @property
    def current_option(self) -> str | None:
        val = self._read_value(self._attr_key)
        return str(val) if val is not None else None

    async def async_select_option(self, option: str) -> None:
        arg: Any = int(float(option)) if self._cast_int else option
        map_attr = _OPTIONS_MAP_ATTR.get(self._cap_name)
        if map_attr:
            raw_map = self._read_value(map_attr)
            if isinstance(raw_map, list):
                for item in raw_map:
                    if isinstance(item, dict) and item.get("name") == option and "id" in item:
                        arg = str(item["id"])
                        break
        await self._send_command(self._command, arg)
