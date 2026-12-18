"""On/off settings of each fan coil."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import SabianetConfigEntry, SabianetCoordinator
from .entity import SabianetEntity
from .protocol import ACCESS_INSTALLER, ACCESS_READ, LOCK_KEYS, ParamDef


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SabianetConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    entities: list[SwitchEntity] = []
    for key, unit in coordinator.data.units.items():
        entities += [
            SabianetParamSwitch(coordinator, key, d)
            for d in unit.defs
            if d.kind == "bit" and d.access != ACCESS_READ
        ]
        entities += [SabianetLockSwitch(coordinator, key, k) for k in LOCK_KEYS]
    async_add_entities(entities)


class SabianetParamSwitch(SabianetEntity, SwitchEntity):
    """A function of the parameter block (sent with the whole block)."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: SabianetCoordinator, key: str, d: ParamDef) -> None:
        super().__init__(coordinator, key, f"param_{d.key}")
        self._param = d.key
        self._attr_translation_key = d.key
        if d.access == ACCESS_INSTALLER:
            self._attr_entity_registry_enabled_default = False

    @property
    def is_on(self) -> bool | None:
        unit = self.unit
        return bool(unit.params.get(self._param)) if unit else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_params(self._key, {self._param: True})

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_params(self._key, {self._param: False})


class SabianetLockSwitch(SabianetEntity, SwitchEntity):
    """Lock of the keypad on the fan coil (T-MB)."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: SabianetCoordinator, key: str, lock: str) -> None:
        super().__init__(coordinator, key, lock)
        self._lock_key = lock
        self._attr_translation_key = lock

    @property
    def is_on(self) -> bool | None:
        unit = self.unit
        return bool(unit.params.get(self._lock_key)) if unit else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_command(self._key, locks={self._lock_key: True})

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_command(self._key, locks={self._lock_key: False})
