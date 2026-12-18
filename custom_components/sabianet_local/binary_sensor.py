"""On/off readings of each fan coil."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import SabianetConfigEntry, SabianetCoordinator
from .entity import SabianetEntity
from .protocol import FanCoil


@dataclass(frozen=True, kw_only=True)
class SabianetBinaryDescription(BinarySensorEntityDescription):
    value: Callable[[FanCoil], bool]
    exists: Callable[[FanCoil], bool] = lambda u: True
    number: str | None = None


_DIAG = EntityCategory.DIAGNOSTIC

BINARY_SENSORS: list[SabianetBinaryDescription] = [
    SabianetBinaryDescription(
        key="thermo_request",
        translation_key="thermo_request",
        value=lambda u: u.thermo_request,
    ),
    SabianetBinaryDescription(
        key="fan_running",
        translation_key="fan_running",
        device_class=BinarySensorDeviceClass.RUNNING,
        value=lambda u: not u.fan_stopped and u.fan_output > 0,
    ),
    SabianetBinaryDescription(
        key="problem",
        translation_key="problem",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value=lambda u: bool(u.alarms),
    ),
    SabianetBinaryDescription(
        key="window_open",
        translation_key="window_open",
        device_class=BinarySensorDeviceClass.WINDOW,
        value=lambda u: u.window_open,
    ),
    SabianetBinaryDescription(
        key="hotel_reduction_active",
        translation_key="hotel_reduction_active",
        value=lambda u: u.set_point_reduction_active,
    ),
    SabianetBinaryDescription(
        key="heater_on",
        translation_key="heater_on",
        device_class=BinarySensorDeviceClass.HEAT,
        value=lambda u: u.heater_on,
        exists=lambda u: u.heater_present,
    ),
    SabianetBinaryDescription(
        key="remote_off",
        translation_key="remote_off",
        entity_category=_DIAG,
        value=lambda u: u.remote_off,
    ),
    SabianetBinaryDescription(
        key="season_transition",
        translation_key="season_transition",
        entity_category=_DIAG,
        entity_registry_enabled_default=False,
        value=lambda u: u.season_transition,
    ),
    SabianetBinaryDescription(
        key="input_in1",
        translation_key="input_in1",
        entity_category=_DIAG,
        entity_registry_enabled_default=False,
        value=lambda u: u.in1,
    ),
    SabianetBinaryDescription(
        key="input_in2",
        translation_key="input_in2",
        entity_category=_DIAG,
        entity_registry_enabled_default=False,
        value=lambda u: u.in2,
    ),
    SabianetBinaryDescription(
        key="lnc",
        translation_key="lnc",
        entity_category=_DIAG,
        entity_registry_enabled_default=False,
        value=lambda u: u.lnc,
    ),
    SabianetBinaryDescription(
        key="lna",
        translation_key="lna",
        entity_category=_DIAG,
        entity_registry_enabled_default=False,
        value=lambda u: u.lna,
    ),
    SabianetBinaryDescription(
        key="tmb_plus3_mode",
        translation_key="tmb_plus3_mode",
        entity_category=_DIAG,
        entity_registry_enabled_default=False,
        value=lambda u: u.tmb_plus3_mode,
        exists=lambda u: u.fw_internal >= 3,
    ),
    SabianetBinaryDescription(
        key="tmb_ntc_off",
        translation_key="tmb_ntc_off",
        entity_category=_DIAG,
        entity_registry_enabled_default=False,
        value=lambda u: u.tmb_ntc_off,
        exists=lambda u: u.fw_internal >= 3,
    ),
] + [
    SabianetBinaryDescription(
        key=f"relay_{n}",
        translation_key="relay",
        number=str(n),
        device_class=BinarySensorDeviceClass.RUNNING,
        entity_category=_DIAG,
        entity_registry_enabled_default=False,
        value=lambda u, i=n - 1: u.relays[i],
    )
    for n in range(1, 8)
]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SabianetConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        SabianetBinarySensor(coordinator, key, d)
        for key, unit in coordinator.data.units.items()
        for d in BINARY_SENSORS
        if d.exists(unit)
    )


class SabianetBinarySensor(SabianetEntity, BinarySensorEntity):
    entity_description: SabianetBinaryDescription

    def __init__(
        self,
        coordinator: SabianetCoordinator,
        key: str,
        description: SabianetBinaryDescription,
    ) -> None:
        super().__init__(coordinator, key, description.key)
        self.entity_description = description
        if description.number:
            self._attr_translation_placeholders = {"number": description.number}

    @property
    def is_on(self) -> bool | None:
        unit = self.unit
        return self.entity_description.value(unit) if unit else None
