"""The one place that connects the parts. Nothing else creates adapters."""

from dataclasses import dataclass

from water_guard.adapters.isolated import IsolatedSolver
from water_guard.adapters.solvers import EpanetSolver, WntrSolver
from water_guard.adapters.store import CachedSolver, FileResultStore
from water_guard.config import Settings
from water_guard.ports import Solver
from water_guard.study import ClosureStudy


@dataclass(frozen=True)
class Solvers:
    epanet: Solver
    second: Solver


def build_solvers(settings: Settings) -> Solvers:
    store = FileResultStore(settings.cache_dir)

    def protect(solver: Solver) -> Solver:
        limited = IsolatedSolver(solver, settings.solver_timeout_s, settings.solver_start_timeout_s)
        return CachedSolver(limited, store)

    return Solvers(epanet=protect(EpanetSolver()), second=protect(WntrSolver()))


def build_study(settings: Settings) -> ClosureStudy:
    solvers = build_solvers(settings)
    return ClosureStudy([solvers.epanet, solvers.second], settings.solver_tolerance_m)
