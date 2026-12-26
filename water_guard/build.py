"""The one place that connects the parts. Nothing else creates adapters."""

from dataclasses import dataclass

from water_guard.adapters.groq_model import GroqModel
from water_guard.adapters.isolated import IsolatedSolver
from water_guard.adapters.solvers import EpanetSolver, WntrSolver, load_network, net3_path
from water_guard.adapters.store import CachedSolver, FileResultStore
from water_guard.agent import Agent
from water_guard.config import Settings
from water_guard.domain.units import to_metres
from water_guard.ports import LanguageModel, Solver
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


def build_agent(settings: Settings, use_model: bool = True) -> Agent:
    """Without an API key, the agent reads questions with simple rules."""
    model: LanguageModel | None = None
    if use_model and settings.groq_api_key:
        key = settings.groq_api_key.get_secret_value()
        model = GroqModel(key, settings.model, settings.model_timeout_s)
    return Agent(build_study(settings), load_network(net3_path()), model,
                 to_metres(settings.default_limit_psi, "psi"))
