"""Number platform for SmartThings extra capabilities (e.g., water purifier dispense amount)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType

from . import get_smartthings_data_entries
from .base import SmartThingsExtraEntity, get_cap_attr_value, has_active_capability

_LOGGER = logging.getLogger(__name__)


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Set up extra SmartThings numbers."""
    entities: list[NumberEntity] = []
    for data in get_smartthings_data_entries(hass):
        for device in data.devices.values():
            if has_active_capability(
                device, "main", "samsungce.waterDispenser", "amount"
            ) and get_cap_attr_value(
                device, "main", "samsungce.waterDispenser", "amount"
            ) is not None:
                entities.append(
                    SmartThingsWaterAmountNumber(
                        data.client,
                        device,
                        f"{device.device.label} 출수량",
                    )
                )
    if entities:
        async_add_entities(entities)
        _LOGGER.info("Added %d extra SmartThings numbers", len(entities))


class SmartThingsWaterAmountNumber(SmartThingsExtraEntity, NumberEntity):
    """Water purifier dispense amount control (cc/mL)."""

    _attr_icon = "mdi:cup-water"
    _attr_native_unit_of_measurement = "mL"
    _attr_mode = NumberMode.BOX

    def __init__(self, client: Any, device: Any, display_name: str) -> None:
        super().__init__(
            client,
            device,
            "main",
            "samsungce.waterDispenser",
            "water_amount",
            display_name,
        )

    @property
    def native_min_value(self) -> float:
        val = self._read_value("minSupportedAmount")
        return float(val) if val is not None else 50.0

    @property
    def native_max_value(self) -> float:
        val = self._read_value("maxSupportedAmount")
        return float(val) if val is not None else 2000.0

    @property
    def native_step(self) -> float:
        val = self._read_value("amountResolution")
        return float(val) if val is not None else 10.0

    @property
    def native_value(self) -> float | None:
        val = self._read_value("amount")
        return float(val) if val is not None else None

    async def async_set_native_value(self, value: float) -> None:
        await self._send_command("setAmount", int(round(value)))
