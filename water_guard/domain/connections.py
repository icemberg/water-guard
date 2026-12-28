"""Which pipes lose their link if one pipe is closed? Only from the map, and never a verdict.

A pipe has a link if there is a way through other pipes to a large pipe, or out of the view. This
says nothing about the pressure: a pipe can keep its link and still have too little water.

Lines that touch in the ground are often some metres apart on the map. So the check reads the map
two times, with a small and with a wide gap. If the two do not agree, the answer is "cannot tell".
In the centre of Bangalore, only 42 of 196 results of the small gap stay with the wide gap.

The valves are not used. With the mapped valves, a repair of one pipe in the centre of Bangalore
would close 356 of 413 km, so many valves are not on the map.
"""

import math
from collections import defaultdict
from collections.abc import Iterator
from typing import Literal

from pydantic import BaseModel, ConfigDict

from water_guard.domain.areas import Area, Point, RealPipe, length_km

SMALL_GAP_M, WIDE_GAP_M = 5.0, 20.0
_CELL_M = 50.0
_LARGE_MM = 300
_METRES_PER_DEGREE = 111_195.0

NOT_A_VERDICT = (
    "This is not a verdict. It uses only the lines on the map and calculates no pressure. "
    f"It reads the map two times, with gaps of {SMALL_GAP_M:.0f} m and of {WIDE_GAP_M:.0f} m "
    "between connected pipes. The map can have errors."
)
Flat = tuple[float, float]
Cell = tuple[int, int]


class ConnectionCheck(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    pipe: int  # the position in Area.pipes
    result: Literal["others lose their link", "others keep their link", "cannot tell"]
    title: str
    text: str
    note: str = NOT_A_VERDICT
    lost: tuple[int, ...] = ()
    lost_km: float = 0.0


class Connections:
    """The links between the pipes of one area. Build it one time, and then ask for each pipe."""

    def __init__(self, area: Area) -> None:
        self._pipes = area.pipes
        self._large = {i for i, pipe in enumerate(area.pipes) if _is_large(pipe)}
        self._leaving = {i for i, pipe in enumerate(area.pipes)
                         if not all(area.west <= x <= area.east and area.south <= y <= area.north
                                    for x, y in pipe.points)}
        self._readings = [_touching_pipes(area, gap_m) for gap_m in (SMALL_GAP_M, WIDE_GAP_M)]
        self._linked = [self._reach(next_to, without=None) for next_to in self._readings]

    def check(self, pipe: int) -> ConnectionCheck:
        if not 0 <= pipe < len(self._pipes):
            raise IndexError(pipe)
        if problem := self._why_unknown(pipe):
            return ConnectionCheck(pipe=pipe, result="cannot tell", title="Cannot tell",
                                   text=problem)
        small, wide = (linked - self._reach(next_to, without=pipe) - {pipe}
                       for linked, next_to in zip(self._linked, self._readings, strict=True))
        lost, unclear = tuple(sorted(small & wide)), len(small ^ wide)
        if not lost and unclear:
            return ConnectionCheck(
                pipe=pipe, result="cannot tell", title="Cannot tell",
                text=f"{_count(unclear)} possibly {'loses its' if unclear == 1 else 'lose their'} "
                     "link. It depends on a small gap between two lines on the map, and we do not "
                     "know if the pipes touch there.")
        if not lost:
            return ConnectionCheck(
                pipe=pipe, result="others keep their link", title="No other pipe loses its link",
                text="On this map, all other pipes keep a way to a large pipe or out of the view. "
                     "Their pressure can still become too low.")
        km = sum(length_km(self._pipes[i].points) for i in lost)
        what = f"{_count(len(lost))} {'loses its' if len(lost) == 1 else 'lose their'} link"
        more = f"{unclear} more possibly lost: this depends on small gaps. " if unclear else ""
        length = f"{km:.1f} km" if km >= 1 else f"{max(1, round(km * 1000))} m"
        return ConnectionCheck(
            pipe=pipe, result="others lose their link", title=what,
            text=f"On this map, {length} of pipes has no other way to a large pipe or out of the "
                 f"view. {more}Other pipes can also get too little water.",
            lost=lost, lost_km=round(km, 3))

    def _why_unknown(self, pipe: int) -> str | None:
        if pipe in self._large:
            return ("This is a large pipe. The map does not show where the large pipes get their "
                    "water, so we do not know which pipes depend on this one.")
        if pipe in self._leaving:
            return "This pipe goes out of the view, so we do not see all pipes that it feeds."
        if pipe not in self._linked[0]:
            return ("On this map, this pipe has no link to a large pipe, also when it is open. "
                    "So the map has a gap here.")
        return None

    def _reach(self, next_to: list[set[int]], without: int | None) -> set[int]:
        """All pipes with a way to a large pipe or out of the view."""
        found = (self._large | self._leaving) - {without}
        waiting = list(found)
        while waiting:
            new = next_to[waiting.pop()] - found - {without}
            found |= new
            waiting += new
        return found


def largest_effect(area: Area) -> int | None:
    """The pipe that takes the link from the greatest length of other pipes. This is slow."""
    connections = Connections(area)
    checks = [connections.check(i) for i in range(len(area.pipes))]
    best = max(checks, key=lambda check: check.lost_km, default=None)
    return best.pipe if best and best.lost else None


def _count(pipes: int) -> str:
    return "1 other pipe" if pipes == 1 else f"{pipes} other pipes"


def _is_large(pipe: RealPipe) -> bool:
    return (pipe.diameter_mm or 0) > _LARGE_MM or (pipe.over_mm or 0) >= _LARGE_MM


def _touching_pipes(area: Area, gap_m: float) -> list[set[int]]:
    """Two pipes touch if an end of one is near the other, or if they share a point."""
    east_m = _METRES_PER_DEGREE * math.cos(math.radians((area.south + area.north) / 2))

    def flat(point: Point) -> Flat:
        return (point[0] - area.west) * east_m, (point[1] - area.south) * _METRES_PER_DEGREE

    lines = [[flat(point) for point in pipe.points] for pipe in area.pipes]
    parts: dict[Cell, list[tuple[int, Flat, Flat]]] = defaultdict(list)
    users: dict[Point, set[int]] = defaultdict(set)
    for i, line in enumerate(lines):
        for a, b in zip(line, line[1:], strict=False):
            for cell in _cells(a, b, gap_m):
                parts[cell].append((i, a, b))
        for point in area.pipes[i].points:
            users[point].add(i)

    next_to: list[set[int]] = [set() for _ in lines]
    for group in users.values():
        for i in group:
            next_to[i] |= group
    for i, line in enumerate(lines):
        for end in (line[0], line[-1]):
            for j, a, b in parts[_cell(end)]:
                if j not in next_to[i] and _distance(end, a, b) <= gap_m:
                    next_to[i].add(j)
                    next_to[j].add(i)
    for i, group in enumerate(next_to):
        group.discard(i)
    return next_to


def _cell(point: Flat) -> Cell:
    return math.floor(point[0] / _CELL_M), math.floor(point[1] / _CELL_M)


def _cells(a: Flat, b: Flat, gap_m: float) -> Iterator[Cell]:
    """Each cell from which a point can be near this part of a line."""
    low = _cell((min(a[0], b[0]) - gap_m, min(a[1], b[1]) - gap_m))
    high = _cell((max(a[0], b[0]) + gap_m, max(a[1], b[1]) + gap_m))
    for x in range(low[0], high[0] + 1):
        for y in range(low[1], high[1] + 1):
            yield x, y


def _distance(point: Flat, a: Flat, b: Flat) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    size = dx * dx + dy * dy
    part = 0.0 if size == 0 else ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / size
    part = min(1.0, max(0.0, part))
    return math.hypot(point[0] - a[0] - part * dx, point[1] - a[1] - part * dy)
