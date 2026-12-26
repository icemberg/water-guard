"""The time limit and crash protection, with a real second process and a fake solver."""

import time
from collections.abc import Iterator

import pytest

from tests.fakes import NETWORK, FakeSolver, make_result
from water_guard.adapters.isolated import IsolatedSolver
from water_guard.errors import SolverError, SolverTimeoutError, UnknownPipeError


@pytest.fixture(scope="module")
def solver() -> Iterator[IsolatedSolver]:
    isolated = IsolatedSolver(FakeSolver(), timeout_s=2)
    yield isolated
    isolated.close()


def test_result_is_the_same_as_without_the_process(solver: IsolatedSolver) -> None:
    assert solver.run(NETWORK, ["1"]) == make_result()


def test_named_error_comes_back(solver: IsolatedSolver) -> None:
    with pytest.raises(UnknownPipeError):
        solver.run(NETWORK, ["unknown"])


@pytest.mark.parametrize(
    ("behaviour", "error"),
    [("slow", SolverTimeoutError), ("crash", SolverError), ("bug", SolverError)],
)
def test_failure_gives_solver_error_and_the_next_run_works(
    solver: IsolatedSolver, behaviour: str, error: type[SolverError]
) -> None:
    start = time.monotonic()
    with pytest.raises(error):
        solver.run(NETWORK, [behaviour])
    assert time.monotonic() - start < 25  # "slow" sleeps 30 seconds, so it was stopped
    assert solver.run(NETWORK, ["1"]) == make_result()
