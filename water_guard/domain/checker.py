"""The safety checker. This code makes the verdict, and a language model cannot change it.

The order of trust:
1. One low pressure in one solver is sufficient for NOT SAFE.
2. SAFE needs two complete results that agree, and no impossible tank.
3. Everything else is CANNOT TELL.
"""

import math
from collections.abc import Sequence

from water_guard.domain.models import Finding, SolverResult, TankSeries, Verdict

# A tank within 1 cm of its minimum level is empty. A flow below 1 m3/h is numerical noise.
_EMPTY_LEVEL_MARGIN_M = 0.01
_MIN_REAL_OUTFLOW_M3H = 1.0
_SOLVERS_NEEDED = 2


def assess(
    results: Sequence[SolverResult], limit_m: float, tolerance_m: float
) -> tuple[Verdict, tuple[Finding, ...]]:
    """Give the verdict for one closure, and each reason for it.

    Give only the results that exist. If a solver failed, there are fewer than two results,
    and the verdict cannot be SAFE.
    """
    if not (math.isfinite(limit_m) and limit_m > 0):
        raise ValueError(f"The pressure limit must be more than zero, not {limit_m}.")
    if not (math.isfinite(tolerance_m) and tolerance_m >= 0):
        raise ValueError(f"The tolerance must be zero or more, not {tolerance_m}.")
    _must_describe_the_same_study(results)

    low = [f for r in results for f in find_low_pressure(r, limit_m)]
    doubts = [f for r in results for f in find_empty_tank_supply(r)]
    if len(results) >= _SOLVERS_NEEDED:
        doubts += find_disagreement(results[0], results[1], tolerance_m)
    else:
        doubts.append(Finding(rule="missing_result", solver="", detail="fewer than two results"))

    if low:
        verdict = Verdict.NOT_SAFE
    elif doubts:
        verdict = Verdict.CANNOT_TELL
    else:
        verdict = Verdict.SAFE
    return verdict, (*low, *doubts)


def steps_below(pressures_m: Sequence[float], limit_m: float) -> tuple[int, ...]:
    """The time steps with a pressure below the limit. Exactly the limit is good."""
    return tuple(i for i, pressure in enumerate(pressures_m) if pressure < limit_m)


def steps_of_impossible_supply(tank: TankSeries) -> tuple[int, ...]:
    """The time steps in which an empty tank supplies water."""
    empty = tank.min_level_m + _EMPTY_LEVEL_MARGIN_M
    return tuple(
        i for i, (level, flow) in enumerate(zip(tank.level_m, tank.outflow_m3h, strict=True))
        if level <= empty and flow > _MIN_REAL_OUTFLOW_M3H
    )


def find_low_pressure(result: SolverResult, limit_m: float) -> list[Finding]:
    """Customer nodes that go below the limit at one time or more. Exactly the limit is good."""
    below = sorted((min(values), node) for node, values in result.pressure_m.items()
                   if steps_below(values, limit_m))
    if not below:
        return []
    value, node = below[0]
    return [Finding(rule="low_pressure", solver=result.solver, place=node, value=value,
                    count=len(below), detail="customer nodes below the limit")]


def find_empty_tank_supply(result: SolverResult) -> list[Finding]:
    """An empty tank cannot supply water. EPANET shows this for some closures, with no warning."""
    findings = []
    for name, tank in result.tanks.items():
        if steps := steps_of_impossible_supply(tank):
            findings.append(
                Finding(rule="empty_tank_supplies", solver=result.solver, place=name,
                        value=max(tank.outflow_m3h[i] for i in steps), count=len(steps),
                        detail="time steps in which an empty tank supplies water (m3/h)")
            )
    return findings


def find_disagreement(
    first: SolverResult, second: SolverResult, tolerance_m: float
) -> list[Finding]:
    """Two independent solvers must give the same pressure at each node and time."""
    difference = {
        node: max(abs(a - b) for a, b in zip(values, second.pressure_m[node], strict=True))
        for node, values in first.pressure_m.items()
    }
    over = [node for node, value in difference.items() if value > tolerance_m]
    if not over:
        return []
    worst = max(over, key=difference.__getitem__)
    return [Finding(rule="solvers_disagree", solver=f"{first.solver}, {second.solver}",
                    place=worst, value=difference[worst], count=len(over),
                    detail="customer nodes with a different pressure")]


def _must_describe_the_same_study(results: Sequence[SolverResult]) -> None:
    """Protect against a mistake in our own code, for example one solver used two times."""
    if len(results) > _SOLVERS_NEEDED:
        raise ValueError("Give one or two results, not more.")
    if len({r.solver for r in results}) != len(results):
        raise ValueError("The results must come from different solvers.")
    studies = {
        (r.network_sha256, r.closed_pipes, r.times_s, frozenset(r.pressure_m)) for r in results
    }
    if len(studies) > 1:
        raise ValueError("The results must have the same network, pipes, times and nodes.")
