"""Map Samsung SmartThings AI Comfort (aIComfort) to climate auto mode."""

from __future__ import annotations

import asyncio
import importlib
import logging
from datetime import timedelta
from typing import Any

import voluptuous as vol

from homeassistant.components.climate import ATTR_SWING_MODES, ClimateEntityFeature, HVACMode
from homeassistant.components.fan import FanEntityFeature
from homeassistant.const import ATTR_SUPPORTED_FEATURES, EVENT_HOMEASSISTANT_STARTED, Platform
from homeassistant.core import Event, HomeAssistant, State
from homeassistant.helpers.entity_platform import EntityPlatform, async_get_platforms
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.typing import ConfigType

_LOGGER = logging.getLogger(__name__)

DOMAIN = "smartthings_addon"

CONFIG_SCHEMA = vol.Schema(
    {DOMAIN: vol.Schema({}, extra=vol.ALLOW_EXTRA)},
    extra=vol.ALLOW_EXTRA,
)

# Samsung reports AI Comfort with inconsistent casing.
_AI_MODE_ALIASES = ("aIComfort", "aiComfort", "AIComfort", "aiccomfort")

# Official Korean strings label both wind_free and wind_free_sleep as "무풍".
_PRESET_LABELS = {"wind_free_sleep": "무풍 취침"}
_PRESET_LABELS_REVERSE = {label: key for key, label in _PRESET_LABELS.items()}

# HomeKit adds a FanV2 "Active" switch when swing_modes are present.
# That shows up as a stray button attached to the bedroom AC tile.
_HOMEKIT_HIDE_FAN_BUTTON = frozenset(
    {
        "climate.byeoggeolihyeong_eeokeon",
    }
)


def _apply_mode_maps(st_climate: Any) -> None:
    """Patch SmartThings climate mode dictionaries."""
    for alias in _AI_MODE_ALIASES:
        st_climate.AC_MODE_TO_STATE[alias] = HVACMode.AUTO

    st_climate.STATE_TO_AC_MODE.setdefault(HVACMode.AUTO, "auto")


def _patch_determine_hvac_modes(st_climate: Any) -> None:
    """Ensure AUTO (AI) appears in the mode list even if API omits it."""
    cls = st_climate.SmartThingsAirConditioner
    original = cls._determine_hvac_modes
    if getattr(original, "_smartthings_ac_ai_patched", False):
        return

    def patched(self: Any) -> list[HVACMode]:
        modes = original(self)
        if HVACMode.AUTO in modes:
            return modes
        if modes and modes[0] == HVACMode.OFF:
            return [HVACMode.OFF, HVACMode.AUTO, *modes[1:]]
        return [HVACMode.AUTO, *modes]

    patched._smartthings_ac_ai_patched = True  # type: ignore[attr-defined]
    cls._determine_hvac_modes = patched


def _patch_set_hvac_mode(st_climate: Any) -> None:
    """When setting AUTO, prefer a supported AI/auto AC mode string."""
    cls = st_climate.SmartThingsAirConditioner
    original = cls.async_set_hvac_mode
    if getattr(original, "_smartthings_ac_ai_patched", False):
        return

    async def patched(self: Any, hvac_mode: HVACMode) -> None:
        if hvac_mode != HVACMode.AUTO:
            await original(self, hvac_mode)
            return

        from pysmartthings import Attribute, Capability, Command

        if self.get_attribute_value(Capability.SWITCH, Attribute.SWITCH) == "off":
            await self.async_turn_on()

        supported = (
            self.get_attribute_value(
                Capability.AIR_CONDITIONER_MODE, Attribute.SUPPORTED_AC_MODES
            )
            or []
        )
        mode = "auto"
        for candidate in (*_AI_MODE_ALIASES, "auto"):
            if candidate in supported:
                mode = candidate
                break

        await self.execute_device_command(
            Capability.AIR_CONDITIONER_MODE,
            Command.SET_AIR_CONDITIONER_MODE,
            argument=mode,
        )

    patched._smartthings_ac_ai_patched = True  # type: ignore[attr-defined]
    cls.async_set_hvac_mode = patched


def _patch_preset_labels(st_climate: Any) -> None:
    """Show wind_free_sleep as 무풍 취침 instead of the duplicate 무풍 label."""
    cls = st_climate.SmartThingsAirConditioner
    if getattr(cls, "_preset_label_patched", False):
        return

    orig_preset_mode = cls.preset_mode.fget
    orig_set_preset_mode = cls.async_set_preset_mode

    def preset_mode(self: Any) -> str | None:
        mode = orig_preset_mode(self)
        return _PRESET_LABELS.get(mode, mode)

    async def async_set_preset_mode(self: Any, preset_mode: str) -> None:
        await orig_set_preset_mode(self, _PRESET_LABELS_REVERSE.get(preset_mode, preset_mode))

    cls.preset_mode = property(preset_mode)
    cls.async_set_preset_mode = async_set_preset_mode

    original_determine = cls._determine_preset_modes

    def determine_preset_modes(self: Any) -> list[str] | None:
        modes = original_determine(self)
        if not modes:
            return modes
        return [_PRESET_LABELS.get(mode, mode) for mode in modes]

    cls._determine_preset_modes = determine_preset_modes
    cls._preset_label_patched = True  # type: ignore[attr-defined]


def _state_without_swing(state: State) -> State:
    """Return a copy of state with swing support removed for HomeKit."""
    attrs = dict(state.attributes)
    features = attrs.get(ATTR_SUPPORTED_FEATURES, 0) or 0
    attrs[ATTR_SUPPORTED_FEATURES] = features & ~ClimateEntityFeature.SWING_MODE
    attrs[ATTR_SWING_MODES] = None
    attrs.pop("swing_mode", None)
    return State(
        state.entity_id,
        state.state,
        attrs,
        last_changed=state.last_changed,
        last_updated=state.last_updated,
        context=state.context,
        validate_entity_id=False,
    )


def _patch_homekit_hide_fan_button() -> bool:
    """Prevent HomeKit from attaching a Fan Active switch to specific ACs."""
    try:
        from homeassistant.components.homekit.type_thermostats import Thermostat
        from homeassistant.core import StateMachine
    except ImportError:
        _LOGGER.debug("HomeKit thermostat module not importable yet")
        return False

    original = Thermostat.__init__
    if getattr(original, "_smartthings_ac_ai_patched", False):
        return True

    def patched(self: Any, *args: Any, **kwargs: Any) -> None:
        entity_id: str = args[3]
        if entity_id not in _HOMEKIT_HIDE_FAN_BUTTON:
            original(self, *args, **kwargs)
            return

        # hass.states.get is read-only on the instance; patch the class method.
        real_get = StateMachine.get

        def wrapped_get(states_self: Any, eid: str) -> State | None:
            state = real_get(states_self, eid)
            if isinstance(state, State) and eid in _HOMEKIT_HIDE_FAN_BUTTON:
                return _state_without_swing(state)
            return state

        StateMachine.get = wrapped_get  # type: ignore[method-assign]
        try:
            original(self, *args, **kwargs)
        finally:
            StateMachine.get = real_get  # type: ignore[method-assign]

    patched._smartthings_ac_ai_patched = True  # type: ignore[attr-defined]
    Thermostat.__init__ = patched  # type: ignore[method-assign]
    _LOGGER.info(
        "HomeKit Fan button hidden for: %s",
        ", ".join(sorted(_HOMEKIT_HIDE_FAN_BUTTON)),
    )
    return True


def _unavailable_commands(entity: Any) -> set[str]:
    """Commands the device currently rejects, from samsungce.unavailableCapabilities."""
    try:
        from pysmartthings import Attribute, Capability
    except ImportError:
        return set()

    status = entity.device.status.get(entity.component, {})
    block = status.get(Capability.SAMSUNG_CE_UNAVAILABLE_CAPABILITIES)
    if not block:
        return set()
    attr = block.get(Attribute.UNAVAILABLE_COMMANDS)
    value = getattr(attr, "value", None)
    if not isinstance(value, list):
        return set()
    return {str(item) for item in value}


def _watch_unavailable_commands(entity: Any) -> None:
    """Keep unavailableCommands in the climate entity so setters see live updates."""
    try:
        from pysmartthings import Capability
    except ImportError:
        return

    cap = Capability.SAMSUNG_CE_UNAVAILABLE_CAPABILITIES
    status = entity.device.status.get(entity.component, {})
    if cap not in status or cap in getattr(entity, "_internal_state", {}):
        return
    entity._internal_state[cap] = status[cap]
    if isinstance(getattr(entity, "capabilities", None), set):
        entity.capabilities.add(cap)
    try:
        unsub = entity.client.add_device_capability_event_listener(
            entity.device.device.device_id,
            entity.component,
            cap,
            entity._update_handler,
        )
        entity.async_on_remove(unsub)
    except Exception:
        _LOGGER.debug("Could not subscribe to unavailable commands", exc_info=True)


def _attr_list(entity: Any, capability: Any, attribute: Any) -> list[Any] | None:
    try:
        value = entity.get_attribute_value(capability, attribute)
    except (KeyError, TypeError):
        return None
    return value if isinstance(value, list) else None


async def _leave_ai_mode(entity: Any) -> bool:
    """Switch AI/auto to cool so setpoint and fan commands the device blocked become valid."""
    from pysmartthings import Attribute, Capability, Command

    mode = entity.get_attribute_value(
        Capability.AIR_CONDITIONER_MODE, Attribute.AIR_CONDITIONER_MODE
    )
    if mode not in (*_AI_MODE_ALIASES, "auto"):
        return False
    supported = (
        entity.get_attribute_value(
            Capability.AIR_CONDITIONER_MODE, Attribute.SUPPORTED_AC_MODES
        )
        or []
    )
    target = "cool" if "cool" in supported else ("wind" if "wind" in supported else None)
    if target is None:
        return False
    _LOGGER.info(
        "%s leaving %s for %s so a blocked AC command can run",
        getattr(entity, "entity_id", entity.device.device.label),
        mode,
        target,
    )
    await entity.execute_device_command(
        Capability.AIR_CONDITIONER_MODE,
        Command.SET_AIR_CONDITIONER_MODE,
        argument=target,
    )
    return True


async def _nudge_setpoint(entity: Any, target: float) -> None:
    """Move the cooling setpoint with raise/lower when setCoolingSetpoint is blocked."""
    from pysmartthings import Attribute, Capability, Command

    current = entity.target_temperature
    if current is None:
        await entity.execute_device_command(
            Capability.THERMOSTAT_COOLING_SETPOINT,
            Command.SET_COOLING_SETPOINT,
            argument=target,
        )
        return
    step = entity.target_temperature_step or 1
    try:
        steps = int(round((float(target) - float(current)) / float(step)))
    except (TypeError, ValueError, ZeroDivisionError):
        steps = 0
    steps = max(-30, min(30, steps))
    if steps == 0:
        return
    command = Command.RAISE_SETPOINT if steps > 0 else Command.LOWER_SETPOINT
    for _ in range(abs(steps)):
        await entity.execute_device_command(
            Capability.CUSTOM_THERMOSTAT_SETPOINT_CONTROL,
            command,
        )


def _patch_ac_set_commands(st_climate: Any) -> None:
    """Honor commands the device marks unavailable, instead of sending a rejected call."""
    from homeassistant.components.climate import (
        ATTR_HVAC_MODE,
        ClimateEntityFeature,
        HVACMode,
    )
    from homeassistant.const import ATTR_TEMPERATURE
    from pysmartthings import Attribute, Capability, Command

    cls = st_climate.SmartThingsAirConditioner
    if getattr(cls, "_ac_set_commands_patched", False):
        return

    orig_set_temperature = cls.async_set_temperature
    orig_set_fan_mode = cls.async_set_fan_mode
    orig_swing_modes = cls._determine_swing_modes
    orig_features = cls._determine_supported_features

    async def async_set_temperature(self: Any, **kwargs: Any) -> None:
        if operation_mode := kwargs.get(ATTR_HVAC_MODE):
            if operation_mode == HVACMode.OFF:
                await self.async_turn_off()
                return
            if self.get_attribute_value(Capability.SWITCH, Attribute.SWITCH) == "off":
                await self.async_turn_on()
            await self.async_set_hvac_mode(operation_mode)
        if ATTR_TEMPERATURE not in kwargs:
            return
        target = kwargs[ATTR_TEMPERATURE]
        blocked = "thermostatCoolingSetpoint.setCoolingSetpoint" in _unavailable_commands(self)
        if blocked and self.supports_capability(Capability.CUSTOM_THERMOSTAT_SETPOINT_CONTROL):
            await _nudge_setpoint(self, float(target))
            return
        await self.execute_device_command(
            Capability.THERMOSTAT_COOLING_SETPOINT,
            Command.SET_COOLING_SETPOINT,
            argument=target,
        )

    async def async_set_fan_mode(self: Any, fan_mode: str) -> None:
        available = _attr_list(
            self, Capability.AIR_CONDITIONER_FAN_MODE, Attribute.AVAILABLE_AC_FAN_MODES
        )
        blocked = "airConditionerFanMode.setFanMode" in _unavailable_commands(self)
        not_available = bool(available) and fan_mode not in available
        current = self.get_attribute_value(
            Capability.AIR_CONDITIONER_FAN_MODE, Attribute.FAN_MODE
        )
        if fan_mode == current and not not_available:
            return
        if blocked or not_available:
            if await _leave_ai_mode(self):
                await asyncio.sleep(0.5)
        await orig_set_fan_mode(self, fan_mode)

    def _determine_swing_modes(self: Any) -> list[str] | None:
        if "fanOscillationMode.setFanOscillationMode" in _unavailable_commands(self):
            return None
        available = _attr_list(
            self, Capability.FAN_OSCILLATION_MODE, Attribute.AVAILABLE_FAN_OSCILLATION_MODES
        )
        if available:
            modes = available
        else:
            modes = _attr_list(
                self,
                Capability.FAN_OSCILLATION_MODE,
                Attribute.SUPPORTED_FAN_OSCILLATION_MODES,
            )
        if not modes:
            return None
        return [
            st_climate.FAN_OSCILLATION_TO_SWING.get(mode, st_climate.SWING_OFF)
            for mode in modes
        ]

    def _determine_supported_features(self: Any) -> ClimateEntityFeature:
        features = orig_features(self)
        if not self._determine_swing_modes():
            features &= ~ClimateEntityFeature.SWING_MODE
        return features

    # orig_set_temperature is replaced wholesale; keep the reference so the patch is obvious.
    del orig_set_temperature
    del orig_swing_modes
    cls.async_set_temperature = async_set_temperature
    cls.async_set_fan_mode = async_set_fan_mode
    cls._determine_swing_modes = _determine_swing_modes
    cls._determine_supported_features = _determine_supported_features
    cls._ac_set_commands_patched = True
    _LOGGER.info("Patched AC setpoint/fan/swing to follow unavailable commands")


def _patch_media_player_source() -> bool:
    """Show TV input as the same key the source list offers, and set that id."""
    try:
        from homeassistant.components.smartthings.media_player import (
            MEDIA_SOURCE_ID_TO_HA_KEY,
            SmartThingsMediaPlayer,
        )
    except ImportError:
        _LOGGER.debug("SmartThings media player module not importable yet")
        return False

    if getattr(SmartThingsMediaPlayer, "_source_key_patched", False):
        return True

    original = SmartThingsMediaPlayer.source.fget

    def source(self: Any) -> str | None:
        raw = original(self)
        if not isinstance(raw, str):
            return raw
        return MEDIA_SOURCE_ID_TO_HA_KEY.get(raw, raw)

    SmartThingsMediaPlayer.source = property(source)
    SmartThingsMediaPlayer._source_key_patched = True
    _LOGGER.info("Patched SmartThings media player source to match source_list keys")
    return True


def _patch_smartthings_climate() -> bool:
    """Import and patch the built-in SmartThings climate platform."""
    try:
        from homeassistant.components.smartthings import climate as st_climate
    except ImportError:
        _LOGGER.debug("SmartThings climate module not importable yet")
        return False

    if not hasattr(st_climate, "SmartThingsAirConditioner"):
        _LOGGER.warning("SmartThingsAirConditioner class not found; skip patch")
        return False

    _apply_mode_maps(st_climate)
    _patch_determine_hvac_modes(st_climate)
    _patch_set_hvac_mode(st_climate)
    _patch_preset_labels(st_climate)
    _patch_ac_set_commands(st_climate)
    return True


def _refresh_climate_entities(hass: HomeAssistant) -> list[str]:
    """Rebuild hvac_modes on already-created SmartThings climate entities."""
    try:
        from homeassistant.components.smartthings import climate as st_climate
    except ImportError:
        return []

    ac_cls = getattr(st_climate, "SmartThingsAirConditioner", None)
    if ac_cls is None:
        return []

    entity_ids: list[str] = []
    seen = 0
    for platform in async_get_platforms(hass, "smartthings"):
        if platform.domain != "climate":
            continue
        for entity in platform.entities.values():
            seen += 1
            if not isinstance(entity, ac_cls):
                _LOGGER.warning(
                    "Skip climate %s type %s",
                    getattr(entity, "entity_id", None),
                    type(entity).__name__,
                )
                continue
            _watch_unavailable_commands(entity)
            modes = entity._determine_hvac_modes()
            entity._attr_hvac_modes = modes
            if hasattr(entity, "_determine_swing_modes"):
                entity._attr_swing_modes = entity._determine_swing_modes()
            if hasattr(entity, "_determine_supported_features"):
                entity._attr_supported_features = entity._determine_supported_features()
            preset_modes = entity._determine_preset_modes() or []
            entity._attr_preset_modes = [
                _PRESET_LABELS.get(mode, mode) for mode in preset_modes
            ]
            entity.__dict__.pop("preset_modes", None)
            entity.async_write_ha_state()
            state = hass.states.get(entity.entity_id)
            written = state.attributes.get("preset_modes") if state else None
            if not written or "무풍 취침" not in written:
                _LOGGER.warning(
                    "%s preset not written (platform_state=%s attrs=%s)",
                    entity.entity_id,
                    getattr(entity, "_platform_state", None),
                    written,
                )
            entity_ids.append(entity.entity_id)
            _LOGGER.info(
                "%s hvac_modes -> %s preset_modes -> %s",
                entity.entity_id,
                modes,
                entity.preset_modes,
            )

    if not entity_ids:
        _LOGGER.debug("AC preset refresh matched no climate entities (seen=%s)", seen)
    return entity_ids


def _patch_smartthings_fan() -> bool:
    """Map SmartThings generic Capability.MODE to Fan preset_mode (e.g., TioramXS)."""
    try:
        from homeassistant.components.smartthings import fan as st_fan
        from pysmartthings import Attribute, Capability, Command
    except ImportError:
        _LOGGER.debug("SmartThings fan module not importable yet")
        return False

    cls = getattr(st_fan, "SmartThingsFan", None)
    if cls is None:
        return False

    if getattr(cls, "_smartthings_fan_mode_patched", False):
        return True

    orig_init = cls.__init__
    orig_determine_features = cls._determine_features
    orig_set_preset_mode = cls.async_set_preset_mode
    orig_turn_on = cls.async_turn_on
    orig_preset_mode = cls.preset_mode.fget
    orig_preset_modes = cls.preset_modes.fget

    def _attach_mode_capability(entity: Any) -> None:
        comp_status = entity.device.status.get(entity.component, {})
        if Capability.MODE in comp_status:
            if hasattr(entity, "capabilities") and isinstance(entity.capabilities, set):
                entity.capabilities.add(Capability.MODE)
            if hasattr(entity, "_internal_state") and isinstance(entity._internal_state, dict):
                entity._internal_state.setdefault(Capability.MODE, comp_status[Capability.MODE])

    def patched_init(self: Any, client: Any, device: Any) -> None:
        orig_init(self, client, device)
        _attach_mode_capability(self)
        self._attr_supported_features = self._determine_features()

    def patched_determine_features(self: Any) -> FanEntityFeature:
        flags = orig_determine_features(self)
        if self.supports_capability(Capability.MODE):
            flags |= FanEntityFeature.PRESET_MODE
        return flags

    async def patched_set_preset_mode(self: Any, preset_mode: str) -> None:
        if self.supports_capability(Capability.AIR_CONDITIONER_FAN_MODE):
            await orig_set_preset_mode(self, preset_mode)
            return
        if self.supports_capability(Capability.MODE):
            await self.execute_device_command(
                Capability.MODE,
                Command.SET_MODE,
                argument=preset_mode,
            )
            return
        await orig_set_preset_mode(self, preset_mode)

    async def patched_turn_on(
        self: Any,
        percentage: int | None = None,
        preset_mode: str | None = None,
        **kwargs: Any,
    ) -> None:
        if (
            preset_mode is not None
            and FanEntityFeature.PRESET_MODE in self._attr_supported_features
            and not self.supports_capability(Capability.AIR_CONDITIONER_FAN_MODE)
            and self.supports_capability(Capability.MODE)
        ):
            if self.get_attribute_value(Capability.SWITCH, Attribute.SWITCH) == "off":
                await self.execute_device_command(Capability.SWITCH, Command.ON)
            await self.async_set_preset_mode(preset_mode)
            if percentage is not None and FanEntityFeature.SET_SPEED in self._attr_supported_features:
                await self.async_set_percentage(percentage)
            return
        await orig_turn_on(self, percentage=percentage, preset_mode=preset_mode, **kwargs)

    def patched_preset_mode(self: Any) -> str | None:
        if self.supports_capability(Capability.AIR_CONDITIONER_FAN_MODE):
            return orig_preset_mode(self)
        _attach_mode_capability(self)
        if Capability.MODE in self._internal_state and Attribute.MODE in self._internal_state[Capability.MODE]:
            return self.get_attribute_value(Capability.MODE, Attribute.MODE)
        return None

    def patched_preset_modes(self: Any) -> list[str] | None:
        if self.supports_capability(Capability.AIR_CONDITIONER_FAN_MODE):
            return orig_preset_modes(self)
        _attach_mode_capability(self)
        if Capability.MODE in self._internal_state and Attribute.SUPPORTED_MODES in self._internal_state[Capability.MODE]:
            return self.get_attribute_value(Capability.MODE, Attribute.SUPPORTED_MODES)
        return None

    cls.__init__ = patched_init
    cls._determine_features = patched_determine_features
    cls.async_set_preset_mode = patched_set_preset_mode
    cls.async_turn_on = patched_turn_on
    cls.preset_mode = property(patched_preset_mode)
    cls.preset_modes = property(patched_preset_modes)
    cls._smartthings_fan_mode_patched = True
    _LOGGER.info("Patched SmartThingsFan to map Capability.MODE -> preset_mode")
    return True


def _refresh_fan_entities(hass: HomeAssistant) -> list[str]:
    """Rebuild supported_features and subscribe Capability.MODE on SmartThings fans."""
    try:
        from homeassistant.components.smartthings import fan as st_fan
        from pysmartthings import Capability
    except ImportError:
        return []

    fan_cls = getattr(st_fan, "SmartThingsFan", None)
    if fan_cls is None:
        return []

    entity_ids: list[str] = []
    for platform in async_get_platforms(hass, "smartthings"):
        if platform.domain != "fan":
            continue
        for entity in platform.entities.values():
            if not isinstance(entity, fan_cls):
                continue
            if not entity.supports_capability(Capability.MODE):
                continue
            if hasattr(entity, "capabilities") and isinstance(entity.capabilities, set):
                entity.capabilities.add(Capability.MODE)
            comp_status = entity.device.status.get(entity.component, {})
            if Capability.MODE in comp_status and hasattr(entity, "_internal_state"):
                entity._internal_state.setdefault(Capability.MODE, comp_status[Capability.MODE])
            entity._attr_supported_features = entity._determine_features()
            entity.async_write_ha_state()
            entity_ids.append(entity.entity_id)
            _LOGGER.info(
                "%s preset_modes -> %s (current=%s)",
                entity.entity_id,
                entity.preset_modes,
                entity.preset_mode,
            )

    return entity_ids


def get_smartthings_data_entries(hass: HomeAssistant) -> list[Any]:
    """Return runtime_data objects for all loaded SmartThings config entries."""
    only = hass.data.get(DOMAIN, {}).get("only_runtime")
    if only is not None:
        return [only]
    result: list[Any] = []
    for entry in hass.config_entries.async_entries("smartthings"):
        runtime_data = getattr(entry, "runtime_data", None)
        if runtime_data is not None and hasattr(runtime_data, "devices"):
            result.append(runtime_data)
    return result


_EXTRA_PLATFORMS = (
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SWITCH,
    Platform.SELECT,
    Platform.NUMBER,
    Platform.BUTTON,
    Platform.CLIMATE,
    Platform.MEDIA_PLAYER,
)


async def _attach_extra_entities(hass: HomeAssistant) -> None:
    """Register addon entities on the official SmartThings device.

    YAML discovery has no config entry, so HA drops device_info and the
    entities stay unassigned. Binding the platform to the SmartThings config
    entry resolves the existing device by ("smartthings", device_id).
    """
    held: list[EntityPlatform] = hass.data[DOMAIN].setdefault("entity_platforms", [])
    for entry in hass.config_entries.async_entries("smartthings"):
        runtime_data = getattr(entry, "runtime_data", None)
        if runtime_data is None or not hasattr(runtime_data, "devices"):
            continue
        hass.data[DOMAIN]["only_runtime"] = runtime_data
        try:
            for plat in _EXTRA_PLATFORMS:
                module = await hass.async_add_executor_job(
                    importlib.import_module, f".{plat}", __package__
                )
                collected: list[Any] = []

                def _collect(
                    new_entities: Any,
                    update_before_add: bool = False,
                    _bucket: list[Any] = collected,
                ) -> None:
                    if not isinstance(new_entities, list):
                        new_entities = list(new_entities)
                    _bucket.extend(new_entities)

                await module.async_setup_platform(hass, {}, _collect, {})
                if not collected:
                    continue
                entity_platform = EntityPlatform(
                    hass=hass,
                    logger=_LOGGER,
                    domain=plat,
                    platform_name=DOMAIN,
                    platform=module,
                    scan_interval=timedelta(seconds=30),
                    entity_namespace=None,
                )
                entity_platform.config_entry = entry
                await entity_platform.async_add_entities(collected)
                held.append(entity_platform)
                _LOGGER.info(
                    "Attached %d %s entities to SmartThings device entry %s",
                    len(collected),
                    plat,
                    entry.title,
                )
        finally:
            hass.data[DOMAIN].pop("only_runtime", None)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up SmartThings addon capabilities on the official devices."""
    _LOGGER.warning("smartthings_addon: starting setup")
    # Patch as early as possible so new climate/fan entities get patched in __init__.
    _patch_smartthings_climate()
    _patch_smartthings_fan()
    _patch_homekit_hide_fan_button()
    _patch_media_player_source()
    platforms_loaded = False

    async def _refresh_modes(_: Event | None = None) -> None:
        nonlocal platforms_loaded
        # Do NOT call homekit.reset_accessory here.
        # Resetting on every boot clears Apple Home room/name bindings.
        _patch_smartthings_climate()
        _patch_smartthings_fan()
        _patch_homekit_hide_fan_button()
        entity_ids = _refresh_climate_entities(hass)
        if entity_ids:
            _LOGGER.info(
                "Refreshed AC hvac_modes (HomeKit not reset): %s",
                ", ".join(entity_ids),
            )
        fan_ids = _refresh_fan_entities(hass)
        if fan_ids:
            _LOGGER.info(
                "Refreshed Fan preset_modes: %s",
                ", ".join(fan_ids),
            )
        if not platforms_loaded and any(
            getattr(entry, "runtime_data", None) is not None
            and hasattr(entry.runtime_data, "devices")
            for entry in hass.config_entries.async_entries("smartthings")
        ):
            platforms_loaded = True
            await _attach_extra_entities(hass)

    hass.data[DOMAIN] = {"patched": True}
    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _refresh_modes)
    # Climate entities can still be finishing setup when STARTED fires.
    # async_call_later may invoke the job off the loop; schedule the task back on it.
    def _refresh_later(_now: Any) -> None:
        hass.loop.call_soon_threadsafe(lambda: hass.async_create_task(_refresh_modes()))

    async_call_later(hass, 10, _refresh_later)
    hass.async_create_task(_refresh_modes())
    _patch_media_player_source()
    return True
