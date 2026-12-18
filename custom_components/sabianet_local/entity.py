"""Base entity for one fan coil."""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import SabianetCoordinator
from .protocol import FanCoil


class SabianetEntity(CoordinatorEntity[SabianetCoordinator]):
    """An entity tied to one fan coil of the panel."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: SabianetCoordinator, key: str, suffix: str) -> None:
        super().__init__(coordinator)
        self._key = key
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_{key}_{suffix}"
        unit = coordinator.data.units[key]
        name = coordinator.data.name_of(key)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry_id}_{key}")},
            name=name,
            manufacturer="Sabiana",
            model=unit.product,
            model_id=str(unit.unit_type),
            sw_version=f"{unit.firmware // 100}.{unit.firmware % 100}",
            suggested_area=name,
        )

    @property
    def unit(self) -> FanCoil | None:
        if not self.coordinator.data:
            return None
        return self.coordinator.data.units.get(self._key)

    @property
    def available(self) -> bool:
        unit = self.unit
        return super().available and unit is not None and unit.error == 0
