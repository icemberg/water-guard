"""The data that moves between the modules. All pressures are in metres of water."""

from enum import StrEnum
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, FiniteFloat, model_validator


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Network(_Frozen):
    """One network file. The hash changes when the file changes, so old results are not reused."""

    name: str
    inp_path: str
    sha256: str
    pipe_ids: frozenset[str]
    customer_nodes: tuple[str, ...]


class Place(_Frozen):
    """One node on the drawing. Only a tank has levels."""

    name: str
    kind: Literal["customer", "junction", "tank", "reservoir"]
    x: FiniteFloat
    y: FiniteFloat
    min_level_m: FiniteFloat | None = None
    max_level_m: FiniteFloat | None = None


class Link(_Frozen):
    """One link on the drawing. Water that goes from `start` to `end` has a positive flow."""

    name: str
    kind: Literal["pipe", "pump", "valve"]
    start: str
    end: str
    points: tuple[tuple[FiniteFloat, FiniteFloat], ...]
    diameter_mm: FiniteFloat | None = None  # only a pipe has a diameter and a length
    length_m: FiniteFloat | None = None


class MapPosition(_Frozen):
    """The drawing has a place on the earth. The note tells if this place is real."""

    note: str


class Drawing(_Frozen):
    """Where the parts of the network are. It has no hydraulic data.

    With a position, all points are in Web Mercator metres. Without it, they have no unit.
    """

    network: str
    places: tuple[Place, ...]
    links: tuple[Link, ...]
    position: MapPosition | None = None


class TankSeries(_Frozen):
    min_level_m: FiniteFloat
    level_m: tuple[FiniteFloat, ...]
    outflow_m3h: tuple[FiniteFloat, ...]


class LinkSeries(_Frozen):
    """The water in one link. The sign of the flow gives the direction. The speed has no sign."""

    flow_m3h: tuple[FiniteFloat, ...]
    speed_m_s: tuple[FiniteFloat, ...] | None  # None: a pump or a valve is not a tube


class SolverResult(_Frozen):
    """The full output of one solver for one set of closed pipes.

    We keep the pressures and not a verdict, so that a new limit can use the same result.
    FiniteFloat rejects NaN and infinity: a comparison with NaN is always false, and a
    "below the limit" check would then pass without a warning.
    """

    solver: str
    network_sha256: str
    closed_pipes: tuple[str, ...]
    times_s: tuple[int, ...]
    pressure_m: dict[str, tuple[FiniteFloat, ...]]
    tanks: dict[str, TankSeries]
    links: dict[str, LinkSeries]  # only to show the water. No verdict uses it.

    @model_validator(mode="after")
    def _is_complete(self) -> Self:
        if not self.times_s or not self.pressure_m:
            raise ValueError("a result must have at least one time step and one customer node")
        steps = len(self.times_s)
        series = [*self.pressure_m.values()]
        for tank in self.tanks.values():
            series += [tank.level_m, tank.outflow_m3h]
        for link in self.links.values():
            series += [link.flow_m3h, *([link.speed_m_s] if link.speed_m_s is not None else [])]
        if any(len(values) != steps for values in series):
            raise ValueError("each series must have one value for each time step")
        return self

    def lowest_pressure(self) -> tuple[str, float]:
        """The customer node with the lowest pressure, and that pressure."""
        node = min(self.pressure_m, key=lambda n: min(self.pressure_m[n]))
        return node, min(self.pressure_m[node])


class Finding(_Frozen):
    """One reason for a verdict. The number gate fills the answer from these values only."""

    rule: str
    solver: str
    detail: str
    place: str = ""
    value: FiniteFloat | None = None
    count: int = 0


class Verdict(StrEnum):
    SAFE = "SAFE"
    NOT_SAFE = "NOT SAFE"
    CANNOT_TELL = "CANNOT TELL"


class Assessment(_Frozen):
    """The verdict with its evidence. All later steps read this and cannot change it."""

    network: str
    closed_pipes: tuple[str, ...]
    limit_m: FiniteFloat
    verdict: Verdict
    findings: tuple[Finding, ...]
    lowest_m: dict[str, tuple[str, FiniteFloat]]  # solver name: (node, pressure)
