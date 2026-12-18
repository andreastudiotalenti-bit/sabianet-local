"""Numeric settings of each fan coil."""
from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import SabianetConfigEntry, SabianetCoordinator
from .entity import SabianetEntity
from .protocol import ACCESS_INSTALLER, ACCESS_READ, ParamDef

LIMIT_KEYS = ("summer_min", "summer_max", "winter_min", "winter_max")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SabianetConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    entities: list[NumberEntity] = []
    for key, unit in coordinator.data.units.items():
        for d in unit.defs:
            if d.access == ACCESS_READ or d.kind not in ("int", "tenths"):
                continue
            if d.key in ("set_point_dead_zone", "dead_zone_range") and not unit.four_pipe:
                continue
            entities.append(SabianetParamNumber(coordinator, key, d))
        entities += [SabianetLimitNumber(coordinator, key, k) for k in LIMIT_KEYS]
    async_add_entities(entities)


class SabianetParamNumber(SabianetEntity, NumberEntity):
    """A value of the parameter block (sent with the whole block)."""

    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: SabianetCoordinator, key: str, d: ParamDef) -> None:
        super().__init__(coordinator, key, f"param_{d.key}")
        self._param = d.key
        self._attr_translation_key = d.key
        self._attr_native_min_value = d.min
        self._attr_native_max_value = d.max
        self._attr_native_step = d.step
        self._attr_native_unit_of_measurement = d.unit
        if d.access == ACCESS_INSTALLER:
            self._attr_entity_registry_enabled_default = False

    @property
    def native_value(self) -> float | None:
        unit = self.unit
        return unit.params.get(self._param) if unit else None

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set_params(self._key, {self._param: value})


class SabianetLimitNumber(SabianetEntity, NumberEntity):
    """Lowest / highest set point allowed in summer / winter."""

    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min_value = 10
    _attr_native_max_value = 30
    _attr_native_step = 0.5
    _attr_native_unit_of_measurement = "°C"

    def __init__(self, coordinator: SabianetCoordinator, key: str, limit: str) -> None:
        super().__init__(coordinator, key, f"limit_{limit}")
        self._limit = limit
        self._attr_translation_key = f"limit_{limit}"

    @property
    def native_value(self) -> float | None:
        unit = self.unit
        return unit.params.get(self._limit) if unit else None

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_command(self._key, limits={self._limit: value})
