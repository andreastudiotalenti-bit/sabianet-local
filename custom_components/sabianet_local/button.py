"""Buttons of each fan coil."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import SabianetConfigEntry, SabianetCoordinator
from .entity import SabianetEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SabianetConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        SabianetClockButton(coordinator, key)
        for key, unit in coordinator.data.units.items()
        if unit.tmb_present and unit.fw_internal >= 4
    )


class SabianetClockButton(SabianetEntity, ButtonEntity):
    """Set the clock of the T-MB keypad to Home Assistant's time."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "sync_tmb_clock"

    def __init__(self, coordinator: SabianetCoordinator, key: str) -> None:
        super().__init__(coordinator, key, "sync_tmb_clock")

    async def async_press(self) -> None:
        await self.coordinator.async_sync_tmb_clock(self._key)
