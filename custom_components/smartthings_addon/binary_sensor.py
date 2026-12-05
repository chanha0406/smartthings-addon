"""Binary sensor platform for SmartThings extra capabilities (e.g., cooktop pan detection)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType

from . import get_smartthings_data_entries
from .base import SmartThingsExtraEntity, has_active_capability

_LOGGER = logging.getLogger(__name__)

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
    """Set up extra SmartThings binary sensors."""
    entities: list[BinarySensorEntity] = []
    for data in get_smartthings_data_entries(hass):
        for device in data.devices.values():
            label = device.device.label
            for comp_id in ("burner-01", "burner-02", "burner-03", "burner-04"):
                if has_active_capability(
                    device, comp_id, "samsungce.cooktopPanDetection", "detected"
                ):
                    bname = _BURNER_LABELS[comp_id]
                    entities.append(
                        SmartThingsCooktopPanBinarySensor(
                            data.client,
                            device,
                            comp_id,
                            f"{label} {bname} 냄비 감지",
                        )
                    )
    if entities:
        async_add_entities(entities)
        _LOGGER.info("Added %d extra SmartThings binary_sensors", len(entities))


class SmartThingsCooktopPanBinarySensor(SmartThingsExtraEntity, BinarySensorEntity):
    """Cooktop burner pan detection binary sensor."""

    _attr_icon = "mdi:pot-steam"

    def __init__(
        self, client: Any, device: Any, component: str, display_name: str
    ) -> None:
        super().__init__(
            client,
            device,
            component,
            "samsungce.cooktopPanDetection",
            "pan_detected",
            display_name,
        )

    @property
    def is_on(self) -> bool | None:
        val = self._read_value("detected")
        return bool(val) if val is not None else None
