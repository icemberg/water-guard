"""The two hydraulic solvers. Both come from the WNTR package and return the same data."""

import hashlib
import tempfile
import warnings
from collections.abc import Collection
from pathlib import Path
from typing import Any

import wntr
from pydantic import ValidationError

from water_guard.domain.models import (
    Drawing,
    Link,
    LinkSeries,
    Network,
    Place,
    SolverResult,
    TankSeries,
)
from water_guard.errors import NetworkFileError, SolverError, UnknownPipeError

# Increase this number when a change in this file can change a result.
_ADAPTER_VERSION = 2
_MAX_FLOW_IN_CLOSED_PIPE_M3S = 1e-5
_SECONDS_PER_HOUR = 3600


def net3_path() -> Path:
    """The public Net3 test network, which is a part of the WNTR package."""
    return next(Path(wntr.__file__).parent.rglob("Net3.inp"))


def load_network(path: Path) -> Network:
    digest = _file_hash(path)
    try:
        model = wntr.network.WaterNetworkModel(str(path))
    except Exception as error:  # noqa: BLE001 - the parser raises many error types
        raise NetworkFileError(f"Cannot read the network file {path.name}: {error}") from error
    return Network(
        name=path.stem,
        inp_path=str(path),
        sha256=digest,
        pipe_ids=frozenset(model.pipe_name_list),
        # A node with no demand has no customers, for example the suction side of a pump.
        customer_nodes=tuple(n for n, node in model.junctions() if node.base_demand > 0),
    )


def load_drawing(path: Path) -> Drawing:
    """What the screen draws. No demand and no height leaves this function."""
    network = load_network(path)
    model = wntr.network.WaterNetworkModel(str(path))
    customers = set(network.customer_nodes)

    def place(name: str, node: Any) -> Place:
        kind = node.node_type.lower()
        levels = {"min_level_m": node.min_level, "max_level_m": node.max_level} \
            if kind == "tank" else {}
        return Place(name=name, x=node.coordinates[0], y=node.coordinates[1],
                     kind="customer" if name in customers else kind, **levels)

    def size(link: Any) -> dict[str, float]:
        if link.link_type != "Pipe":
            return {}
        return {"diameter_mm": round(link.diameter * 1000), "length_m": round(link.length, 1)}

    return Drawing(
        network=network.name,
        places=tuple(place(name, node) for name, node in model.nodes()),
        links=tuple(
            Link(name=name, kind=link.link_type.lower(),
                 start=link.start_node_name, end=link.end_node_name, **size(link),
                 points=(link.start_node.coordinates, *link.vertices, link.end_node.coordinates))
            for name, link in model.links()
        ),
    )


class _WntrBasedSolver:
    """The steps that are the same for both solvers. A subclass gives only _simulate()."""

    name = ""

    @property
    def version(self) -> str:
        return f"wntr-{wntr.__version__}-adapter-{_ADAPTER_VERSION}"

    def run(self, network: Network, closed_pipes: Collection[str]) -> SolverResult:
        if isinstance(closed_pipes, str):
            raise TypeError("closed_pipes must be a collection of names, not one string")
        closed = tuple(sorted(set(closed_pipes)))
        unknown = [p for p in closed if p not in network.pipe_ids]
        if unknown:
            raise UnknownPipeError(
                f"Pipe {', '.join(unknown)} does not exist. "
                f"{network.name} has {len(network.pipe_ids)} pipes."
            )
        if _file_hash(Path(network.inp_path)) != network.sha256:
            raise NetworkFileError(f"The file of {network.name} changed after it was loaded.")

        model = wntr.network.WaterNetworkModel(network.inp_path)
        for pipe in closed:
            _close_for_full_period(model, pipe)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                raw = self._simulate(model)
        except Exception as error:  # noqa: BLE001 - each solver failure means "no result"
            raise SolverError(f"{self.name} failed: {error}") from error
        return self._to_result(network, model, closed, raw)

    def _simulate(self, model: Any) -> Any:
        raise NotImplementedError

    def _to_result(
        self, network: Network, model: Any, closed: tuple[str, ...], raw: Any
    ) -> SolverResult:
        pressure, demand = raw.node["pressure"], raw.node["demand"]
        flow_m3h, speed = raw.link["flowrate"] * _SECONDS_PER_HOUR, raw.link["velocity"]
        times = tuple(int(t) for t in pressure.index)
        if raw.error_code is not None or not times or times[-1] < model.options.time.duration:
            raise SolverError(f"{self.name} did not complete the full period.")
        for pipe in closed:
            flow = float(raw.link["flowrate"][pipe].abs().max())
            if not flow <= _MAX_FLOW_IN_CLOSED_PIPE_M3S:
                raise SolverError(
                    f"{self.name}: pipe {pipe} did not stay closed ({flow:.4f} m3/s)."
                )
        try:
            return SolverResult(
                solver=self.name,
                network_sha256=network.sha256,
                closed_pipes=closed,
                times_s=times,
                pressure_m={n: tuple(pressure[n].tolist()) for n in network.customer_nodes},
                tanks={
                    name: TankSeries(
                        min_level_m=tank.min_level,
                        level_m=tuple(pressure[name].tolist()),
                        outflow_m3h=tuple((-demand[name] * _SECONDS_PER_HOUR).tolist()),
                    )
                    for name, tank in model.tanks()
                },
                links={
                    name: LinkSeries(
                        flow_m3h=tuple(flow_m3h[name].tolist()),
                        speed_m_s=tuple(speed[name].abs().tolist())
                        if link.link_type == "Pipe" else None,
                    )
                    for name, link in model.links()
                },
            )
        except (ValidationError, KeyError) as error:
            raise SolverError(f"{self.name} gave an incomplete result: {error}") from error


class EpanetSolver(_WntrBasedSolver):
    """EPANET, the usual solver. Fast, but it can take water from an empty tank.

    Use it in an IsolatedSolver if other EPANET processes run at the same time.
    """

    name = "epanet"

    def _simulate(self, model: Any) -> Any:
        # EPANET writes files. A private folder prevents a conflict between two runs.
        with tempfile.TemporaryDirectory(prefix="wg_", ignore_cleanup_errors=True) as folder:
            simulator = wntr.sim.EpanetSimulator(model)
            return simulator.run_sim(file_prefix=str(Path(folder) / "run"), convergence_error=True)


class WntrSolver(_WntrBasedSolver):
    """The second, independent solver. Slower, and it does not let empty tanks supply water."""

    name = "wntr"

    def _simulate(self, model: Any) -> Any:
        return wntr.sim.WNTRSimulator(model).run_sim(convergence_error=True)


def _file_hash(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as error:
        raise NetworkFileError(f"Cannot open the network file {path.name}.") from error


def _close_for_full_period(model: Any, pipe: str) -> None:
    """Close a pipe, and remove the controls that can open it again.

    Example: in Net3, the level of tank 1 opens pipe 330. If only the start status is
    "closed", the simulation opens the pipe again and the study has no value.
    """
    model.get_link(pipe).initial_status = wntr.network.LinkStatus.Closed
    for name, control in list(model.controls()):
        targets = {getattr(action.target()[0], "name", None) for action in control.actions()}
        if targets == {pipe}:
            model.remove_control(name)
        elif pipe in targets:
            raise SolverError(f"Control {name} acts on pipe {pipe} and also on other parts.")
