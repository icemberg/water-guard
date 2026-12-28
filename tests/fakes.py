"""Small replacements for the real solvers. They are fast and can fail on request."""

import os
import time
from collections.abc import Collection

from water_guard.domain.models import LinkSeries, Network, SolverResult, TankSeries
from water_guard.errors import UnknownPipeError

NETWORK = Network(
    name="Tiny", inp_path="tiny.inp", sha256="a" * 64,
    pipe_ids=frozenset({"1", "2"}), customer_nodes=("A", "B"),
)


def make_result(**changes: object) -> SolverResult:
    values: dict[str, object] = {
        "solver": "fake",
        "network_sha256": NETWORK.sha256,
        "closed_pipes": ("1",),
        "times_s": (0, 3600),
        "pressure_m": {"A": (30.0, 20.0), "B": (25.0, 26.0)},
        "tanks": {"T": TankSeries(min_level_m=1.0, level_m=(5.0, 4.0), outflow_m3h=(10.0, 9.0))},
        "links": {"2": LinkSeries(flow_m3h=(10.0, -9.0), speed_m_s=(0.5, 0.45))},
    }
    return SolverResult.model_validate(values | changes)


class FakeSolver:
    """The first closed pipe name selects the behaviour."""

    name = "fake"
    version = "1"

    def __init__(self) -> None:
        self.runs = 0

    def run(self, network: Network, closed_pipes: Collection[str]) -> SolverResult:
        self.runs += 1
        match next(iter(closed_pipes), ""):
            case "slow":
                time.sleep(30)
            case "crash":
                os._exit(3)
            case "bug":
                raise ZeroDivisionError("a bug in the solver")
            case "folder":
                return make_result(solver=os.environ["TMP"])
            case "unknown":
                raise UnknownPipeError("Pipe unknown does not exist.")
        return make_result(closed_pipes=tuple(sorted(closed_pipes)))
