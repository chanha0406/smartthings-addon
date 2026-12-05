"""Shared base entity and capability lookup helpers for smartthings_ac_ai."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

_LOGGER = logging.getLogger(__name__)


def is_component_disabled(device: Any, component: str) -> bool:
    """Return True if SmartThings reports this component in custom.disabledComponents."""
    main_status = device.status.get("main", {})
    cap_key = find_capability_key(main_status, "custom.disabledComponents")
    if cap_key is None:
        return False
    attr = main_status[cap_key].get("disabledComponents")
    val = getattr(attr, "value", None)
    return isinstance(val, list) and component in val


def is_capability_disabled(device: Any, component: str, cap_name: str) -> bool:
    """Return True if SmartThings reports this capability in custom.disabledCapabilities."""
    comp_status = device.status.get(component, {})
    cap_key = find_capability_key(comp_status, "custom.disabledCapabilities")
    if cap_key is None:
        return False
    attr = comp_status[cap_key].get("disabledCapabilities")
    val = getattr(attr, "value", None)
    return isinstance(val, list) and cap_name in val


def find_capability_key(comp_status: dict[Any, Any], cap_name: str) -> Any | None:
    """Find the actual key (Capability enum or str) matching cap_name in comp_status."""
    if cap_name in comp_status:
        # In Python StrEnum, str key matches enum key; return the exact key stored in dict.
        for k in comp_status:
            if k == cap_name or getattr(k, "value", None) == cap_name:
                return k
    for k in comp_status:
        if str(k) == cap_name or getattr(k, "value", None) == cap_name:
            return k
    return None


def get_cap_attr_value(
    device: Any, component: str, cap_name: str, attr_name: str
) -> Any:
    """Safely read an attribute's current value from device.status."""
    comp_status = device.status.get(component, {})
    cap_key = find_capability_key(comp_status, cap_name)
    if cap_key is None:
        return None
    cap_dict = comp_status.get(cap_key, {})
    status_obj = cap_dict.get(attr_name)
    if status_obj is None:
        for k, v in cap_dict.items():
            if k == attr_name or getattr(k, "value", None) == attr_name:
                status_obj = v
                break
    return getattr(status_obj, "value", None) if status_obj is not None else None


def has_active_capability(
    device: Any, component: str, cap_name: str, attr_name: str | None = None
) -> bool:
    """Check if component/capability is present, not disabled, and optionally has attr."""
    if component != "main" and is_component_disabled(device, component):
        return False
    if is_capability_disabled(device, component, cap_name):
        return False
    comp_status = device.status.get(component, {})
    cap_key = find_capability_key(comp_status, cap_name)
    if cap_key is None:
        return False
    if attr_name is None:
        return True
    cap_dict = comp_status.get(cap_key, {})
    if attr_name in cap_dict:
        return True
    return any(getattr(k, "value", None) == attr_name for k in cap_dict)


class SmartThingsExtraEntity(Entity):
    """Lightweight SmartThings entity supporting both enum and custom string capabilities."""

    _attr_has_entity_name = False
    _attr_should_poll = False

    def __init__(
        self,
        client: Any,
        device: Any,
        component: str,
        cap_name: str,
        unique_suffix: str,
        display_name: str,
    ) -> None:
        """Initialize the extra SmartThings entity."""
        self._client = client
        self._device = device
        self._component = component
        self._cap_name = cap_name
        comp_status = device.status.get(component, {})
        self._cap_key = find_capability_key(comp_status, cap_name) or cap_name
        self._attr_name = display_name
        self._attr_unique_id = f"{device.device.device_id}_{component}_{unique_suffix}"
        self._attr_device_info = DeviceInfo(
            identifiers={("smartthings", device.device.device_id)},
        )
        self._attr_available = getattr(device, "online", True)
        self._cached_values: dict[str, Any] = {}

    def _read_value(self, attr_name: str) -> Any:
        if attr_name in self._cached_values:
            return self._cached_values[attr_name]
        return get_cap_attr_value(self._device, self._component, self._cap_name, attr_name)

    async def async_added_to_hass(self) -> None:
        """Subscribe to real-time SmartThings capability and availability events."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self._client.add_device_capability_event_listener(
                self._device.device.device_id,
                self._component,
                self._cap_key,
                self._handle_capability_event,
            )
        )
        self.async_on_remove(
            self._client.add_device_availability_event_listener(
                self._device.device.device_id,
                self._handle_availability_event,
            )
        )

    def _handle_capability_event(self, event: Any) -> None:
        attr = getattr(event, "attribute", None)
        attr_str = getattr(attr, "value", attr)
        if attr_str is not None:
            self._cached_values[str(attr_str)] = getattr(event, "value", None)
        self.async_write_ha_state()

    def _handle_availability_event(self, event: Any) -> None:
        status = getattr(event, "status", None)
        status_str = getattr(status, "value", str(status))
        self._attr_available = str(status_str).upper() == "ONLINE"
        self.async_write_ha_state()

    async def _send_command(self, command: str, argument: Any = None) -> None:
        kwargs: dict[str, Any] = {}
        if argument is not None:
            kwargs["argument"] = argument
        await self._client.execute_device_command(
            self._device.device.device_id,
            self._cap_key,
            command,
            self._component,
            **kwargs,
        )
