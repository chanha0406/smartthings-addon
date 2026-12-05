"""Switch platform for SmartThings extra capabilities (purifier LED/display, water locks, fridge options)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType

from . import get_smartthings_data_entries
from .base import SmartThingsExtraEntity, get_cap_attr_value, has_active_capability

_LOGGER = logging.getLogger(__name__)

# (component, capability, attribute, on_val, on_cmd, on_arg, off_cmd, off_arg, suffix, label, icon)
_SWITCH_SPECS: tuple[tuple[str, str, str, Any, str, Any, str, Any, str, str, str], ...] = (
    # 공기청정기 디스플레이 / 무드등 / 공기순환 / 부스터 무드등
    ("main", "samsungce.airPurifierDisplay", "display", "on", "on", None, "off", None, "display", "디스플레이", "mdi:monitor"),
    ("main", "samsungce.airPurifierLighting", "lighting", "on", "on", None, "off", None, "lighting", "무드등", "mdi:lightbulb-outline"),
    ("main", "samsungce.airCirculationMode", "airCirculationMode", "on", "setAirCirculationMode", "on", "setAirCirculationMode", "off", "air_circulation", "공기순환", "mdi:fan"),
    ("booster", "samsungce.statefulLamp", "switch", "on", "on", None, "off", None, "booster_lamp", "부스터 무드등", "mdi:lamp"),
    # 정수기 온수 / 냉수 잠금
    ("main", "samsungce.waterPurifierHotWaterLock", "waterPurifierHotWaterLock", "locked", "lock", None, "unlock", None, "hot_water_lock", "온수 잠금", "mdi:lock"),
    ("main", "samsungce.waterPurifierColdWaterLock", "waterPurifierColdWaterLock", "locked", "lock", None, "unlock", None, "cold_water_lock", "냉수 잠금", "mdi:lock-outline"),
    # 냉장고 제빙기 야간모드 / UV 탈취 / 야간 조명 / 파워 냉장·냉동 / 문 열림 알림음
    ("main", "samsungce.icemakerNightMode", "icemakerNightMode", "on", "on", None, "off", None, "icemaker_night_mode", "제빙기 야간모드", "mdi:snowflake-off"),
    ("main", "samsungce.uvDeodorizing", "uvDeodorizing", "on", "on", None, "off", None, "uv_deodorizing", "UV 탈취", "mdi:weather-sunny"),
    ("main", "samsungce.fridgeInteriorLighting", "nightLight", "on", "setNightLight", "on", "setNightLight", "off", "fridge_night_light", "야간 조명", "mdi:lightbulb-night"),
    ("main", "samsungce.powerCool", "activated", True, "activate", None, "deactivate", None, "power_cool", "파워 냉장", "mdi:snowflake"),
    ("main", "samsungce.powerFreeze", "activated", True, "activate", None, "deactivate", None, "power_freeze", "파워 냉동", "mdi:snowflake-variant"),
    ("main", "samsungce.doorAlarm", "doorAlarm", "on", "on", None, "off", None, "door_alarm", "문 열림 알림음", "mdi:bell-ring-outline"),
    # 에어드레서 보관 모드 (Keep Fresh)
    ("main", "samsungce.steamClosetKeepFreshMode", "status", "on", "on", None, "off", None, "keep_fresh", "보관 모드", "mdi:hanger"),
    # 세탁건조기 구김 방지 / 버블 불림
    ("main", "custom.dryerWrinklePrevent", "dryerWrinklePrevent", "on", "setDryerWrinklePrevent", "on", "setDryerWrinklePrevent", "off", "wrinkle_prevent", "구김 방지", "mdi:iron-outline"),
    ("main", "samsungce.washerBubbleSoak", "status", "on", "on", None, "off", None, "bubble_soak", "버블 불림", "mdi:chart-bubble"),
    # 에어컨 자동 건조 설정
    ("main", "samsungce.airConditionerAutoDry", "autoDryEnabled", True, "enableAutoDry", None, "disableAutoDry", None, "auto_dry_enabled", "자동 건조", "mdi:fan-auto"),
    # 에어컨 탈취 / 굿슬립 화면 / 원격 공기 데이터
    ("main", "custom.airConditionerOdorController", "notificationEnabled", "on", "setNotificationEnabled", "on", "setNotificationEnabled", "off", "odor_notify", "탈취 알림", "mdi:bell-outline"),
    ("main", "custom.airConditionerOdorController", "airConditionerOdorControllerState", "on", "setAirConditionerOdorControllerState", "on", "setAirConditionerOdorControllerState", "off", "odor_state", "탈취", "mdi:scent"),
    ("main", "samsungce.aiGoodSleep", "displayNightMode", "on", "setDisplayNightMode", "on", "setDisplayNightMode", "off", "good_sleep_display", "굿슬립 화면 야간모드", "mdi:theme-light-dark"),
    ("main", "samsungce.remoteAirDataControl", "status", "on", "setStatus", "on", "setStatus", "off", "remote_air_data", "원격 공기 데이터", "mdi:cloud-sync"),
    # 공기청정기 주기 감지 / 어린이 잠금 / 냉장고 정온 / TV 음소거
    ("main", "custom.periodicSensing", "periodicSensing", "on", "periodicSensingOn", None, "periodicSensingOff", None, "periodic_sensing_switch", "주기 감지", "mdi:radar"),
    ("main", "samsungce.kidsLockControl", "lockState", "locked", "lock", None, "unlock", None, "kids_lock", "어린이 잠금", "mdi:lock"),
    ("main", "samsungce.hybridPreciseCooling", "hybridPreciseCooling", "on", "on", None, "off", None, "hybrid_precise_cooling", "하이브리드 정온", "mdi:snowflake"),
    ("main", "samsungce.aiPreciseCooling", "aiPreciseCooling", "on", "on", None, "off", None, "ai_precise_cooling", "AI 정온", "mdi:snowflake-thermometer"),
    ("main", "audioMute", "mute", "muted", "mute", None, "unmute", None, "audio_mute", "음소거", "mdi:volume-mute"),
)


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Set up extra SmartThings switches."""
    entities: list[SwitchEntity] = []
    for data in get_smartthings_data_entries(hass):
        for device in data.devices.values():
            for (
                comp,
                cap,
                attr,
                on_val,
                on_cmd,
                on_arg,
                off_cmd,
                off_arg,
                suffix,
                ko_label,
                icon,
            ) in _SWITCH_SPECS:
                if not has_active_capability(device, comp, cap, attr):
                    continue
                if get_cap_attr_value(device, comp, cap, attr) is None:
                    continue
                entities.append(
                    SmartThingsExtraSwitch(
                        data.client,
                        device,
                        comp,
                        cap,
                        attr,
                        on_val,
                        on_cmd,
                        on_arg,
                        off_cmd,
                        off_arg,
                        suffix,
                        ko_label,
                        icon,
                    )
                )
    if entities:
        async_add_entities(entities)
        _LOGGER.info("Added %d extra SmartThings switches", len(entities))


class SmartThingsExtraSwitch(SmartThingsExtraEntity, SwitchEntity):
    """Generic switch backed by a SmartThings custom capability."""

    def __init__(
        self,
        client: Any,
        device: Any,
        component: str,
        cap_name: str,
        attr_name: str,
        on_val: str,
        on_cmd: str,
        on_arg: Any,
        off_cmd: str,
        off_arg: Any,
        unique_suffix: str,
        display_name: str,
        icon: str,
    ) -> None:
        super().__init__(client, device, component, cap_name, unique_suffix, display_name)
        self._attr_name_key = attr_name
        self._on_val = on_val
        self._on_cmd = on_cmd
        self._on_arg = on_arg
        self._off_cmd = off_cmd
        self._off_arg = off_arg
        self._attr_icon = icon

    @property
    def is_on(self) -> bool | None:
        val = self._read_value(self._attr_name_key)
        return val == self._on_val if val is not None else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._send_command(self._on_cmd, self._on_arg)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._send_command(self._off_cmd, self._off_arg)
