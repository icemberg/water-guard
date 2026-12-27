"""One closure study: run both solvers, then ask the checker for the verdict."""

from collections.abc import Collection, Sequence

from water_guard.domain.checker import assess
from water_guard.domain.models import Assessment, Finding, Network, SolverResult
from water_guard.errors import SolverError
from water_guard.logs import log_step
from water_guard.ports import Solver


class ClosureStudy:
    def __init__(self, solvers: Sequence[Solver], tolerance_m: float) -> None:
        self._solvers = solvers
        self._tolerance_m = tolerance_m

    def check(self, network: Network, pipes: Collection[str], limit_m: float) -> Assessment:
        """Raises UnknownPipeError for a wrong name. A solver failure gives CANNOT TELL."""
        return self.examine(network, pipes, limit_m)[0]

    def examine(
        self, network: Network, pipes: Collection[str], limit_m: float
    ) -> tuple[Assessment, tuple[SolverResult, ...]]:
        """The verdict, and the results that it comes from."""
        results: list[SolverResult] = []
        failures: list[Finding] = []
        for solver in self._solvers:
            try:
                with log_step("solve", solver=solver.name, pipes=sorted(pipes)) as fields:
                    result = solver.run(network, pipes)
                    node, lowest = result.lowest_pressure()
                    fields.update(node=node, lowest_m=round(lowest, 2))
                results.append(result)
            except SolverError as error:
                failures.append(
                    Finding(rule="solver_failed", solver=solver.name, detail=type(error).__name__)
                )

        with log_step("check", pipes=sorted(pipes), limit_m=round(limit_m, 4)) as fields:
            verdict, findings = assess(results, limit_m, self._tolerance_m)
            findings = (*findings, *failures)
            fields.update(verdict=verdict.value, rules=sorted({f.rule for f in findings}))
        assessment = Assessment(
            network=network.name,
            closed_pipes=tuple(sorted(set(pipes))),
            limit_m=limit_m,
            verdict=verdict,
            findings=findings,
            lowest_m={r.solver: r.lowest_pressure() for r in results},
        )
        return assessment, tuple(results)
