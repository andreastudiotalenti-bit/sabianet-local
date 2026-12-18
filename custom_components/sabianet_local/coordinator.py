"""Polls the SabiaNet panel and sends commands to it."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
import logging
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import SabianetClient
from .const import DOMAIN, OPTIMISTIC_SECONDS, REFRESH_AFTER_COMMAND, SCAN_INTERVAL
from .protocol import (
    CMD_START_TMB_CLOCK,
    Command,
    FanCoil,
    SabianetError,
    build_command,
    build_param_command,
    build_tmb_clock_command,
    decode_groups,
    decode_names,
    decode_status,
    merge_wanted,
    same_wanted,
)

_LOGGER = logging.getLogger(__name__)


@dataclass
class SabianetData:
    """Everything read from the panel."""

    system: dict[str, Any] = field(default_factory=dict)
    units: dict[str, FanCoil] = field(default_factory=dict)
    names: dict[str, dict[str, Any]] = field(default_factory=dict)
    groups: dict[int, str] = field(default_factory=dict)

    def name_of(self, key: str) -> str:
        name = (self.names.get(key) or {}).get("name")
        return name or f"Fan coil {key.split('.')[-1]}"

    def zone_of(self, key: str) -> str | None:
        group = (self.names.get(key) or {}).get("group")
        return self.groups.get(group) if group else None


type SabianetConfigEntry = ConfigEntry[SabianetCoordinator]


class SabianetCoordinator(DataUpdateCoordinator[SabianetData]):
    """Reads /status, /units and /groups every 30 seconds."""

    config_entry: SabianetConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: SabianetConfigEntry, client: SabianetClient
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
        )
        self.client = client
        self._lock = asyncio.Lock()
        # key -> (state we asked for, time it stops winning)
        self._wanted: dict[str, tuple[FanCoil, float]] = {}
        self._later: list[Callable[[], None]] = []

    async def _async_update_data(self) -> SabianetData:
        try:
            status = await self.client.get_status()
            units_data = await self.client.get_units()
            groups_data = await self.client.get_groups()
        except SabianetError as err:
            raise UpdateFailed(str(err)) from err

        units = decode_status(status)
        now = time.monotonic()
        for key, (wanted, until) in list(self._wanted.items()):
            real = units.get(key)
            if real is None or now > until or same_wanted(real, wanted):
                del self._wanted[key]
            else:
                units[key] = merge_wanted(real, wanted)

        names = decode_names(units_data)
        for key, value in decode_names(groups_data).items():
            names.setdefault(key, value)
        return SabianetData(
            system=status.get("system") or {},
            units=units,
            names=names,
            groups=decode_groups(groups_data),
        )

    def _unit(self, key: str) -> FanCoil:
        unit = self.data.units.get(key) if self.data else None
        if unit is None:
            raise HomeAssistantError(f"Fan coil {key} not found")
        if unit.dips.get("slave"):
            raise HomeAssistantError("This fan coil is a slave: change its master")
        return unit

    async def _send(self, unit: FanCoil, start: int, data: str) -> None:
        try:
            await self.client.send_command(unit.add1, unit.add2, unit.add3, start, data)
        except SabianetError as err:
            raise HomeAssistantError(f"SabiaNet command failed: {err}") from err

    async def _run(self, key: str, make: Callable[[FanCoil], Command]) -> None:
        async with self._lock:
            unit = self._unit(key)
            try:
                cmd = make(unit)
            except ValueError as err:
                raise HomeAssistantError(str(err)) from err
            await self._send(unit, cmd.start, cmd.data)
            self._wanted[key] = (cmd.expected, time.monotonic() + OPTIMISTIC_SECONDS)
            self.data.units[key] = cmd.expected
            self.async_update_listeners()
        self._schedule_refresh()

    async def async_command(self, key: str, **changes: Any) -> None:
        """Change on/off, mode, fan, set point, limits or locks of one fan coil."""
        await self._run(key, lambda unit: build_command(unit, **changes))

    async def async_set_params(self, key: str, changes: dict[str, Any]) -> None:
        """Change values of the parameter block of one fan coil."""
        await self._run(key, lambda unit: build_param_command(unit, changes))

    async def async_sync_tmb_clock(self, key: str) -> None:
        """Set the clock of the fan coil's T-MB keypad to Home Assistant's time."""
        now = dt_util.now()
        async with self._lock:
            unit = self._unit(key)
            try:
                data = build_tmb_clock_command(
                    unit, now.hour, now.minute, now.isoweekday()
                )
            except ValueError as err:
                raise HomeAssistantError(str(err)) from err
            await self._send(unit, CMD_START_TMB_CLOCK, data)

    @callback
    def _schedule_refresh(self) -> None:
        @callback
        def _refresh(_now: Any) -> None:
            self.hass.async_create_task(self.async_request_refresh())

        self._later = self._later[-10:]
        for delay in REFRESH_AFTER_COMMAND:
            self._later.append(async_call_later(self.hass, delay, _refresh))

    async def async_shutdown(self) -> None:
        for cancel in self._later:
            cancel()
        self._later.clear()
        await super().async_shutdown()
