"""Real pipes of real places, only to look at. There is no verdict for them.

Public maps have some lines, and for a few of them a diameter. They do not have the water
demand, the heights, the tank levels or the valve positions. Without these, a simulation would
need invented values, and its answer would not be true.
"""

import math
from collections.abc import Sequence
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field

from water_guard.domain.geo import to_web_mercator

NO_VERDICT = (
    "Map only: water-guard gives no verdict here. The public data does not have the water "
    "demand, the heights, the tank levels, the pumps or the valve positions."
)
_EARTH_RADIUS_KM = 6371.0
_LARGE_MM = 300
_SIZES_TO_SHOW = 4
Point = tuple[float, float]  # longitude, latitude


class _Data(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class RealPipe(_Data):
    points: tuple[Point, ...] = Field(min_length=2)
    diameter_mm: float | None = Field(default=None, gt=0)
    # Some sources give only a limit: larger than this, or not larger than this.
    over_mm: float | None = Field(default=None, gt=0)
    up_to_mm: float | None = Field(default=None, gt=0)
    name: str = Field(default="", max_length=200)


class RealPlace(_Data):
    kind: Literal["tower", "works", "pumps", "tank", "valve"]
    at: Point
    diameter_mm: float | None = Field(default=None, gt=0)
    name: str = Field(default="", max_length=200)


class AreaFacts(_Data):
    pipes: int
    length_km: float
    with_diameter: int
    over_300_mm: int  # from the diameter, or from the limit in the source
    up_to_300_mm: int
    main_sizes: tuple[tuple[float, float], ...]  # (diameter in mm, km), the longest first
    groups: int  # pipes that touch each other are one group
    largest_group: int
    places: int
    valves: int


class Area(_Data):
    """One place, as we stored it on one day. The points are longitude and latitude."""

    id: str = Field(pattern=r"^[a-z0-9-]+$")
    name: str
    country: str
    source: str
    source_url: str = Field(pattern=r"^https://")
    licence: str
    remark: str = ""  # what this view leaves out
    read_on: date
    west: float
    south: float
    east: float
    north: float
    pipes: tuple[RealPipe, ...]
    places: tuple[RealPlace, ...] = ()
    # Only an area with all its pipes has this: the connection check is possible there, and this
    # pipe is its example. With only some of the pipes, the check would give false gaps.
    example_pipe: int | None = Field(default=None, ge=0)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def facts(self) -> AreaFacts:
        sizes = group_sizes([pipe.points for pipe in self.pipes])
        by_size: dict[float, float] = {}
        for pipe in self.pipes:
            if pipe.diameter_mm is not None:
                size = pipe.diameter_mm
                by_size[size] = by_size.get(size, 0) + length_km(pipe.points)
        main = sorted(by_size.items(), key=lambda item: -item[1])[:_SIZES_TO_SHOW]
        return AreaFacts(
            main_sizes=tuple((size, round(km, 1)) for size, km in main),
            pipes=len(self.pipes), length_km=round(sum(length_km(p.points) for p in self.pipes), 1),
            with_diameter=sum(p.diameter_mm is not None for p in self.pipes),
            over_300_mm=sum(max(p.diameter_mm or 0, (p.over_mm or 0) + 1) > _LARGE_MM
                            for p in self.pipes),
            up_to_300_mm=sum((p.diameter_mm or p.up_to_mm or _LARGE_MM + 1) <= _LARGE_MM
                             for p in self.pipes),
            groups=len(sizes), largest_group=max(sizes, default=0),
            places=sum(p.kind != "valve" for p in self.places),
            valves=sum(p.kind == "valve" for p in self.places),
        )


class DrawnPipe(_Data):
    points: tuple[tuple[float, float], ...]  # Web Mercator metres
    diameter_mm: float | None
    over_mm: float | None
    up_to_mm: float | None
    name: str


class DrawnPlace(_Data):
    kind: str
    diameter_mm: float | None
    x: float
    y: float
    name: str


class DrawnArea(_Data):
    """An area, ready for the screen."""

    id: str
    name: str
    country: str
    source: str
    source_url: str
    licence: str
    remark: str
    read_on: date
    facts: AreaFacts
    note: str = NO_VERDICT
    example_pipe: int | None  # None: no connection check here
    box: tuple[float, float, float, float]  # west, south, east, north in Web Mercator metres
    pipes: tuple[DrawnPipe, ...]
    places: tuple[DrawnPlace, ...]


def draw(area: Area) -> DrawnArea:
    def flat(point: Point) -> tuple[float, float]:
        x, y = to_web_mercator(*point)
        return round(x, 1), round(y, 1)

    return DrawnArea(
        **area.model_dump(include={"id", "name", "country", "source", "source_url", "licence",
                                   "remark", "read_on", "example_pipe"}),
        facts=area.facts, box=(*flat((area.west, area.south)), *flat((area.east, area.north))),
        pipes=tuple(DrawnPipe(points=tuple(flat(p) for p in pipe.points),
                              diameter_mm=pipe.diameter_mm,
                              over_mm=pipe.over_mm, up_to_mm=pipe.up_to_mm,
                              name=pipe.name)
                    for pipe in area.pipes),
        places=tuple(DrawnPlace(kind=p.kind, name=p.name, diameter_mm=p.diameter_mm,
                                x=flat(p.at)[0], y=flat(p.at)[1]) for p in area.places),
    )


def length_km(points: Sequence[Point]) -> float:
    total = 0.0
    for (lon_a, lat_a), (lon_b, lat_b) in zip(points, points[1:], strict=False):
        east = math.radians(lon_b - lon_a) * math.cos(math.radians((lat_a + lat_b) / 2))
        total += _EARTH_RADIUS_KM * math.hypot(east, math.radians(lat_b - lat_a))
    return total


def group_sizes(lines: Sequence[Sequence[Point]]) -> list[int]:
    """How many lines are in each connected group. Lines are connected if they share a point."""
    parent = list(range(len(lines)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    owner: dict[Point, int] = {}
    for i, line in enumerate(lines):
        for lon, lat in line:
            key = (round(lon, 5), round(lat, 5))  # about 1 metre
            parent[find(i)] = find(owner.setdefault(key, i))
    sizes: dict[int, int] = {}
    for i in range(len(lines)):
        sizes[find(i)] = sizes.get(find(i), 0) + 1
    return sorted(sizes.values(), reverse=True)
