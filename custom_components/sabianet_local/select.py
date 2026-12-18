"""Choice settings of each fan coil."""
from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import SabianetConfigEntry, SabianetCoordinator
from .entity import SabianetEntity
from .protocol import ACCESS_INSTALLER, ACCESS_READ, ParamDef


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SabianetConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        SabianetParamSelect(coordinator, key, d)
        for key, unit in coordinator.data.units.items()
        for d in unit.defs
        if d.kind == "bits3" and d.options and d.access != ACCESS_READ
    )


class SabianetParamSelect(SabianetEntity, SelectEntity):
    """A choice of the parameter block (sent with the whole block)."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: SabianetCoordinator, key: str, d: ParamDef) -> None:
        super().__init__(coordinator, key, f"param_{d.key}")
        self._param = d.key
        self._options = list(d.options or ())
        self._attr_options = self._options
        self._attr_translation_key = d.key
        if d.access == ACCESS_INSTALLER:
            self._attr_entity_registry_enabled_default = False

    @property
    def current_option(self) -> str | None:
        unit = self.unit
        if unit is None:
            return None
        value = unit.params.get(self._param)
        if isinstance(value, int) and 0 <= value < len(self._options):
            return self._options[value]
        return None

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_set_params(
            self._key, {self._param: self._options.index(option)}
        )
