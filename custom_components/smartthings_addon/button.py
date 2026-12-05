"""Button platform for SmartThings extra capabilities (doorlock unlock, sterilization, UV regen, IR remotes)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType

from . import get_smartthings_data_entries
from .base import (
    SmartThingsExtraEntity,
    has_active_capability,
    is_capability_disabled,
    is_component_disabled,
)

_LOGGER = logging.getLogger(__name__)

# (component, capability, check_attr, command, suffix, label, icon)
_BUTTON_SPECS: tuple[tuple[str, str, str | None, str, str, str, str], ...] = (
    # 현관문 원격 열기 (삼성 SDS 도어락)
    ("main", "absoluteweather46907.lock", None, "unlock", "doorlock_unlock", "원격 열기", "mdi:door-open"),
    # 정수기 살균 시작 / 중지
    ("main", "samsungce.waterSterilizationOperatingState", "maxOperationTime", "start", "sterilize_start", "살균 시작", "mdi:water-check"),
    ("main", "samsungce.waterSterilizationOperatingState", "maxOperationTime", "stop", "sterilize_stop", "살균 중지", "mdi:water-off"),
    # 공기청정기 UV 필터 재생 시작 / 중지
    ("main", "samsungce.filterUvRegeneration", "operatingState", "start", "uv_regen_start", "UV 필터 재생 시작", "mdi:weather-sunny"),
    ("main", "samsungce.filterUvRegeneration", "operatingState", "stop", "uv_regen_stop", "UV 필터 재생 중지", "mdi:weather-sunny-off"),
    # 스틱 청소기 청정스테이션 먼지통 비우기 시작 / 중지
    ("main", "samsungce.stickCleanerDustbinStatus", "operatingState", "startEmptying", "dustbin_empty_start", "먼지통 비우기 시작", "mdi:delete-empty"),
    ("main", "samsungce.stickCleanerDustbinStatus", "operatingState", "stopEmptying", "dustbin_empty_stop", "먼지통 비우기 중지", "mdi:delete-off"),
    # 에어컨 자동 건조 시작 / 중지
    ("main", "samsungce.airConditionerAutoDry", "operatingState", "start", "auto_dry_start", "자동 건조 시작", "mdi:fan-auto"),
    ("main", "samsungce.airConditionerAutoDry", "operatingState", "stop", "auto_dry_stop", "자동 건조 중지", "mdi:fan-off"),
    ("main", "custom.autoCleaningMode", "operatingState", "setOperatingState", "auto_clean_start", "자동 세척 시작", "mdi:play", "autoClean"),
    ("main", "custom.autoCleaningMode", "operatingState", "stop", "auto_clean_stop", "자동 세척 중지", "mdi:stop"),
    ("main", "samsungce.selfCheck", "status", "startSelfCheck", "self_check_start", "자가진단 시작", "mdi:stethoscope"),
    ("main", "samsungce.selfCheck", "status", "cancelSelfCheck", "self_check_cancel", "자가진단 취소", "mdi:close"),
    ("main", "custom.dustFilter", "dustFilterStatus", "resetDustFilter", "dust_filter_reset", "먼지 필터 초기화", "mdi:air-filter"),
    ("main", "custom.welcomeCareMode", "welcomeCareMode", "turnWelcomeCareOn", "welcome_care_on", "웰컴 케어 켜기", "mdi:weather-windy"),
    ("main", "custom.periodicSensing", "periodicSensing", "triggerManualSensing", "periodic_sensing_now", "지금 감지", "mdi:radar"),
    ("main", "samsungce.audioVolumeLevel", "volumeLevel", "volumeUp", "audio_volume_up", "알림 음량 올리기", "mdi:volume-plus"),
    ("main", "samsungce.audioVolumeLevel", "volumeLevel", "volumeDown", "audio_volume_down", "알림 음량 내리기", "mdi:volume-minus"),
)

# Friendly Korean labels & icons for Galaxy Home Mini IR_OCF stateless*Button values
_IR_BUTTON_LABELS: dict[str, tuple[str, str]] = {
    "powerToggle": ("전원", "mdi:power"),
    "powerOn": ("전원 켜기", "mdi:power-on"),
    "powerOff": ("전원 끄기", "mdi:power-off"),
    "fanspeed": ("풍속", "mdi:fan"),
    "fanspeedUp": ("풍속 올리기", "mdi:fan-plus"),
    "fanspeedDown": ("풍속 내리기", "mdi:fan-minus"),
    "rotate": ("회전", "mdi:sync"),
    "timer": ("타이머", "mdi:timer-outline"),
    "volumeUp": ("볼륨 올리기", "mdi:volume-plus"),
    "volumeDown": ("볼륨 내리기", "mdi:volume-minus"),
    "mute": ("음소거", "mdi:volume-mute"),
    "channelUp": ("채널 올리기", "mdi:chevron-up"),
    "channelDown": ("채널 내리기", "mdi:chevron-down"),
    "temperatureUp": ("온도 올리기", "mdi:thermometer-plus"),
    "temperatureDown": ("온도 내리기", "mdi:thermometer-minus"),
    "mode": ("모드", "mdi:tune"),
}


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Set up extra SmartThings buttons."""
    entities: list[ButtonEntity] = []
    for data in get_smartthings_data_entries(hass):
        for device in data.devices.values():
            for spec in _BUTTON_SPECS:
                comp, cap, check_attr, cmd, suffix, ko_label, icon, *extra = spec
                argument = extra[0] if extra else None
                if not has_active_capability(device, comp, cap, check_attr):
                    continue
                entities.append(
                    SmartThingsExtraButton(
                        data.client,
                        device,
                        comp,
                        cap,
                        cmd,
                        suffix,
                        ko_label,
                        icon,
                        argument=argument,
                    )
                )

            # Dynamic discovery for Galaxy Home Mini IR_OCF stateless*Button capabilities
            for comp, comp_status in device.status.items():
                if comp != "main" and is_component_disabled(device, comp):
                    continue
                seen_ir: set[str] = set()
                for cap_key, cap_dict in comp_status.items():
                    cap_str = getattr(cap_key, "value", str(cap_key))
                    if not (cap_str.startswith("stateless") and cap_str.endswith("Button")):
                        continue
                    if is_capability_disabled(device, comp, cap_str):
                        continue
                    for attr_key, status_obj in cap_dict.items():
                        attr_str = getattr(attr_key, "value", str(attr_key))
                        if not (attr_str.startswith("available") and attr_str.endswith("Buttons")):
                            continue
                        buttons = getattr(status_obj, "value", None)
                        if not isinstance(buttons, list):
                            continue
                        for btn_name in buttons:
                            if not isinstance(btn_name, str) or not btn_name:
                                continue
                            dedup_key = f"{cap_str}:{btn_name}"
                            if dedup_key in seen_ir:
                                continue
                            seen_ir.add(dedup_key)
                            ko_label, icon = _IR_BUTTON_LABELS.get(
                                btn_name, (btn_name, "mdi:remote")
                            )
                            entities.append(
                                SmartThingsExtraButton(
                                    data.client,
                                    device,
                                    comp,
                                    cap_str,
                                    "setButton",
                                    f"ir_{btn_name}",
                                    ko_label,
                                    icon,
                                    argument=btn_name,
                                )
                            )
    if entities:
        async_add_entities(entities)
        _LOGGER.info("Added %d extra SmartThings buttons", len(entities))


class SmartThingsExtraButton(SmartThingsExtraEntity, ButtonEntity):
    """Button triggering a SmartThings custom command."""

    def __init__(
        self,
        client: Any,
        device: Any,
        component: str,
        cap_name: str,
        command: str,
        unique_suffix: str,
        display_name: str,
        icon: str,
        argument: Any = None,
    ) -> None:
        super().__init__(client, device, component, cap_name, unique_suffix, display_name)
        self._command = command
        self._argument = argument
        self._attr_icon = icon

    async def async_press(self) -> None:
        await self._send_command(self._command, self._argument)
