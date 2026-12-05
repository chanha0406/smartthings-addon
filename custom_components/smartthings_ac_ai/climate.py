"""Climate platform for SmartThings multi-zone heating/cooling mats (e.g., Navien EMW750)."""

from __future__ import annotations

import logging
from typing import Any

from pysmartthings import Attribute, Capability, Command

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.components.smartthings.entity import SmartThingsEntity
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType

from . import get_smartthings_data_entries

_LOGGER = logging.getLogger(__name__)

_COMPONENT_LABELS = {
    "Left": "좌측",
    "Right": "우측",
}


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Set up climate entities for SmartThings mat sub-components (Left/Right)."""
    entities: list[ClimateEntity] = []
    for data in get_smartthings_data_entries(hass):
        for device in data.devices.values():
            for comp_id, comp_status in device.status.items():
                if comp_id == "main":
                    continue
                if (
                    Capability.SWITCH in comp_status
                    and Capability.TEMPERATURE_SETPOINT in comp_status
                ):
                    entities.append(
                        SmartThingsMatZoneClimate(data.client, device, comp_id)
                    )
                    _LOGGER.info(
                        "Added SmartThings mat climate for %s [%s] (%s)",
                        device.device.label,
                        comp_id,
                        device.device.device_id,
                    )
    if entities:
        async_add_entities(entities)


class SmartThingsMatZoneClimate(SmartThingsEntity, ClimateEntity, RestoreEntity):
    """Climate entity for a heating/cooling mat zone (Left/Right)."""

    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_target_temperature_step = 0.5
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )

    def __init__(self, client: Any, device: Any, component: str) -> None:
        """Initialize the mat zone climate entity."""
        super().__init__(
            client,
            device,
            {
                Capability.SWITCH,
                Capability.TEMPERATURE_MEASUREMENT,
                Capability.TEMPERATURE_SETPOINT,
            },
            component=component,
        )
        self._attr_name = _COMPONENT_LABELS.get(component, component)
        self._attr_unique_id = f"{device.device.device_id}_{component}_mat_climate"
        self._main_mode: str | None = self._read_main_mode()
        self._last_temps: dict[str, float] = {}
        self._record_current_setpoint()

    def _read_main_mode(self) -> str | None:
        """Read current warm/cool mode from main component."""
        main_mode_cap = self.device.status.get("main", {}).get(Capability.MODE)
        if main_mode_cap and Attribute.MODE in main_mode_cap:
            return main_mode_cap[Attribute.MODE].value
        return None

    def _record_current_setpoint(self) -> None:
        """Remember current setpoint under the active warm/cool mode."""
        mode = self._main_mode or self._read_main_mode()
        temp = self.target_temperature
        if mode in ("warm", "cool") and temp is not None:
            self._last_temps[mode] = temp

    async def async_added_to_hass(self) -> None:
        """Restore saved per-mode temperatures and subscribe to updates."""
        last_state = await self.async_get_last_state()
        if last_state and last_state.attributes:
            for mode_key, attr_key in (("warm", "last_heat_temp"), ("cool", "last_cool_temp")):
                val = last_state.attributes.get(attr_key)
                if val is not None:
                    try:
                        self._last_temps.setdefault(mode_key, float(val))
                    except (TypeError, ValueError):
                        pass

        await super().async_added_to_hass()
        self._record_current_setpoint()

        if Capability.MODE in self.device.status.get("main", {}):
            self.async_on_remove(
                self.client.add_device_capability_event_listener(
                    self.device.device.device_id,
                    "main",
                    Capability.MODE,
                    self._handle_main_mode_event,
                )
            )
        if Capability.TEMPERATURE_SETPOINT in self._internal_state:
            self.async_on_remove(
                self.client.add_device_capability_event_listener(
                    self.device.device.device_id,
                    self.component,
                    Capability.TEMPERATURE_SETPOINT,
                    self._handle_setpoint_event,
                )
            )

    def _handle_main_mode_event(self, event: Any) -> None:
        """Handle main component warm/cool mode updates."""
        if getattr(event, "attribute", None) == Attribute.MODE:
            self._main_mode = event.value
            self.async_write_ha_state()

    def _handle_setpoint_event(self, event: Any) -> None:
        """Remember setpoint changes pushed from SmartThings/device."""
        if getattr(event, "attribute", None) == Attribute.TEMPERATURE_SETPOINT and event.value is not None:
            mode = self._main_mode or self._read_main_mode()
            if mode in ("warm", "cool"):
                try:
                    self._last_temps[mode] = float(event.value)
                except (TypeError, ValueError):
                    pass

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose remembered per-mode temperatures (persisted via RestoreEntity)."""
        attrs: dict[str, Any] = {}
        if "warm" in self._last_temps:
            attrs["last_heat_temp"] = self._last_temps["warm"]
        if "cool" in self._last_temps:
            attrs["last_cool_temp"] = self._last_temps["cool"]
        return attrs

    @property
    def hvac_modes(self) -> list[HVACMode]:
        """Return available HVAC modes."""
        main_mode_cap = self.device.status.get("main", {}).get(Capability.MODE)
        if main_mode_cap and Attribute.SUPPORTED_MODES in main_mode_cap:
            supported = main_mode_cap[Attribute.SUPPORTED_MODES].value or []
            modes = [HVACMode.OFF]
            if "warm" in supported:
                modes.append(HVACMode.HEAT)
            if "cool" in supported:
                modes.append(HVACMode.COOL)
            return modes
        return [HVACMode.OFF, HVACMode.HEAT]

    @property
    def hvac_mode(self) -> HVACMode:
        """Return current HVAC mode."""
        if self.get_attribute_value(Capability.SWITCH, Attribute.SWITCH) != "on":
            return HVACMode.OFF
        mode = self._main_mode or self._read_main_mode()
        if mode == "cool":
            return HVACMode.COOL
        return HVACMode.HEAT

    @property
    def current_temperature(self) -> float | None:
        """Return current zone temperature."""
        if Capability.TEMPERATURE_MEASUREMENT not in self._internal_state:
            return None
        val = self.get_attribute_value(
            Capability.TEMPERATURE_MEASUREMENT, Attribute.TEMPERATURE
        )
        return float(val) if val is not None else None

    @property
    def target_temperature(self) -> float | None:
        """Return target zone temperature."""
        if Capability.TEMPERATURE_SETPOINT not in self._internal_state:
            return None
        val = self.get_attribute_value(
            Capability.TEMPERATURE_SETPOINT, Attribute.TEMPERATURE_SETPOINT
        )
        return float(val) if val is not None else None

    @property
    def min_temp(self) -> float:
        """Return minimum target temperature from range or fallback."""
        cap = self._internal_state.get(Capability.TEMPERATURE_SETPOINT, {})
        rng = cap.get(Attribute.TEMPERATURE_SETPOINT_RANGE)
        if rng and isinstance(rng.value, dict) and rng.value.get("minimum") is not None:
            return float(rng.value["minimum"])
        return 20.0

    @property
    def max_temp(self) -> float:
        """Return maximum target temperature from range or fallback."""
        cap = self._internal_state.get(Capability.TEMPERATURE_SETPOINT, {})
        rng = cap.get(Attribute.TEMPERATURE_SETPOINT_RANGE)
        if rng and isinstance(rng.value, dict) and rng.value.get("maximum") is not None:
            return float(rng.value["maximum"])
        return 45.0

    def _read_main_switch(self) -> str | None:
        """Read current switch state from main component."""
        main_sw_cap = self.device.status.get("main", {}).get(Capability.SWITCH)
        if main_sw_cap and Attribute.SWITCH in main_sw_cap:
            return main_sw_cap[Attribute.SWITCH].value
        return None

    async def _ensure_main_on(self) -> None:
        """Turn on main power if it is currently off."""
        if (
            Capability.SWITCH in self.device.status.get("main", {})
            and self._read_main_switch() != "on"
        ):
            await self.client.execute_device_command(
                self.device.device.device_id,
                Capability.SWITCH,
                Command.ON,
                "main",
            )

    async def _turn_off_main_if_all_zones_off(self) -> None:
        """Turn off main power when no other zone remains on."""
        other_on = False
        for comp_id, comp_status in self.device.status.items():
            if comp_id in ("main", self.component):
                continue
            sw_cap = comp_status.get(Capability.SWITCH)
            if sw_cap and Attribute.SWITCH in sw_cap and sw_cap[Attribute.SWITCH].value == "on":
                other_on = True
                break
        if not other_on and Capability.SWITCH in self.device.status.get("main", {}):
            await self.client.execute_device_command(
                self.device.device.device_id,
                Capability.SWITCH,
                Command.OFF,
                "main",
            )

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set zone power, main power, and main warm/cool mode."""
        if hvac_mode == HVACMode.OFF:
            await self.execute_device_command(Capability.SWITCH, Command.OFF)
            await self._turn_off_main_if_all_zones_off()
            return

        await self._ensure_main_on()

        target_mode = "cool" if hvac_mode == HVACMode.COOL else "warm"
        current_mode = self._main_mode or self._read_main_mode()
        if (
            Capability.MODE in self.device.status.get("main", {})
            and current_mode != target_mode
        ):
            await self.client.execute_device_command(
                self.device.device.device_id,
                Capability.MODE,
                Command.SET_MODE,
                "main",
                argument=target_mode,
            )
            self._main_mode = target_mode

        await self.execute_device_command(Capability.SWITCH, Command.ON)

        saved_temp = self._last_temps.get(target_mode)
        if saved_temp is not None and saved_temp != self.target_temperature:
            try:
                await self.execute_device_command(
                    Capability.TEMPERATURE_SETPOINT,
                    Command.SET_TEMPERATURE_SETPOINT,
                    argument=float(saved_temp),
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug(
                    "Could not restore %s temp %s for %s: %s",
                    target_mode,
                    saved_temp,
                    self.entity_id,
                    err,
                )

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set target temperature for this zone and remember it per mode."""
        temp = kwargs.get(ATTR_TEMPERATURE)
        if temp is None:
            return
        temp_val = float(temp)
        mode = self._main_mode or self._read_main_mode()
        if mode in ("warm", "cool"):
            self._last_temps[mode] = temp_val
        await self.execute_device_command(
            Capability.TEMPERATURE_SETPOINT,
            Command.SET_TEMPERATURE_SETPOINT,
            argument=temp_val,
        )
        self.async_write_ha_state()

    async def async_turn_on(self) -> None:
        """Turn on main power (if needed) and this zone."""
        await self._ensure_main_on()
        await self.execute_device_command(Capability.SWITCH, Command.ON)

    async def async_turn_off(self) -> None:
        """Turn off this zone (and main power if all zones are off)."""
        await self.execute_device_command(Capability.SWITCH, Command.OFF)
        await self._turn_off_main_if_all_zones_off()
