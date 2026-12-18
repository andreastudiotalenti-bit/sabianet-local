"""Decode and encode the data of a Sabiana SabiaNet touch panel.

This module has no Home Assistant imports, so it can be tested on its own.

The panel answers ``GET /status`` with one entry per fan coil.  Each entry has
hex strings (``sysIdentification``, ``sysStatus``, ``sysParameters``,
``sysCounters``) made of 16 bit words, 4 hex characters each.  Words are
numbered from 1, as in the panel's own web page.

Two kinds of command exist, both sent with ``POST /cmd``:

* ``start=1792``: on/off, mode, fan, current set point, set point limits and
  keypad locks, always all together (what the panel's thermostat page sends);
* ``start=768``: the whole parameter block (what the panel's "advanced
  settings" page sends).

Every command sends back unchanged all the values it does not change.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
import json
from typing import Any

MODE_COOL = "C"
MODE_HEAT = "H"
MODE_FAN = "F"
MODE_AUTO = "A"

FAN_AUTO = "A"

# Unit types decoded with the same layout (TMB fan coils and cassettes).
SUPPORTED_TYPES = {5000, 5001, 5002, 5003, 5010}
# Units with an ECM (0-10 V) fan motor.
ECM_TYPES = {5001, 5003, 5010}

PRODUCT_NAMES = {
    5000: "Asynchronous Cassette",
    5001: "ECM Cassette",
    5002: "Asynchronous FanCoil",
    5003: "ECM FanCoil",
    5010: "ECM Jumbo Cassette",
}

CMD_START_VENT_UNIT = 1792
CMD_START_PARAMETERS = 768
CMD_START_TMB_CLOCK = 1029

_MODE_CODE = {MODE_COOL: 0, MODE_HEAT: 8, MODE_FAN: 16, MODE_AUTO: 24}
_FAN_CODE = {FAN_AUTO: 0, 1: 2, 2: 4, 3: 6}

ALARM_NAMES = (
    "t1_fault",
    "t2_fault",
    "t3_fault",
    "condensate",
    None,
    "tmb_probe",
    "timekeeper_fault",
    "frost_alarm",
)

ACCESS_USER = "user"  # writable, shown by default
ACCESS_INSTALLER = "installer"  # writable, hidden by default
ACCESS_READ = "read"  # read only


class SabianetError(Exception):
    """The panel answered with an error or with data we cannot read."""


# ---------------------------------------------------------------- low level
def _word(block: str, n: int) -> int:
    part = block[4 * n - 4 : 4 * n]
    if len(part) != 4:
        raise SabianetError(f"word {n} missing")
    return int(part, 16)


def _signed(block: str, n: int) -> int:
    value = _word(block, n)
    return value - 65536 if value >= 32768 else value


def _tenths(block: str, n: int) -> float:
    return _signed(block, n) / 10


def _set_word(block: str, n: int, value: int) -> str:
    if len(block) < 4 * n:
        raise SabianetError(f"word {n} missing")
    if value < 0:
        value += 65536
    return block[: 4 * n - 4] + f"{value & 0xFFFF:04X}" + block[4 * n :]


def _hi(value: int) -> int:
    return (value >> 8) & 0xFF


def _lo(value: int) -> int:
    return value & 0xFF


def _bit(value: int, k: int) -> bool:
    return bool((value >> k) & 1)


def _h4(value: int) -> str:
    if value < 0:
        value += 65536
    return f"{value & 0xFFFF:04X}"


def _t10(value: float) -> int:
    return int(round(value * 10))


def _panel_bit(t: int) -> int:
    """Bit number in the word for a panel 'PAR_BIT' position."""
    t %= 16
    return t + 8 if t < 8 else t - 8


# ---------------------------------------------------------------- parameters
@dataclass(frozen=True)
class ParamDef:
    """One parameter of the fan coil parameter block."""

    key: str
    kind: str  # int | tenths | bit | bits3
    register: int
    bit: int = 0
    access: str = ACCESS_READ
    unit: str | None = None
    min: float = 0
    max: float = 0
    step: float = 0.1
    options: tuple[str, ...] | None = None  # for bits3: labels of the values

    def decode(self, block: str) -> Any:
        if self.kind == "int":
            return _signed(block, self.register)
        if self.kind == "tenths":
            return _tenths(block, self.register)
        word = _word(block, self.register)
        if self.kind == "bit":
            return _bit(word, _panel_bit(self.bit))
        if self.kind == "bits3":
            return sum(
                (1 << i) for i in range(3) if _bit(word, _panel_bit(self.bit + i))
            )
        raise ValueError(self.kind)

    def encode(self, block: str, value: Any) -> str:
        if self.kind == "int":
            return _set_word(block, self.register, int(round(value)))
        if self.kind == "tenths":
            return _set_word(block, self.register, _t10(float(value)))
        word = _word(block, self.register)
        if self.kind == "bit":
            pos = _panel_bit(self.bit)
            word = (word | (1 << pos)) if value else (word & ~(1 << pos))
            return _set_word(block, self.register, word)
        if self.kind == "bits3":
            value = int(value)
            for i in range(3):
                pos = _panel_bit(self.bit + i)
                word = (word | (1 << pos)) if (value >> i) & 1 else (word & ~(1 << pos))
            return _set_word(block, self.register, word)
        raise ValueError(self.kind)


def internal_firmware(unit_type: int, firmware: int) -> int:
    """Feature level of the controller firmware, as the panel computes it."""
    if unit_type in (5000, 5001):
        if firmware < 52:
            return 0
        return {52: 1, 53: 1, 54: 2, 55: 3}.get(firmware, 4)
    if unit_type == 5010:
        return 4
    if firmware < 58:
        return 0
    return {58: 1, 59: 2, 60: 3}.get(firmware, 4)


def param_defs(unit_type: int, firmware: int) -> list[ParamDef]:
    """The parameters of one unit, following the panel's own list."""
    fw = internal_firmware(unit_type, firmware)
    U, I, R = ACCESS_USER, ACCESS_INSTALLER, ACCESS_READ
    C, S, M, V = "°C", "s", "min", "V"
    p: list[ParamDef] = [
        ParamDef("offset_ntc_probe", "tenths", 1, access=U, unit=C, min=-3, max=3),
        ParamDef("set_point_summer", "tenths", 2, access=U, unit=C, min=10, max=30),
        ParamDef("set_point_winter", "tenths", 3, access=U, unit=C, min=10, max=30),
        ParamDef("t2_change_fan_to_cool", "tenths", 4, access=I, unit=C, min=12, max=22),
        ParamDef("t2_change_fan_to_heat", "tenths", 5, access=I, unit=C, min=28, max=36),
        ParamDef("t2_change_hysteresis", "tenths", 6, access=I, unit=C, min=2, max=5),
        ParamDef("fan_on_heat", "tenths", 7, access=I, unit=C, min=30, max=40),
        ParamDef("fan_on_cool", "tenths", 8, access=I, unit=C, min=10, max=25),
        ParamDef("t3_hysteresis_for_fan", "tenths", 9, access=I, unit=C, min=2, max=8),
        ParamDef("fan_off_time", "int", 10, access=I, unit=M, min=5, max=13, step=1),
        ParamDef("rl2_on_time", "int", 11, access=I, unit=S, min=30, max=120, step=1),
        ParamDef("post_fan_time", "int", 12, access=I, unit=S, min=5, max=240, step=1),
        ParamDef("hysteresis_on_set", "tenths", 13, access=U, unit=C, min=0.5, max=2),
        ParamDef("set_point_dead_zone", "tenths", 14, access=U, unit=C, min=18, max=30),
        ParamDef("dead_zone_range", "tenths", 15, access=I, unit=C, min=1, max=6),
    ]
    if unit_type in (5002, 5003):
        p.append(
            ParamDef("decompensation_t1_delta", "tenths", 16, access=I, unit=C, min=0.5, max=2)
        )
    if unit_type in ECM_TYPES:
        p += [
            ParamDef("fan_min_volts", "tenths", 17, access=I, unit=V, min=1, max=6),
            ParamDef("fan_med_volts", "tenths", 18, access=I, unit=V, min=3, max=8),
            ParamDef("fan_max_volts", "tenths", 19, access=I, unit=V, min=6, max=10),
            ParamDef("auto_winter_min_volts", "tenths", 20, access=I, unit=V, min=1, max=6),
            ParamDef("auto_winter_max_volts", "tenths", 21, access=I, unit=V, min=5, max=10),
            ParamDef("auto_summer_min_volts", "tenths", 34, access=I, unit=V, min=1, max=6),
            ParamDef("auto_summer_max_volts", "tenths", 35, access=I, unit=V, min=5, max=10),
        ]
    p += [
        ParamDef("proportional_band_summer", "tenths", 22, access=U, unit=C, min=2, max=6),
        ParamDef("proportional_band_winter", "tenths", 23, access=U, unit=C, min=2, max=6),
        ParamDef("set_variation_range_from_tmb", "tenths", 24, access=I, unit=C, min=-9, max=9),
    ]
    if unit_type in (5000, 5001, 5010):
        p += [
            ParamDef("delay_pump_time", "int", 25, access=I, unit=S, min=0, max=300, step=1),
            ParamDef("off_time_pump_summer", "int", 26, access=I, unit=M, min=30, max=90, step=1),
            ParamDef("on_time_pump_summer", "int", 27, access=I, unit=M, min=0, max=5, step=1),
        ]
    p += [
        ParamDef("network_group", "int", 28, access=R),
        ParamDef("summer_min", "tenths", 29, access=R, unit=C),
        ParamDef("summer_max", "tenths", 30, access=R, unit=C),
        ParamDef("winter_min", "tenths", 31, access=R, unit=C),
        ParamDef("winter_max", "tenths", 32, access=R, unit=C),
        ParamDef("lock_all", "bit", 33, bit=8),
        ParamDef("lock_on_off", "bit", 33, bit=9),
        ParamDef("lock_mode", "bit", 33, bit=10),
        ParamDef("lock_set_point", "bit", 33, bit=11),
        ParamDef("lock_fan", "bit", 33, bit=12),
        ParamDef("anti_freeze_on", "bit", 38, bit=10, access=U),
        ParamDef("anti_freeze_temp", "tenths", 36, access=U, unit=C, min=4, max=8),
        ParamDef("energy_saving_on", "bit", 38, bit=11, access=U),
        ParamDef("energy_saving_delta_t", "tenths", 37, access=U, unit=C, min=3, max=8),
    ]
    if fw >= 2 and unit_type in (5002, 5003):
        p.append(ParamDef("iaq_on", "bit", 38, bit=12, access=U))
    if fw >= 3:
        p += [
            ParamDef("set_variation_plus3_mode", "tenths", 39, access=I, unit=C, min=-9, max=9),
            ParamDef("set_point_reduction_on", "bit", 38, bit=13, access=U),
            ParamDef(
                "set_point_reduction_value",
                "bits3",
                38,
                bit=14,
                access=U,
                options=("3", "4", "5", "6"),
            ),
        ]
    return p


# ---------------------------------------------------------------- fan coil
@dataclass(frozen=True)
class FanCoil:
    """State of one fan coil, as read from the panel."""

    add1: int
    add2: int
    add3: int
    unit_type: int
    firmware: int
    fw_internal: int
    protocol: int
    serial: str
    error: int
    last_contact: int
    raw_status: str
    raw_params: str
    raw_counters: str
    # status block
    room_temp: float
    t2_temp: float
    water_temp: float
    input_volts: float
    t2_probe: bool
    t3_probe: bool
    tmb_present: bool
    ir_present: bool
    heater_present: bool
    iaq_available: bool
    auto_mode_available: bool
    on: bool
    only_vent: bool
    dead_zone: bool
    season_transition: bool
    winter: bool
    thermo_request: bool
    heater_on: bool
    relays: tuple[bool, ...]
    in1: bool
    in2: bool
    lnc: bool
    lna: bool
    fan_output: float
    fan_auto: bool
    fan_stopped: bool
    fan_level: int  # nominal speed 1-3 (meaningful when fan_auto is False)
    tmb_plus3_mode: bool
    tmb_ntc_off: bool
    alarms: tuple[str, ...]
    # dip switches (word 5)
    four_pipe: bool
    dips: dict[str, bool] = field(default_factory=dict)
    # parameter block
    params: dict[str, Any] = field(default_factory=dict)
    defs: tuple[ParamDef, ...] = field(default_factory=tuple)

    # handy names for the most used parameters
    @property
    def set_summer(self) -> float:
        return self.params["set_point_summer"]

    @property
    def set_winter(self) -> float:
        return self.params["set_point_winter"]

    @property
    def set_dead_zone(self) -> float:
        return self.params["set_point_dead_zone"]

    @property
    def summer_min(self) -> float:
        return self.params["summer_min"]

    @property
    def summer_max(self) -> float:
        return self.params["summer_max"]

    @property
    def winter_min(self) -> float:
        return self.params["winter_min"]

    @property
    def winter_max(self) -> float:
        return self.params["winter_max"]

    @property
    def locks(self) -> dict[str, bool]:
        return {k: bool(self.params[k]) for k in LOCK_KEYS}

    @property
    def key(self) -> str:
        return f"{self.add1}.{self.add2}.{self.add3}"

    @property
    def product(self) -> str:
        return PRODUCT_NAMES.get(self.unit_type, str(self.unit_type))

    @property
    def is_ecm(self) -> bool:
        return self.unit_type in ECM_TYPES

    @property
    def window_open(self) -> bool:
        """IN2 contact closed and hotel mode off (as the panel shows it)."""
        return self.in2 and not self.params.get("set_point_reduction_on", False)

    @property
    def set_point_reduction_active(self) -> bool:
        return self.in2 and bool(self.params.get("set_point_reduction_on", False))

    @property
    def remote_off(self) -> bool:
        """Remote on/off contact (IN1) is open."""
        return not self.dips.get("in1_season", False) and not self.in1

    @property
    def mode(self) -> str:
        if self.four_pipe and self.dead_zone:
            return MODE_AUTO
        if self.only_vent:
            return MODE_FAN
        if self.winter:
            return MODE_HEAT
        return MODE_COOL

    @property
    def fan(self) -> str | int:
        return FAN_AUTO if self.fan_auto else self.fan_level

    def setpoint_for(self, mode: str) -> float:
        if mode == MODE_AUTO:
            return self.set_dead_zone
        if mode == MODE_HEAT:
            return self.set_winter
        if mode == MODE_COOL:
            return self.set_summer
        return self.set_winter if self.winter else self.set_summer

    @property
    def setpoint(self) -> float:
        """Set point the unit is using (with hotel reduction, if active)."""
        sp = self.setpoint_for(self.mode)
        if self.set_point_reduction_active:
            red = self.params.get("set_point_reduction_value", 0) + 3
            sp = sp - red if self.winter else sp + red
        return sp

    @property
    def target(self) -> float:
        """Set point chosen by the user (without hotel reduction)."""
        return self.setpoint_for(self.mode)

    def limits_for(self, mode: str) -> tuple[float, float]:
        if mode == MODE_HEAT or (mode in (MODE_FAN, MODE_AUTO) and self.winter):
            low, high = self.winter_min, self.winter_max
        else:
            low, high = self.summer_min, self.summer_max
        if low >= high:
            return 10.0, 30.0
        return low, high

    @property
    def limits(self) -> tuple[float, float]:
        return self.limits_for(self.mode)

    def param_def(self, key: str) -> ParamDef:
        for d in self.defs:
            if d.key == key:
                return d
        raise KeyError(key)

    @property
    def counters(self) -> tuple[int, ...]:
        """The 32 bit counters of the counter block (meaning not documented)."""
        raw = self.raw_counters
        return tuple(int(raw[i : i + 8], 16) for i in range(0, len(raw) - 7, 8))


LOCK_KEYS = ("lock_all", "lock_on_off", "lock_mode", "lock_set_point", "lock_fan")
_LOCK_FLAG = {
    "lock_all": 256,
    "lock_on_off": 512,
    "lock_mode": 1024,
    "lock_set_point": 2048,
    "lock_fan": 4096,
}

# Fields of the status block a 1792 command changes.
CONTROL_FIELDS = ("on", "only_vent", "dead_zone", "winter", "fan_auto", "fan_level")


def parse_json(text: str) -> dict[str, Any]:
    """Read a panel answer and return its ``data`` part."""
    try:
        doc = json.loads(text)
    except ValueError as err:
        raise SabianetError("answer is not JSON") from err
    if not isinstance(doc, dict) or doc.get("error"):
        raise SabianetError(f"panel error: {str(doc)[:200]}")
    data = doc.get("data")
    if not isinstance(data, dict):
        raise SabianetError("answer has no data")
    return data


def _dips(w5: int) -> dict[str, bool]:
    # getBitToBitNoInversion: n[15] is bit 0, n[6] is bit 9
    return {
        "four_pipe": _bit(w5, 0),
        "thermostat_on_fan": _bit(w5, 1),
        "t3_on": _bit(w5, 2),
        "t3_winter_and_summer": _bit(w5, 3),
        "fan_with_thermostat": _bit(w5, 4),
        "heater_managed": _bit(w5, 5),
        "heater_on_t2": _bit(w5, 6),
        "rl7_pump": _bit(w5, 7),
        "in1_season": _bit(w5, 8),
        "slave": _bit(w5, 9),
    }


def decode_unit(item: dict[str, Any]) -> FanCoil | None:
    """Decode one entry of ``/status``.  Returns None for unsupported units."""
    ident = item.get("sysIdentification") or ""
    status = item.get("sysStatus") or ""
    params = item.get("sysParameters") or ""
    try:
        unit_type = int(ident[40:44], 10)
    except ValueError:
        return None
    if unit_type not in SUPPORTED_TYPES:
        return None

    w12 = _word(ident, 12)
    firmware = 100 * _hi(w12) + _lo(w12)
    fw_internal = internal_firmware(unit_type, firmware)
    defs = tuple(param_defs(unit_type, firmware))

    w5 = _word(status, 5)
    w6 = _word(status, 6)
    w7 = _word(status, 7)
    w8 = _word(status, 8)
    w10 = _word(status, 10)
    w11 = _word(status, 11)
    hi6, lo6 = _hi(w6), _lo(w6)
    hi11 = _hi(w11)

    if _bit(hi11, 2):
        level = 1
    elif _bit(hi11, 3):
        level = 2
    else:
        level = 3

    lnc, lna = _bit(_hi(w8), 2), _bit(_hi(w8), 3)
    if unit_type in (5002, 5003) and lnc and lna:
        lnc = lna = False

    plus3 = ntc_off = False
    if fw_internal >= 3:
        w12s = _word(status, 12)
        plus3, ntc_off = _bit(_hi(w12s), 0), _bit(_hi(w12s), 1)

    dips = _dips(w5)
    if unit_type in (5000, 5001, 5010):
        dips["in1_season"] = False

    return FanCoil(
        add1=int(item.get("add1", 0)),
        add2=int(item.get("add2", 0)),
        add3=int(item.get("add3", 0)),
        unit_type=unit_type,
        firmware=firmware,
        fw_internal=fw_internal,
        protocol=_lo(_word(ident, 13)),
        serial=ident[0:4],
        error=int(item.get("error", 0) or 0),
        last_contact=int(item.get("lastContact", 0) or 0),
        raw_status=status,
        raw_params=params,
        raw_counters=item.get("sysCounters") or "",
        room_temp=_tenths(status, 1),
        t2_temp=_tenths(status, 2),
        water_temp=_tenths(status, 3),
        input_volts=_tenths(status, 4),
        iaq_available=_bit(lo6, 0),
        t3_probe=_bit(lo6, 2),
        auto_mode_available=_bit(lo6, 3),
        heater_present=_bit(lo6, 5),
        tmb_present=_bit(lo6, 6),
        ir_present=_bit(lo6, 7),
        on=_bit(hi6, 0),
        only_vent=_bit(hi6, 1),
        dead_zone=_bit(hi6, 2),
        season_transition=_bit(hi6, 3),
        winter=_bit(hi6, 4),
        t2_probe=_bit(hi6, 5),
        thermo_request=_bit(hi6, 6),
        heater_on=_bit(hi6, 7),
        relays=tuple(_bit(_hi(w7), k) for k in range(7)),
        in2=_bit(_hi(w8), 0),
        in1=_bit(_hi(w8), 1),
        lnc=lnc,
        lna=lna,
        fan_output=_hi(_word(status, 9)) / 10,
        fan_auto=_bit(hi11, 0),
        fan_stopped=_bit(hi11, 1),
        fan_level=level,
        tmb_plus3_mode=plus3,
        tmb_ntc_off=ntc_off,
        alarms=tuple(
            name for k, name in enumerate(ALARM_NAMES) if name and _bit(_hi(w10), k)
        ),
        four_pipe=dips["four_pipe"],
        dips=dips,
        params={d.key: d.decode(params) for d in defs},
        defs=defs,
    )


def with_params(unit: FanCoil, raw_params: str) -> FanCoil:
    """The same unit with another parameter block."""
    return replace(
        unit,
        raw_params=raw_params,
        params={d.key: d.decode(raw_params) for d in unit.defs},
    )


def decode_status(data: dict[str, Any]) -> dict[str, FanCoil]:
    """Decode the ``data`` part of ``/status``."""
    units: dict[str, FanCoil] = {}
    for item in data.get("data") or []:
        if not isinstance(item, dict):
            continue
        try:
            unit = decode_unit(item)
        except (SabianetError, ValueError, KeyError):
            continue
        if unit is not None:
            units[unit.key] = unit
    return units


def decode_names(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Names and groups of the units, from ``/units`` or ``/groups``."""
    out: dict[str, dict[str, Any]] = {}
    for ext in data.get("unitExt") or []:
        key = f"{ext.get('add1', 0)}.{ext.get('add2', 0)}.{ext.get('add3', 0)}"
        out[key] = {"name": (ext.get("name") or "").strip(), "group": ext.get("group")}
    return out


def decode_groups(data: dict[str, Any]) -> dict[int, str]:
    return {
        int(g["idGroup"]): (g.get("name") or "").strip()
        for g in data.get("group") or []
        if "idGroup" in g
    }


# ---------------------------------------------------------------- commands
@dataclass(frozen=True)
class Command:
    start: int
    data: str
    expected: FanCoil


def build_command(
    unit: FanCoil,
    *,
    on: bool | None = None,
    mode: str | None = None,
    fan: str | int | None = None,
    setpoint: float | None = None,
    limits: dict[str, float] | None = None,
    locks: dict[str, bool] | None = None,
) -> Command:
    """Build the 1792 block: on/off, mode, fan, set point, limits, locks.

    Every value not given is sent back as it is now.
    """
    new_on = unit.on if on is None else bool(on)
    new_mode = unit.mode if mode is None else mode
    new_fan = unit.fan if fan is None else fan
    if new_mode not in _MODE_CODE:
        raise ValueError(f"bad mode {new_mode}")
    if new_mode == MODE_AUTO and not unit.four_pipe:
        raise ValueError("auto mode needs a 4 pipe unit")
    if new_fan not in _FAN_CODE:
        raise ValueError(f"bad fan {new_fan}")

    lim = {k: unit.params[k] for k in ("summer_min", "summer_max", "winter_min", "winter_max")}
    for k, v in (limits or {}).items():
        if k not in lim:
            raise ValueError(f"bad limit {k}")
        if not 10 <= float(v) <= 30:
            raise ValueError("limits must be between 10 and 30 °C")
        lim[k] = round(float(v) * 10) / 10
    if lim["summer_min"] >= lim["summer_max"] or lim["winter_min"] >= lim["winter_max"]:
        raise ValueError("minimum must be lower than maximum")
    lock = unit.locks
    for k, v in (locks or {}).items():
        if k not in lock:
            raise ValueError(f"bad lock {k}")
        lock[k] = bool(v)

    tmp = with_params(
        unit,
        _apply_limits_locks(unit, unit.raw_params, lim, lock),
    )
    sp = unit.setpoint_for(new_mode) if setpoint is None else float(setpoint)
    low, high = tmp.limits_for(new_mode)
    sp = round(min(max(sp, low), high) * 10) / 10

    flags = (1 if new_on else 0) + _FAN_CODE[new_fan] + _MODE_CODE[new_mode]
    flags += sum(_LOCK_FLAG[k] for k, v in lock.items() if v)

    data = (
        _h4(511)
        + _h4(0)
        + _h4(flags)
        + _h4(_t10(sp))
        + _h4(_t10(lim["summer_min"]))
        + _h4(_t10(lim["summer_max"]))
        + _h4(_t10(lim["winter_min"]))
        + _h4(_t10(lim["winter_max"]))
        + "0000" * 5
    )

    winter = unit.winter
    if new_mode == MODE_HEAT:
        winter = True
    elif new_mode == MODE_COOL:
        winter = False
    if new_mode == MODE_AUTO:
        sp_key = "set_point_dead_zone"
    elif winter:
        sp_key = "set_point_winter"
    else:
        sp_key = "set_point_summer"
    raw = unit.param_def(sp_key).encode(tmp.raw_params, sp)
    expected = replace(
        with_params(unit, raw),
        on=new_on,
        only_vent=new_mode == MODE_FAN,
        dead_zone=new_mode == MODE_AUTO,
        winter=winter,
        fan_auto=new_fan == FAN_AUTO,
        fan_level=unit.fan_level if new_fan == FAN_AUTO else int(new_fan),
    )
    return Command(CMD_START_VENT_UNIT, data, expected)


def _apply_limits_locks(
    unit: FanCoil, raw: str, lim: dict[str, float], lock: dict[str, bool]
) -> str:
    for k, v in lim.items():
        raw = unit.param_def(k).encode(raw, v)
    for k, v in lock.items():
        raw = unit.param_def(k).encode(raw, v)
    return raw


def check_param(unit: FanCoil, key: str, value: Any) -> Any:
    """Validate a new value for a writable parameter.  Returns the clean value."""
    d = unit.param_def(key)
    if d.access == ACCESS_READ:
        raise ValueError(f"{key} is read only")
    if d.kind == "bit":
        return bool(value)
    if d.kind == "bits3":
        value = int(value)
        if d.options is None or not 0 <= value < len(d.options):
            raise ValueError(f"bad value for {key}")
        return value
    value = float(value)
    low, high = d.min, d.max
    p = unit.params
    # Same links between values that the panel's page enforces.
    order = {
        "fan_min_volts": (None, "fan_med_volts"),
        "fan_med_volts": ("fan_min_volts", "fan_max_volts"),
        "fan_max_volts": ("fan_med_volts", None),
        "auto_winter_min_volts": (None, "auto_winter_max_volts"),
        "auto_winter_max_volts": ("auto_winter_min_volts", None),
        "auto_summer_min_volts": (None, "auto_summer_max_volts"),
        "auto_summer_max_volts": ("auto_summer_min_volts", None),
    }
    if key in order:
        below, above = order[key]
        if below and below in p:
            low = max(low, p[below])
        if above and above in p:
            high = min(high, p[above])
    if key == "set_variation_plus3_mode" and "set_variation_range_from_tmb" in p:
        rng = abs(p["set_variation_range_from_tmb"])
        low, high = max(low, -rng), min(high, rng)
    if key == "set_point_summer":
        low, high = max(low, p["summer_min"]), min(high, p["summer_max"])
    if key == "set_point_winter":
        low, high = max(low, p["winter_min"]), min(high, p["winter_max"])
    if not low - 1e-9 <= value <= high + 1e-9:
        raise ValueError(f"{key} must be between {low} and {high}")
    if d.kind == "int":
        return int(round(value))
    return round(value * 10) / 10


def build_param_command(unit: FanCoil, changes: dict[str, Any]) -> Command:
    """Build the 768 block: the whole parameter block with some values changed."""
    if not changes:
        raise ValueError("nothing to change")
    raw = unit.raw_params
    work = unit
    for key, value in changes.items():
        clean = check_param(work, key, value)
        raw = unit.param_def(key).encode(raw, clean)
        work = with_params(unit, raw)
    if len(raw) % 4 or len(raw) < 4 * 33:
        raise SabianetError("parameter block too short")
    return Command(CMD_START_PARAMETERS, raw, work)


def build_tmb_clock_command(unit: FanCoil, hour: int, minute: int, weekday: int) -> str:
    """Data to set the clock of the T-MB keypad.  ``weekday``: 1 Monday .. 7 Sunday."""
    if not unit.tmb_present or unit.fw_internal < 4:
        raise ValueError("this unit has no T-MB clock")
    if not (0 <= hour < 24 and 0 <= minute < 60 and 1 <= weekday <= 7):
        raise ValueError("bad time")
    return f"{hour:02X}{minute:02X}{weekday:02X}00"


# ---------------------------------------------------------------- optimistic
def same_wanted(real: FanCoil, wanted: FanCoil) -> bool:
    return real.raw_params.upper() == wanted.raw_params.upper() and all(
        getattr(real, f) == getattr(wanted, f) for f in CONTROL_FIELDS
    )


def merge_wanted(real: FanCoil, wanted: FanCoil) -> FanCoil:
    """Fresh readings from ``real`` with the values we just asked for."""
    unit = with_params(real, wanted.raw_params)
    return replace(unit, **{f: getattr(wanted, f) for f in CONTROL_FIELDS})
