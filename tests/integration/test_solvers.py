"""Contract tests: both real solvers obey the same rules on Net3."""

import shutil
from pathlib import Path

import pytest

from water_guard.adapters.solvers import EpanetSolver, WntrSolver, load_network, net3_path
from water_guard.domain.models import Network
from water_guard.errors import NetworkFileError, SolverError, UnknownPipeError

SOLVERS = [
    pytest.param(EpanetSolver(), id="epanet"),
    pytest.param(WntrSolver(), id="wntr", marks=pytest.mark.slow),
]


@pytest.fixture(scope="module")
def net3() -> Network:
    return load_network(net3_path())


def test_net3_facts(net3: Network) -> None:
    assert (net3.name, len(net3.pipe_ids), len(net3.customer_nodes)) == ("Net3", 117, 59)
    assert "10" not in net3.customer_nodes  # the suction side of a pump has no customers


@pytest.mark.parametrize("solver", SOLVERS)
def test_result_has_the_agreed_shape(net3: Network, solver: EpanetSolver | WntrSolver) -> None:
    result = solver.run(net3, ["161"])
    assert result.times_s == tuple(range(0, 168 * 3600 + 1, 3600))
    assert set(result.pressure_m) == set(net3.customer_nodes)
    assert set(result.tanks) == {"1", "2", "3"}
    assert (result.solver, result.closed_pipes) == (solver.name, ("161",))
    assert result.lowest_pressure()[1] == pytest.approx(14.99, abs=0.01)


@pytest.mark.parametrize(
    ("solver", "lowest"),
    [
        pytest.param(EpanetSolver(), 12.00, id="epanet"),
        pytest.param(WntrSolver(), -368.96, id="wntr", marks=pytest.mark.slow),
    ],
)
def test_known_values_for_pipe_60(
    net3: Network, solver: EpanetSolver | WntrSolver, lowest: float
) -> None:
    assert solver.run(net3, ["60"]).lowest_pressure()[1] == pytest.approx(lowest, abs=0.01)


@pytest.mark.parametrize("solver", SOLVERS)
def test_a_control_cannot_open_a_closed_pipe(
    net3: Network, solver: EpanetSolver | WntrSolver
) -> None:
    """In Net3, the level of tank 1 opens pipe 330. The run raises SolverError if water flows."""
    assert solver.run(net3, ["330"]).closed_pipes == ("330",)


def test_flow_in_a_closed_pipe_is_an_error(net3: Network, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("water_guard.adapters.solvers._close_for_full_period", lambda *_: None)
    with pytest.raises(SolverError, match="did not stay closed"):
        EpanetSolver().run(net3, ["60"])


def test_unknown_pipe_gives_a_helpful_error(net3: Network) -> None:
    with pytest.raises(UnknownPipeError, match="Pipe 999 does not exist. Net3 has 117 pipes."):
        EpanetSolver().run(net3, ["60", "999"])


def test_one_string_is_not_a_list_of_pipes(net3: Network) -> None:
    with pytest.raises(TypeError):
        EpanetSolver().run(net3, "60")


def test_solver_failure_is_a_solver_error(net3: Network, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: object) -> None:
        raise RuntimeError("did not converge")

    monkeypatch.setattr(EpanetSolver, "_simulate", fail)
    with pytest.raises(SolverError, match="did not converge"):
        EpanetSolver().run(net3, ["60"])


def test_run_leaves_no_files(
    net3: Network, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    EpanetSolver().run(net3, [])
    assert not list(tmp_path.iterdir())


def test_changed_or_bad_file_is_an_error(tmp_path: Path) -> None:
    copy = Path(shutil.copy(net3_path(), tmp_path / "copy.inp"))
    network = load_network(copy)
    copy.write_text(copy.read_text() + "\n; changed\n")
    with pytest.raises(NetworkFileError, match="changed"):
        EpanetSolver().run(network, [])
    with pytest.raises(NetworkFileError, match="Cannot open"):
        load_network(tmp_path / "missing.inp")
    bad = tmp_path / "bad.inp"
    bad.write_text("[PIPES]\nthis is not a network\n")
    with pytest.raises(NetworkFileError, match="Cannot read"):
        load_network(bad)
