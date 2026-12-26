"""A solver failure must give CANNOT TELL, and a wrong pipe name must go back to the user."""

from collections.abc import Collection

import pytest

from tests.fakes import NETWORK, make_result
from water_guard.domain.checker import Verdict
from water_guard.domain.models import Network, SolverResult
from water_guard.errors import SolverTimeoutError, UnknownPipeError
from water_guard.study import ClosureStudy


class ScriptedSolver:
    version = "1"

    def __init__(self, name: str, lowest: float | Exception) -> None:
        self.name = name
        self._lowest = lowest

    def run(self, network: Network, closed_pipes: Collection[str]) -> SolverResult:
        if isinstance(self._lowest, Exception):
            raise self._lowest
        return make_result(solver=self.name, pressure_m={"A": (30.0, self._lowest)})


TIMEOUT = SolverTimeoutError("too slow")


@pytest.mark.parametrize(
    ("first", "second", "verdict"),
    [
        (20.0, 20.0, Verdict.SAFE),
        (20.0, TIMEOUT, Verdict.CANNOT_TELL),
        (TIMEOUT, 20.0, Verdict.CANNOT_TELL),
        (TIMEOUT, TIMEOUT, Verdict.CANNOT_TELL),
        (TIMEOUT, 5.0, Verdict.NOT_SAFE),
    ],
)
def test_verdict_when_solvers_fail(
    first: float | Exception, second: float | Exception, verdict: Verdict
) -> None:
    study = ClosureStudy([ScriptedSolver("one", first), ScriptedSolver("two", second)], 0.1)
    assessment = study.check(NETWORK, ["1"], 14.0)
    failed = {f.solver for f in assessment.findings if f.rule == "solver_failed"}
    assert assessment.verdict == verdict
    assert failed == {n for n, r in (("one", first), ("two", second)) if r is TIMEOUT}
    assert set(assessment.lowest_m) == {"one", "two"} - failed


def test_unknown_pipe_is_not_hidden() -> None:
    study = ClosureStudy([ScriptedSolver("one", UnknownPipeError("no such pipe"))], 0.1)
    with pytest.raises(UnknownPipeError):
        study.check(NETWORK, ["999"], 14.0)
