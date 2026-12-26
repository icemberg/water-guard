"""The only place that converts pressure units.

In our first test, language models converted units incorrectly (9.23 m became "134 psi").
"""

import math

from water_guard.errors import UnknownUnitError

_PASCAL_PER_METRE_OF_WATER = 9806.65
_PASCAL_PER_UNIT = {
    "m": _PASCAL_PER_METRE_OF_WATER,
    "psi": 6894.757293168,
    "kpa": 1000.0,
    "bar": 100_000.0,
}


def to_metres(value: float, unit: str) -> float:
    """Convert a pressure to metres of water. An unknown unit is an error, never a guess."""
    try:
        factor = _PASCAL_PER_UNIT[unit.strip().lower()]
    except KeyError:
        known = ", ".join(_PASCAL_PER_UNIT)
        raise UnknownUnitError(f"Unknown pressure unit {unit!r}. Use one of: {known}.") from None
    if not math.isfinite(value):
        raise ValueError(f"The pressure must be a finite number, not {value}.")
    return value * factor / _PASCAL_PER_METRE_OF_WATER


def show_limit(metres: float) -> str:
    """Show a limit in both units, so that no reader or model must convert it."""
    psi = metres * _PASCAL_PER_METRE_OF_WATER / _PASCAL_PER_UNIT["psi"]
    return f"{metres:.2f} m ({psi:.1f} psi)"
