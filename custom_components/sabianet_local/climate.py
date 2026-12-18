"""One climate entity for each fan coil."""
from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    FAN_AUTO,
    FAN_HIGH,
    FAN_LOW,
    FAN_MEDIUM,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, PRECISION_TENTHS, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import SabianetConfigEntry, SabianetCoordinator
from .entity import SabianetEntity
from .protocol import FAN_AUTO as P_FAN_AUTO
from .protocol import MODE_AUTO, MODE_COOL, MODE_FAN, MODE_HEAT

_MODE_TO_HA = {
    MODE_HEAT: HVACMode.HEAT,
    MODE_COOL: HVACMode.COOL,
    MODE_FAN: HVACMode.FAN_ONLY,
    MODE_AUTO: HVACMode.AUTO,
}
_HA_TO_MODE = {v: k for k, v in _MODE_TO_HA.items()}
_FAN_TO_HA = {P_FAN_AUTO: FAN_AUTO, 1: FAN_LOW, 2: FAN_MEDIUM, 3: FAN_HIGH}
_HA_TO_FAN = {v: k for k, v in _FAN_TO_HA.items()}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SabianetConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        SabianetClimate(coordinator, key) for key in coordinator.data.units
    )


class SabianetClimate(SabianetEntity, ClimateEntity):
    """A Sabiana fan coil."""

    _attr_name = None
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_precision = PRECISION_TENTHS
    _attr_target_temperature_step = 0.5
    _attr_fan_modes = [FAN_AUTO, FAN_LOW, FAN_MEDIUM, FAN_HIGH]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.FAN_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )

    def __init__(self, coordinator: SabianetCoordinator, key: str) -> None:
        super().__init__(coordinator, key, "climate")
        unit = coordinator.data.units[key]
        modes = [HVACMode.OFF, HVACMode.HEAT, HVACMode.COOL, HVACMode.FAN_ONLY]
        if unit.four_pipe:
            modes.append(HVACMode.AUTO)
        self._attr_hvac_modes = modes

    @property
    def current_temperature(self) -> float | None:
        return self.unit.room_temp if self.unit else None

    @property
    def target_temperature(self) -> float | None:
        return self.unit.target if self.unit else None

    @property
    def min_temp(self) -> float:
        return self.unit.limits[0] if self.unit else 10.0

    @property
    def max_temp(self) -> float:
        return self.unit.limits[1] if self.unit else 30.0

    @property
    def hvac_mode(self) -> HVACMode | None:
        unit = self.unit
        if unit is None:
            return None
        if not unit.on:
            return HVACMode.OFF
        return _MODE_TO_HA[unit.mode]

    @property
    def hvac_action(self) -> HVACAction | None:
        unit = self.unit
        if unit is None:
            return None
        if not unit.on:
            return HVACAction.OFF
        if unit.thermo_request and unit.mode != MODE_FAN:
            return HVACAction.HEATING if unit.winter else HVACAction.COOLING
        if not unit.fan_stopped and unit.fan_output > 0:
            return HVACAction.FAN
        return HVACAction.IDLE

    @property
    def fan_mode(self) -> str | None:
        return _FAN_TO_HA.get(self.unit.fan) if self.unit else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        unit = self.unit
        if unit is None:
            return {}
        return {
            "zone": self.coordinator.data.zone_of(self._key),
            "address": unit.key,
            "set_point_summer": unit.set_summer,
            "set_point_winter": unit.set_winter,
            "set_point_in_use": unit.setpoint,
            "hotel_reduction_active": unit.set_point_reduction_active,
            "window_open": unit.window_open,
            "fan_output": unit.fan_output,
            "alarms": list(unit.alarms),
        }

    async def async_set_temperature(self, **kwargs: Any) -> None:
        changes: dict[str, Any] = {}
        if (temp := kwargs.get(ATTR_TEMPERATURE)) is not None:
            changes["setpoint"] = float(temp)
        if (hvac := kwargs.get("hvac_mode")) is not None:
            if hvac == HVACMode.OFF:
                changes["on"] = False
            else:
                changes["on"] = True
                changes["mode"] = _HA_TO_MODE[hvac]
        if changes:
            await self.coordinator.async_command(self._key, **changes)

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        if hvac_mode == HVACMode.OFF:
            await self.coordinator.async_command(self._key, on=False)
        else:
            await self.coordinator.async_command(
                self._key, on=True, mode=_HA_TO_MODE[hvac_mode]
            )

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        await self.coordinator.async_command(self._key, fan=_HA_TO_FAN[fan_mode])

    async def async_turn_on(self) -> None:
        await self.coordinator.async_command(self._key, on=True)

    async def async_turn_off(self) -> None:
        await self.coordinator.async_command(self._key, on=False)
