import math

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from tests.fakes import make_result
from water_guard.domain.units import to_metres
from water_guard.errors import UnknownUnitError


@pytest.mark.parametrize(
    ("value", "unit", "metres"),
    [(20, "psi", 14.06), (20, " PSI ", 14.06), (1, "bar", 10.20), (100, "kPa", 10.20), (7, "m", 7)],
)
def test_known_conversions(value: float, unit: str, metres: float) -> None:
    assert to_metres(value, unit) == pytest.approx(metres, abs=0.005)


@pytest.mark.parametrize("unit", ["", "feet", "psig?"])
def test_unknown_unit_is_an_error(unit: str) -> None:
    with pytest.raises(UnknownUnitError, match="Use one of"):
        to_metres(20, unit)


@pytest.mark.parametrize("value", [math.nan, math.inf])
def test_limit_must_be_a_finite_number(value: float) -> None:
    with pytest.raises(ValueError, match="finite"):
        to_metres(value, "psi")


@given(st.floats(-1e6, 1e6), st.floats(-1e6, 1e6), st.sampled_from(["psi", "bar", "kPa", "m"]))
def test_conversion_keeps_the_order(a: float, b: float, unit: str) -> None:
    if a <= b:
        assert to_metres(a, unit) <= to_metres(b, unit)


def test_lowest_pressure_gives_node_and_value() -> None:
    assert make_result().lowest_pressure() == ("A", 20.0)


@pytest.mark.parametrize(
    "changes",
    [
        {"pressure_m": {"A": (30.0, math.nan)}},
        {"pressure_m": {"A": (30.0, -math.inf)}},
        {"pressure_m": {"A": (30.0,)}},
        {"pressure_m": {}},
        {"times_s": (), "pressure_m": {"A": ()}, "tanks": {}},
    ],
    ids=["nan", "infinity", "missing hour", "no customers", "no time steps"],
)
def test_incomplete_result_cannot_exist(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        make_result(**changes)
