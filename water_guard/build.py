"""The one place that connects the parts. Nothing else creates adapters."""

from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass

from water_guard.adapters.areas import load_areas
from water_guard.adapters.groq_model import GroqModel
from water_guard.adapters.isolated import IsolatedSolver
from water_guard.adapters.solvers import (
    EpanetSolver,
    WntrSolver,
    load_drawing,
    load_network,
    net3_path,
)
from water_guard.adapters.store import CachedSolver, FileResultStore
from water_guard.agent import Agent
from water_guard.config import Settings
from water_guard.domain.areas import Area
from water_guard.domain.geo import Anchor, put_on_map
from water_guard.domain.models import Drawing, Network
from water_guard.domain.practice import Job
from water_guard.domain.units import to_metres
from water_guard.gym.episode import Episode
from water_guard.gym.jobs import JobMaker
from water_guard.gym.world import World
from water_guard.logs import observe_steps
from water_guard.ports import LanguageModel, Solver
from water_guard.study import ClosureStudy

# The WNTR documents show Net3 at this position, "for demonstration purposes only".
_NET3_ANCHORS = (Anchor(place="Lake", longitude=-106.6851, latitude=35.1344),
                 Anchor(place="219", longitude=-106.5073, latitude=35.0713))
_NET3_NOTE = "Demonstration only: Net3 is not a real place, and these pipes do not exist here."


@dataclass(frozen=True)
class Solvers:
    epanet: Solver
    second: Solver
    without_store: tuple[Solver, ...]  # the same processes, but each run is a real run


def build_solvers(settings: Settings) -> Solvers:
    store = FileResultStore(settings.cache_dir, settings.max_stored_results)

    def protect(solver: Solver) -> Solver:
        return IsolatedSolver(solver, settings.solver_timeout_s, settings.solver_start_timeout_s)

    epanet, second = protect(EpanetSolver()), protect(WntrSolver())
    return Solvers(epanet=CachedSolver(epanet, store), second=CachedSolver(second, store),
                   without_store=(epanet, second))


def build_study(settings: Settings, solvers: Solvers | None = None) -> ClosureStudy:
    solvers = solvers or build_solvers(settings)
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


@dataclass(frozen=True)
class Product:
    """What the web screen needs. All conversations share the solvers and the network."""

    new_agent: Callable[[], Agent]
    study: ClosureStudy
    solvers: tuple[Solver, ...]  # without the store, to prove that they can run
    network: Network
    drawing: Drawing
    default_limit_m: float
    model_name: str | None
    areas: Mapping[str, Area]  # real pipes, only to look at


def build_product(settings: Settings) -> Product:
    solvers = build_solvers(settings)
    study = build_study(settings, solvers)
    network, model = load_network(net3_path()), _model(settings)
    limit_m = to_metres(settings.default_limit_psi, "psi")
    return Product(
        new_agent=lambda: Agent(study, network, model, limit_m),
        study=study, solvers=solvers.without_store, network=network,
        drawing=put_on_map(load_drawing(net3_path()), *_NET3_ANCHORS, note=_NET3_NOTE),
        default_limit_m=limit_m, model_name=model.name if model else None, areas=load_areas(),
    )


@dataclass(frozen=True)
class Gym:
    """The practice world. All episodes share the solvers and the network."""

    maker: JobMaker
    new_episode: Callable[[Job], Episode]
    model: LanguageModel | None


def build_gym(settings: Settings) -> Gym:
    solvers = build_solvers(settings)
    study, network = build_study(settings, solvers), load_network(net3_path())
    tolerance_m = settings.solver_tolerance_m
    world = World(study, network, tolerance_m)
    return Gym(
        maker=JobMaker(study, solvers.epanet, network, tolerance_m),
        new_episode=lambda job: Episode(job, world),
        model=_model(settings),
    )


def build_agent(settings: Settings, use_model: bool = True) -> Agent:
    """Without an API key, the agent reads questions with simple rules."""
    return Agent(build_study(settings), load_network(net3_path()),
                 _model(settings) if use_model else None,
                 to_metres(settings.default_limit_psi, "psi"))


def _model(settings: Settings) -> LanguageModel | None:
    if not settings.groq_api_key:
        return None
    key = settings.groq_api_key.get_secret_value()
    return GroqModel(key, settings.model, settings.model_timeout_s)
