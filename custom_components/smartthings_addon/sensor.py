"""Sensor platform for SmartThings extra capabilities across all devices."""

from __future__ import annotations

import logging
from typing import Any

from pysmartthings import Attribute, Capability

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.components.smartthings.entity import SmartThingsEntity
from homeassistant.const import PERCENTAGE, UnitOfEnergy, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType

from . import get_smartthings_data_entries
from .base import SmartThingsExtraEntity, get_cap_attr_value, has_active_capability

_LOGGER = logging.getLogger(__name__)

# (component, capability, attribute, suffix, label, unit, device_class, state_class, icon)
_SENSOR_SPECS: tuple[tuple[str, str, str, str, str, str | None, SensorDeviceClass | None, SensorStateClass | None, str], ...] = (
    # 현관문 잠금 상태
    ("main", "absoluteweather46907.lockstaterelease", "lock", "doorlock_state", "잠금 상태", None, None, None, "mdi:door-closed-lock"),
    # 세탁건조기 세제/유연제 잔량, 진행률, 남은 시간
    ("main", "samsungce.detergentState", "remainingAmount", "detergent_remaining", "세제 잔량", "mL", None, SensorStateClass.MEASUREMENT, "mdi:bottle-tonic"),
    ("main", "samsungce.softenerState", "remainingAmount", "softener_remaining", "유연제 잔량", "mL", None, SensorStateClass.MEASUREMENT, "mdi:bottle-tonic-outline"),
    ("main", "samsungce.washerOperatingState", "washingProgress", "washing_progress", "세탁 진행률", PERCENTAGE, None, SensorStateClass.MEASUREMENT, "mdi:washing-machine"),
    ("main", "samsungce.washerOperatingState", "dryingProgress", "drying_progress", "건조 진행률", PERCENTAGE, None, SensorStateClass.MEASUREMENT, "mdi:tumble-dryer"),
    ("main", "samsungce.washerOperatingState", "remainingTime", "washer_remaining_time", "남은 시간", UnitOfTime.MINUTES, SensorDeviceClass.DURATION, SensorStateClass.MEASUREMENT, "mdi:timer-sand"),
    # 에어컨 / 냉장고 먼지 필터 & 자동 건조
    ("main", "custom.dustFilter", "dustFilterUsage", "dust_filter_usage", "먼지 필터 사용률", PERCENTAGE, None, SensorStateClass.MEASUREMENT, "mdi:air-filter"),
    ("main", "samsungce.airConditionerAutoDry", "operatingState", "auto_dry_state", "자동 건조 상태", None, None, None, "mdi:fan-auto"),
    ("main", "samsungce.airConditionerAutoDry", "progress", "auto_dry_progress", "자동 건조 진행률", PERCENTAGE, None, SensorStateClass.MEASUREMENT, "mdi:progress-clock"),
    # 공기청정기 집진/탈취 필터 & UV 재생 상태
    ("main", "samsungce.dustCollectorFilter", "dustCollectorFilterUsage", "dust_collector_filter_usage", "집진 필터 사용률", PERCENTAGE, None, SensorStateClass.MEASUREMENT, "mdi:air-filter"),
    ("main", "custom.deodorFilter", "deodorFilterUsage", "deodor_filter_usage", "탈취 필터 사용률", PERCENTAGE, None, SensorStateClass.MEASUREMENT, "mdi:air-filter"),
    ("main", "samsungce.filterUvRegeneration", "operatingState", "uv_regen_state", "UV 필터 재생 상태", None, None, None, "mdi:weather-sunny"),
    # 에어드레서 남은 시간 / 진행률 / 미세먼지 필터
    ("main", "custom.steamClosetOperatingState", "remainingTime", "steam_remaining_time", "남은 시간", UnitOfTime.MINUTES, SensorDeviceClass.DURATION, SensorStateClass.MEASUREMENT, "mdi:timer-sand"),
    ("main", "custom.steamClosetOperatingState", "progress", "steam_progress", "진행률", PERCENTAGE, None, SensorStateClass.MEASUREMENT, "mdi:hanger"),
    ("main", "custom.veryFineDustFilter", "veryFineDustFilterUsage", "very_fine_dust_filter_usage", "미세먼지 필터 사용률", PERCENTAGE, None, SensorStateClass.MEASUREMENT, "mdi:air-filter"),
    # 오븐 진행률 / 동작 시간
    ("main", "samsungce.ovenOperatingState", "progress", "oven_progress", "진행률", PERCENTAGE, None, SensorStateClass.MEASUREMENT, "mdi:stove"),
    ("main", "samsungce.ovenOperatingState", "operationTime", "oven_operation_time", "동작 시간", None, None, None, "mdi:timer-outline"),
    # 냉장고 이번 달 소비전력
    ("main", "samsungce.energyManagement", "thisMonthEnergyConsumption", "month_energy", "이번 달 소비전력", UnitOfEnergy.WATT_HOUR, SensorDeviceClass.ENERGY, SensorStateClass.TOTAL_INCREASING, "mdi:lightning-bolt"),
    # 정수기 살균 남은 시간 / 다음 예약
    ("main", "samsungce.waterSterilizationOperatingState", "remainingTime", "sterilize_remaining", "살균 남은 시간", UnitOfTime.MINUTES, SensorDeviceClass.DURATION, SensorStateClass.MEASUREMENT, "mdi:water-check"),
    ("main", "samsungce.waterSterilizationSchedule", "scheduledTime", "sterilize_scheduled", "다음 살균 예약", None, None, None, "mdi:calendar-clock"),
    # 스틱 청소기 상태 & 클린스테이션 UV 살균 / 먼지봉투
    ("main", "samsungce.stickCleanerStickStatus", "status", "stick_status", "상태", None, None, None, "mdi:vacuum"),
    ("station", "samsungce.cleanStationUvCleaning", "operatingState", "uv_cleaning_state", "UV 살균 상태", None, None, None, "mdi:weather-sunny"),
    ("station", "samsungce.cleanStationUvCleaning", "remainingTime", "uv_cleaning_remaining", "UV 살균 남은 시간", UnitOfTime.MINUTES, SensorDeviceClass.DURATION, SensorStateClass.MEASUREMENT, "mdi:timer-sand"),
    ("station", "samsungce.stickCleanerDustBag", "usage", "dustbag_usage", "먼지봉투 사용량", None, None, SensorStateClass.MEASUREMENT, "mdi:sack"),
    ("station", "samsungce.stickCleanerDustBag", "status", "dustbag_status", "먼지봉투 상태", None, None, None, "mdi:sack-percent"),
    # 공기청정기(컴퓨터방) 필터 사용시간
    ("main", "custom.filterUsageTime", "usageTime", "filter_usage_time", "필터 사용시간", UnitOfTime.HOURS, SensorDeviceClass.DURATION, SensorStateClass.MEASUREMENT, "mdi:air-filter"),
)

_BURNER_LABELS = {
    "burner-01": "화구1",
    "burner-02": "화구2",
    "burner-03": "화구3",
    "burner-04": "화구4",
}


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Set up extra SmartThings sensors."""
    entities: list[SensorEntity] = []
    for data in get_smartthings_data_entries(hass):
        for device in data.devices.values():
            label = device.device.label
            main_status = device.status.get("main", {})

            # Existing TioramXS filter life sensor (keep unique_id unchanged)
            filter_state = main_status.get(Capability.FILTER_STATE)
            if filter_state and Attribute.FILTER_LIFE_REMAINING in filter_state:
                entities.append(SmartThingsFilterLifeSensor(data.client, device))

            # Generic custom capability sensors
            for (
                comp,
                cap,
                attr,
                suffix,
                ko_label,
                unit,
                dev_cls,
                state_cls,
                icon,
            ) in _SENSOR_SPECS:
                if not has_active_capability(device, comp, cap, attr):
                    continue
                if get_cap_attr_value(device, comp, cap, attr) is None:
                    continue
                entities.append(
                    SmartThingsExtraSensor(
                        data.client,
                        device,
                        comp,
                        cap,
                        attr,
                        suffix,
                        f"{label} {ko_label}",
                        unit,
                        dev_cls,
                        state_cls,
                        icon,
                    )
                )

            # Cooktop burners: residual heat & countdown timer
            for comp_id, bname in _BURNER_LABELS.items():
                if (
                    has_active_capability(
                        device, comp_id, "samsungce.surfaceResidualHeat", "surfaceResidualHeat"
                    )
                    and get_cap_attr_value(
                        device, comp_id, "samsungce.surfaceResidualHeat", "surfaceResidualHeat"
                    )
                    is not None
                ):
                    entities.append(
                        SmartThingsExtraSensor(
                            data.client,
                            device,
                            comp_id,
                            "samsungce.surfaceResidualHeat",
                            "surfaceResidualHeat",
                            "residual_heat",
                            f"{label} {bname} 잔열",
                            None,
                            None,
                            None,
                            "mdi:fire-alert",
                        )
                    )
                if (
                    has_active_capability(
                        device, comp_id, "samsungce.countDownTimer", "currentValue"
                    )
                    and get_cap_attr_value(
                        device, comp_id, "samsungce.countDownTimer", "currentValue"
                    )
                    is not None
                ):
                    entities.append(
                        SmartThingsExtraSensor(
                            data.client,
                            device,
                            comp_id,
                            "samsungce.countDownTimer",
                            "currentValue",
                            "countdown_timer",
                            f"{label} {bname} 타이머",
                            UnitOfTime.SECONDS,
                            SensorDeviceClass.DURATION,
                            SensorStateClass.MEASUREMENT,
                            "mdi:timer-outline",
                        )
                    )

    if entities:
        async_add_entities(entities)
        _LOGGER.info("Added %d extra SmartThings sensors", len(entities))


class SmartThingsFilterLifeSensor(SmartThingsEntity, SensorEntity):
    """Filter life remaining sensor from SmartThings Capability.FILTER_STATE."""

    _attr_name = "필터 수명"
    _attr_icon = "mdi:air-filter"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, client: Any, device: Any) -> None:
        super().__init__(client, device, {Capability.FILTER_STATE})
        self._attr_unique_id = f"{device.device.device_id}_main_filter_life_remaining"

    @property
    def native_value(self) -> int | float | None:
        if Capability.FILTER_STATE not in self._internal_state:
            return None
        return self.get_attribute_value(
            Capability.FILTER_STATE, Attribute.FILTER_LIFE_REMAINING
        )


class SmartThingsExtraSensor(SmartThingsExtraEntity, SensorEntity):
    """Generic sensor backed by a SmartThings custom capability attribute."""

    def __init__(
        self,
        client: Any,
        device: Any,
        component: str,
        cap_name: str,
        attr_name: str,
        unique_suffix: str,
        display_name: str,
        unit: str | None,
        device_class: SensorDeviceClass | None,
        state_class: SensorStateClass | None,
        icon: str,
    ) -> None:
        super().__init__(client, device, component, cap_name, unique_suffix, display_name)
        self._attr_key = attr_name
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_state_class = state_class
        self._attr_icon = icon

    @property
    def native_value(self) -> Any:
        return self._read_value(self._attr_key)
