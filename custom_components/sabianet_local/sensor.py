"""Readings of each fan coil."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfElectricPotential, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import SabianetConfigEntry, SabianetCoordinator
from .entity import SabianetEntity
from .protocol import ACCESS_READ, FanCoil

ALARM_TEXT = {
    "it": {
        "t1_fault": "Errore sonda T1",
        "t2_fault": "Errore sonda T2",
        "t3_fault": "Errore sonda T3",
        "condensate": "Livello condensa",
        "tmb_probe": "Sonda T-MB",
        "timekeeper_fault": "Errore orologio",
        "frost_alarm": "Allarme gelo",
        "none": "Nessuno",
    },
    "en": {
        "t1_fault": "T1 probe fault",
        "t2_fault": "T2 probe fault",
        "t3_fault": "T3 probe fault",
        "condensate": "Condensate level",
        "tmb_probe": "T-MB probe",
        "timekeeper_fault": "Clock fault",
        "frost_alarm": "Frost alarm",
        "none": "None",
    },
}


@dataclass(frozen=True, kw_only=True)
class SabianetSensorDescription(SensorEntityDescription):
    value: Callable[[FanCoil], Any]
    exists: Callable[[FanCoil], bool] = lambda u: True


_C = UnitOfTemperature.CELSIUS

SENSORS: tuple[SabianetSensorDescription, ...] = (
    SabianetSensorDescription(
        key="room_temperature",
        translation_key="room_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=_C,
        value=lambda u: u.room_temp,
    ),
    SabianetSensorDescription(
        key="water_temperature",
        translation_key="water_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=_C,
        value=lambda u: u.water_temp if -50 < u.water_temp < 150 else None,
    ),
    SabianetSensorDescription(
        key="t2_temperature",
        translation_key="t2_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=_C,
        value=lambda u: u.t2_temp if u.t2_probe else None,
        exists=lambda u: u.t2_probe,
    ),
    SabianetSensorDescription(
        key="set_point_in_use",
        translation_key="set_point_in_use",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=_C,
        value=lambda u: u.setpoint,
    ),
    SabianetSensorDescription(
        key="fan_output",
        translation_key="fan_output",
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda u: u.fan_output,
    ),
    SabianetSensorDescription(
        key="input_voltage",
        translation_key="input_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value=lambda u: u.input_volts,
    ),
    SabianetSensorDescription(
        key="last_contact",
        translation_key="last_contact",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value=lambda u: datetime.fromtimestamp(u.last_contact, timezone.utc)
        if u.last_contact
        else None,
    ),
    SabianetSensorDescription(
        key="dip_switches",
        translation_key="dip_switches",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value=lambda u: "".join("1" if v else "0" for v in u.dips.values()),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SabianetConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = []
    for key, unit in coordinator.data.units.items():
        entities += [
            SabianetSensor(coordinator, key, d) for d in SENSORS if d.exists(unit)
        ]
        entities.append(SabianetAlarmSensor(coordinator, key))
        entities += [
            SabianetParamSensor(coordinator, key, d.key)
            for d in unit.defs
            if d.access == ACCESS_READ and not d.key.startswith(("lock_", "summer_", "winter_"))
        ]
        entities += [
            SabianetCounterSensor(coordinator, key, i)
            for i in range(len(unit.counters))
        ]
    async_add_entities(entities)


class SabianetSensor(SabianetEntity, SensorEntity):
    entity_description: SabianetSensorDescription

    def __init__(
        self,
        coordinator: SabianetCoordinator,
        key: str,
        description: SabianetSensorDescription,
    ) -> None:
        super().__init__(coordinator, key, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        unit = self.unit
        return self.entity_description.value(unit) if unit else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.key == "dip_switches" and self.unit:
            return dict(self.unit.dips)
        return None


class SabianetAlarmSensor(SabianetEntity, SensorEntity):
    """Active alarms, as text."""

    _attr_translation_key = "alarms"

    def __init__(self, coordinator: SabianetCoordinator, key: str) -> None:
        super().__init__(coordinator, key, "alarms")

    def _texts(self) -> dict[str, str]:
        lang = (self.hass.config.language or "en")[:2] if self.hass else "en"
        return ALARM_TEXT.get(lang, ALARM_TEXT["en"])

    @property
    def native_value(self) -> str | None:
        unit = self.unit
        if unit is None:
            return None
        text = self._texts()
        if not unit.alarms:
            return text["none"]
        return ", ".join(text.get(a, a) for a in unit.alarms)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        unit = self.unit
        return {"codes": list(unit.alarms), "count": len(unit.alarms)} if unit else None


class SabianetParamSensor(SabianetEntity, SensorEntity):
    """A parameter we only read."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: SabianetCoordinator, key: str, param: str) -> None:
        super().__init__(coordinator, key, f"param_{param}")
        self._param = param
        self._attr_translation_key = param

    @property
    def native_value(self) -> Any:
        unit = self.unit
        return unit.params.get(self._param) if unit else None


class SabianetCounterSensor(SabianetEntity, SensorEntity):
    """Raw counters of the fan coil (meaning not documented by the panel)."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_translation_key = "counter"

    def __init__(self, coordinator: SabianetCoordinator, key: str, index: int) -> None:
        super().__init__(coordinator, key, f"counter_{index + 1}")
        self._index = index
        self._attr_translation_placeholders = {"number": str(index + 1)}

    @property
    def native_value(self) -> int | None:
        unit = self.unit
        if unit is None or self._index >= len(unit.counters):
            return None
        return unit.counters[self._index]
