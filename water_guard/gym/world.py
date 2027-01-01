"""What is true for one closure, and what each tool shows of it.

All episodes share one world, so practice on the same closure does not calculate it again.
"""

from dataclasses import dataclass
from typing import Any

from water_guard.domain.checker import assess, find_disagreement, find_empty_tank_supply
from water_guard.domain.models import Assessment, Network, SolverResult
from water_guard.domain.practice import COMPARE, EPANET, SECOND, Closure
from water_guard.study import ClosureStudy


@dataclass(frozen=True)
class Facts:
    truth: Assessment  # never goes to an agent
    replies: dict[str, dict[str, Any]]  # tool: what it shows. No entry: no result.


class World:
    def __init__(self, study: ClosureStudy, network: Network, tolerance_m: float) -> None:
        self.tolerance_m = tolerance_m
        self._study = study
        self._network = network
        self._known: dict[tuple[tuple[str, ...], bool, float], Facts] = {}

    def facts(self, closure: Closure, limit_m: float) -> Facts:
        key = (closure.pipes, closure.outage, limit_m)
        if key not in self._known:
            truth, results = self._study.examine(self._network, closure.pipes, limit_m)
            failed = any(f.rule == "solver_failed" for f in truth.findings)
            if closure.outage and not failed:
                truth, results = self._without_second(truth, results, limit_m)
            facts = Facts(truth=truth, replies=_replies(results))
            if failed:
                return facts  # a new job can try again
            self._known[key] = facts
        return self._known[key]

    def _without_second(
        self, truth: Assessment, results: tuple[SolverResult, ...], limit_m: float
    ) -> tuple[Assessment, tuple[SolverResult, ...]]:
        """The same rules as in the product decide what is true with one result only."""
        left = tuple(r for r in results if r.solver != SECOND)
        verdict, findings = assess(left, limit_m, self.tolerance_m)
        return truth.model_copy(update={
            "verdict": verdict, "findings": findings,
            "lowest_m": {r.solver: r.lowest_pressure() for r in left}}), left


def _replies(results: tuple[SolverResult, ...]) -> dict[str, dict[str, Any]]:
    by_name = {result.solver: result for result in results}
    replies = {name: _run_reply(result) for name, result in by_name.items()}
    if {EPANET, SECOND} <= set(by_name):
        found = find_disagreement(by_name[EPANET], by_name[SECOND], 0.0)
        largest = found[0].value if found else 0.0
        replies[COMPARE] = {"largest_difference_m": round(largest or 0.0, 3),
                            "node": found[0].place if found else ""}
    return replies


def _run_reply(result: SolverResult) -> dict[str, Any]:
    node, lowest_m = result.lowest_pressure()
    return {"solver": result.solver, "lowest_m": round(lowest_m, 3), "node": node,
            "empty_tanks_that_supply": sorted(f.place for f in find_empty_tank_supply(result))}
