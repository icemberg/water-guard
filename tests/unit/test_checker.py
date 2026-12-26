"""The safety rules. A wrong SAFE is the worst error, so most tests try to cause one."""

import math

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tests.fakes import make_result
from water_guard.domain.checker import assess
from water_guard.domain.models import SolverResult, TankSeries, Verdict

LIMIT = 14.0
TOLERANCE = 0.1


def pair(
    first: dict[str, tuple[float, ...]], second: dict[str, tuple[float, ...]] | None = None
) -> list[SolverResult]:
    return [
        make_result(solver="one", pressure_m=first),
        make_result(solver="two", pressure_m=second or first),
    ]


def rules(results: list[SolverResult], limit: float = LIMIT) -> tuple[Verdict, set[str]]:
    verdict, findings = assess(results, limit, TOLERANCE)
    return verdict, {f.rule for f in findings}


def test_two_good_results_are_safe() -> None:
    assert rules(pair({"A": (30.0, 20.0)})) == (Verdict.SAFE, set())


@pytest.mark.parametrize(
    ("pressure", "verdict"),
    [(14.0, Verdict.SAFE), (math.nextafter(14.0, 0), Verdict.NOT_SAFE), (-5.0, Verdict.NOT_SAFE)],
    ids=["exactly the limit", "a little below", "negative"],
)
def test_the_limit(pressure: float, verdict: Verdict) -> None:
    assert rules(pair({"A": (30.0, pressure)}))[0] == verdict


def test_low_pressure_in_only_one_solver_is_not_safe() -> None:
    """Pipe 231 in Net3: EPANET shows 15.86 m and the second solver shows 5.57 m."""
    good, low = {"A": (30.0, 15.86)}, {"A": (30.0, 5.57)}
    expected = (Verdict.NOT_SAFE, {"low_pressure", "solvers_disagree"})
    assert rules(pair(good, low)) == rules(pair(low, good)) == expected


def test_finding_gives_the_worst_node_and_the_number_of_nodes() -> None:
    _, findings = assess(pair({"A": (30.0, 9.0), "B": (3.0, 30.0), "C": (30.0, 30.0)}), LIMIT, 0.1)
    assert (findings[0].place, findings[0].value, findings[0].count) == ("B", 3.0, 2)


def test_solvers_that_differ_cannot_tell() -> None:
    """Pipe 315 in Net3: both are above the limit, but they differ by 9.47 m."""
    assert rules(pair({"A": (30.0, 28.0)}, {"A": (30.0, 28.05)}))[0] == Verdict.SAFE
    assert rules(pair({"A": (30.0, 28.0)}, {"A": (39.47, 28.0)})) == (
        Verdict.CANNOT_TELL, {"solvers_disagree"},
    )


@pytest.mark.parametrize(
    ("level", "outflow", "verdict"),
    [
        (1.0, 478.0, Verdict.CANNOT_TELL),
        (1.0, 0.0, Verdict.SAFE),
        (1.0, -50.0, Verdict.SAFE),
        (1.5, 478.0, Verdict.SAFE),
    ],
    ids=["empty and supplies", "empty and closed", "empty and fills", "not empty"],
)
def test_empty_tank(level: float, outflow: float, verdict: Verdict) -> None:
    tank = TankSeries(min_level_m=1.0, level_m=(5.0, level), outflow_m3h=(10.0, outflow))
    results = [make_result(solver=name, tanks={"T": tank}) for name in ("one", "two")]
    assert rules(results)[0] == verdict


def test_missing_results_are_never_safe() -> None:
    good, low = pair({"A": (30.0, 20.0)})[:1], pair({"A": (30.0, 2.0)})[:1]
    assert rules([]) == rules(good) == (Verdict.CANNOT_TELL, {"missing_result"})
    assert rules(low)[0] == Verdict.NOT_SAFE


@pytest.mark.parametrize("limit", [0.0, -5.0, math.nan, math.inf])
def test_limit_without_meaning_is_an_error(limit: float) -> None:
    with pytest.raises(ValueError, match="limit"):
        assess(pair({"A": (30.0, 20.0)}), limit, TOLERANCE)


@pytest.mark.parametrize(
    "changes",
    [
        {"solver": "one"}, {"closed_pipes": ("2",)}, {"network_sha256": "c" * 64},
        {"times_s": (0, 7200)}, {"pressure_m": {"A": (30.0, 20.0)}},
    ],
    ids=["same solver", "other pipe", "other network", "other times", "other nodes"],
)
def test_results_of_different_studies_cannot_be_mixed(changes: dict[str, object]) -> None:
    with pytest.raises(ValueError, match="results must"):
        assess([make_result(solver="one"), make_result(**{"solver": "two"} | changes)], 14, 0.1)


pressures = st.lists(st.floats(-500, 500), min_size=2, max_size=2).map(tuple)
tables = st.fixed_dictionaries({"A": pressures, "B": pressures})


@given(tables, tables, st.floats(0.1, 100))
def test_safe_always_means_that_all_conditions_are_true(
    first: dict[str, tuple[float, ...]], second: dict[str, tuple[float, ...]], limit: float
) -> None:
    verdict, findings = assess(pair(first, second), limit, TOLERANCE)
    values = [v for table in (first, second) for series in table.values() for v in series]
    lowest = min(values)
    differ = max(abs(a - b) for n in first for a, b in zip(first[n], second[n], strict=True))
    assert (verdict == Verdict.NOT_SAFE) == (lowest < limit)
    assert (verdict == Verdict.SAFE) == (lowest >= limit and differ <= TOLERANCE)
    assert (verdict == Verdict.SAFE) == (not findings)


@given(tables, st.floats(0.1, 100), st.floats(0.1, 100))
def test_a_stricter_limit_never_makes_a_closure_safe(
    table: dict[str, tuple[float, ...]], a: float, b: float
) -> None:
    easy, strict = sorted((a, b))
    if rules(pair(table), strict)[0] == Verdict.SAFE:
        assert rules(pair(table), easy)[0] == Verdict.SAFE
