"""The one place that connects the parts. Nothing else creates adapters."""

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass

from water_guard.adapters.groq_model import GroqModel
from water_guard.adapters.isolated import IsolatedSolver
from water_guard.adapters.solvers import EpanetSolver, WntrSolver, load_network, net3_path
from water_guard.adapters.store import CachedSolver, FileResultStore
from water_guard.agent import Agent
from water_guard.config import Settings
from water_guard.domain.units import to_metres
from water_guard.logs import observe_steps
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


@contextmanager
def tracing(settings: Settings, project: str = "water-guard") -> Generator[bool]:
    """Trace all steps inside this block. Gives False if there are no Future AGI keys."""
    if not (settings.fi_api_key and settings.fi_secret_key):
        yield False
        return
    from water_guard.adapters.tracing import connect

    connection = connect(settings.fi_api_key.get_secret_value(),
                         settings.fi_secret_key.get_secret_value(), settings.trace_content,
                         project)
    observe_steps(connection.step)
    try:
        yield True
    finally:
        observe_steps(None)
        connection.close()


def build_agent(settings: Settings, use_model: bool = True) -> Agent:
    """Without an API key, the agent reads questions with simple rules."""
    model: LanguageModel | None = None
    if use_model and settings.groq_api_key:
        key = settings.groq_api_key.get_secret_value()
        model = GroqModel(key, settings.model, settings.model_timeout_s)
    return Agent(build_study(settings), load_network(net3_path()), model,
                 to_metres(settings.default_limit_psi, "psi"))
