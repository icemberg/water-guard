"""Read the files of the Bangalore water board (BWSSB) in data/bangalore-water/.

The KMZ files have each pipe at its place, but no diameter. The PDF map of the small pipes has the
same lines, and the colour of a line is its diameter. So we fit the PDF page to the earth, and give
each pipe the size of the PDF line that has the same two ends.

The PDF map of the large pipes has numbers, about 100 m away from the pipes. A test with the valves
showed that we cannot know which pipe a number belongs to. So large pipes stay "larger than 300 mm".
"""

import io
import math
import re
import zipfile
import zlib
from collections import Counter
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import numpy as np
from scipy.spatial import cKDTree

from water_guard.domain.areas import Area, Point, RealPipe, RealPlace, length_km
from water_guard.domain.connections import largest_effect

Line = tuple[Point, ...]
Box = tuple[float, float, float, float]  # west, south, east, north
Array = np.ndarray[Any, Any]
PART_SIZE_KM = 4
PARTS_OF_BANGALORE = (
    ("bangalore-centre-bwssb", "Bangalore, centre, all pipes", 12.9716, 77.5946),
    ("bangalore-koramangala-bwssb", "Bangalore, Koramangala, all pipes", 12.9352, 77.6245),
    ("bangalore-whitefield-bwssb", "Bangalore, Whitefield, all pipes", 12.9698, 77.7500),
)

# The legend of the PDF, from top to bottom. The first entry is "all other values", and the last two
# are the division border and the road.
LEGEND = (None, 50, 63, 75, 80, 90, 100, 110, 125, 150, 160, 200, 210, 225, 230, 250, 273, 290, 300,
          None, None)
PIPE_LAYER, LEGEND_LAYER = b"/OC3", b"/OC8"
SAME_PLACE_M = 1.0


def areas(folder: Path) -> Iterator[Area]:
    """The whole city with its large pipes, and some parts with all pipes and all valves."""
    large = read_lines(folder / "pipes-over-300mm.kmz")
    small = read_lines(folder / "pipes-300mm-or-less.kmz")
    sizes = dict(zip(small, diameters(small, folder / "pipes-300mm-or-less-with-diameters.pdf"),
                     strict=True))
    valves = list(read_valves(folder / "valves.kmz"))
    xs, ys = zip(*(p for line in large for p in line), strict=True)
    yield make_area(
        "bangalore-bwssb", "Bangalore, large pipes of the whole city",
        "This view has only the pipes and the valves larger than 300 mm.",
        (min(xs), min(ys), max(xs), max(ys)), large, [], sizes,
        [v for v in valves if (v.diameter_mm or 0) > 300],
    )
    total = round(sum(length_km(line) for line in small))
    for key, name, lat, lon in PARTS_OF_BANGALORE:
        dy = PART_SIZE_KM / 2 / 110.6
        dx = dy / math.cos(math.radians(lat))
        box = (round(lon - dx, 5), round(lat - dy, 5), round(lon + dx, 5), round(lat + dy, 5))
        part = make_area(
            key, name, f"This view has all pipes in a part of {PART_SIZE_KM} x {PART_SIZE_KM} km. "
                       f"For the whole city, the source has {total:,} km of small pipes.",
            box, touching(large, box), touching(small, box), sizes,
            [v for v in valves if is_inside(v.at, box)],
        )
        yield part.model_copy(update={"example_pipe": largest_effect(part)})


def make_area(key: str, name: str, remark: str, box: Box, large: list[Line], small: list[Line],
              sizes: dict[Line, int | None], valves: list[RealPlace]) -> Area:
    originals = [*large, *small]
    pipes = []
    for i, line in enumerate(without_extra_points(originals)):
        if i < len(large):
            pipes.append(RealPipe(points=line, over_mm=300))
        else:
            size = sizes[originals[i]]
            pipes.append(RealPipe(points=line, diameter_mm=size, up_to_mm=None if size else 300))
    west, south, east, north = box
    return Area(
        id=key, name=name, country="India", remark=remark,
        source="BWSSB, the Bangalore water board (through OpenCity)",
        source_url="https://data.opencity.in/dataset/bwssb-water-supply-lines-map-of-bengaluru",
        licence="Public domain, as the page says", read_on=datetime.now(UTC).date(),
        west=west, south=south, east=east, north=north, pipes=tuple(pipes), places=tuple(valves),
    )


# ---------- the diameters from the PDF


def diameters(lines: list[Line], pdf: Path) -> list[int | None]:
    """The size of each line, or None if the PDF has no line, or lines of different sizes, there."""
    drawn = list(read_strokes(pdf))
    legend = sorted(((p[0][1], colour) for layer, colour, p in drawn if layer == LEGEND_LAYER),
                    reverse=True)
    if len(legend) != len(LEGEND):
        raise SystemExit(f"The legend has {len(legend)} entries, not {len(LEGEND)}.")
    size_of = {colour: size for (_, colour), size in zip(legend, LEGEND, strict=True)}
    strokes = [(size_of[colour], np.array(p)) for layer, colour, p in drawn if layer == PIPE_LAYER]
    earth = [to_metres(line) for line in lines]
    move = fit([p for _, p in strokes], earth)
    placed = [(size, move(p)) for size, p in strokes]

    ends = np.array([np.r_[p[0], p[-1]] for _, p in placed])
    tree = cKDTree(np.vstack([ends, ends[:, [2, 3, 0, 1]]]))  # a line can have the other direction
    lengths = np.array([length(p) for _, p in placed])
    result: list[int | None] = []
    for line in earth:
        near = tree.query_ball_point(np.r_[line[0], line[-1]], SAME_PLACE_M)
        own = length(line)
        found = {placed[i % len(placed)][0] for i in near
                 if abs(lengths[i % len(placed)] - own) < SAME_PLACE_M + 0.02 * own}
        result.append(found.pop() if len(found) == 1 else None)
    return result


def read_strokes(pdf: Path) -> Iterator[tuple[bytes, bytes, list[tuple[float, float]]]]:
    """Each line on the page: its layer, its colour and its points. ArcMap writes simple pages."""
    streams = re.findall(rb"stream\r?\n(.*?)endstream", pdf.read_bytes(), re.DOTALL)
    page = zlib.decompressobj().decompress(max(streams, key=len))
    layers: list[bytes] = []
    words: list[bytes] = []
    parts: list[list[tuple[float, float]]] = []
    colour = b""
    for word in page.split():
        match word:
            case b"m":
                parts.append([(float(words[-2]), float(words[-1]))])
            case b"l":
                parts[-1].append((float(words[-2]), float(words[-1])))
            case b"S":
                yield from ((layers[-1] if layers else b"", colour, p) for p in parts if len(p) > 1)
                parts = []
            case b"n" | b"f" | b"f*":
                parts = []
            case b"RG":
                colour = b" ".join(words[-3:])
            case b"BDC":
                layers.append(words[-1])
            case b"EMC":
                layers.pop()
            case _:
                words.append(word)
                continue
        words.clear()


def fit(page: list[Array], earth: list[Array]) -> Any:
    """Find how the page lies on the earth. The longest lines have a unique shape, so they start."""
    page_length = np.array([length(p) for p in page])
    earth_length = np.array([length(p) for p in earth])
    top = min(1500, len(page), len(earth))
    long_page, long_earth = np.argsort(-page_length)[:top], np.argsort(-earth_length)[:top]
    scale = float(np.median(earth_length[long_earth] / page_length[long_page]))

    def start(line: Array) -> Array:
        """The same end for a line and for its copy in the other direction."""
        way = line[-1] - line[0]
        return line[0] if tuple(way) > tuple(-way) else line[-1]

    def shape(line: Array, factor: float) -> Array:
        way = line[-1] - line[0]
        way = way if tuple(way) > tuple(-way) else -way
        return np.r_[way, length(line)] * factor

    tree = cKDTree([shape(earth[i], 1) for i in long_earth])
    distance, index = tree.query([shape(page[i], scale) for i in long_page])
    good = distance < 0.03 * page_length[long_page] * scale
    here = np.array([start(page[i]) for i in long_page[good]])
    there = np.array([start(earth[i]) for i in long_earth[index[good]]])
    offset = there - here * scale
    agree = max((np.hypot(*(offset - o).T) < 400 for o in offset[::3]), key=np.sum)

    ends = np.array([q for p in page for q in (p[0], p[-1])])
    targets = np.array([q for p in earth for q in (p[0], p[-1])])
    tree = cKDTree(targets)
    solution = np.linalg.lstsq(terms(here[agree], 1), there[agree], rcond=None)[0]
    degree = 1
    for limit_m, next_degree in ((60, 1), (30, 1), (15, 1), (8, 2), (4, 2), (2, 2), (2, 2)):
        distance, index = tree.query(terms(ends, degree) @ solution)
        good, degree = distance < limit_m, next_degree
        solution = np.linalg.lstsq(terms(ends[good], degree), targets[index[good]], rcond=None)[0]
    placed = terms(ends, degree) @ solution
    distance, _ = tree.query(placed)
    share = float((distance < SAME_PLACE_M).mean())
    print(f"PDF on the earth: {share:.1%} of the line ends within 1 m, "
          f"median error {np.median(distance):.2f} m")
    # A bad fit can push all lines onto one point, and there each distance is zero.
    kept_size = np.ptp(placed, axis=0) / (np.ptp(ends, axis=0) * scale)
    if share < 0.95 or np.any(np.abs(kept_size - 1) > 0.05):
        raise SystemExit("The PDF does not fit to the pipes, so its sizes cannot be used.")
    return lambda points: terms(points, degree) @ solution


def terms(points: Array, degree: int) -> Array:
    x, y = points.T / 1000
    columns = [np.ones_like(x), x, y]
    return np.stack(columns + ([x * x, x * y, y * y] if degree == 2 else []), axis=1)


def to_metres(line: Line) -> Array:
    """A flat drawing around the centre of the city. It is exact enough to compare two maps."""
    lon, lat = np.array(line).T
    return np.stack([(lon - 77.6) * 111_320 * math.cos(math.radians(12.97)),
                     (lat - 12.97) * 110_600], axis=1)


def length(line: Array) -> float:
    return float(np.hypot(*np.diff(line, axis=0).T).sum())


# ---------- the KMZ files


def kml(file: Path) -> bytes:
    with zipfile.ZipFile(file) as archive:
        return archive.read("doc.kml")


def is_inside(point: Point, box: Box) -> bool:
    return box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]


def touching(lines: list[Line], box: Box) -> list[Line]:
    return [line for line in lines if any(is_inside(point, box) for point in line)]


def tag(element: ElementTree.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def read_lines(file: Path) -> list[Line]:
    """Each different line. The file also has copies, and rings that are only one point."""
    found: dict[Line, None] = {}
    for _, element in ElementTree.iterparse(io.BytesIO(kml(file))):  # noqa: S314 - our own data folder
        if tag(element) != "LineString":
            continue
        text = next((e.text or "" for e in element if tag(e) == "coordinates"), "")
        points: list[Point] = []
        for item in text.split():
            lon, lat = (round(float(v), 6) for v in item.split(",")[:2])
            if not points or points[-1] != (lon, lat):
                points.append((lon, lat))
        if len(points) > 1:
            line = tuple(points)
            found.setdefault(min(line, line[::-1]))
    return list(found)


def without_extra_points(lines: list[Line], tolerance_km: float = 0.001) -> list[Line]:
    """Remove points that are on a straight part (1 m). Points that lines share must stay."""
    uses = Counter(point for line in lines for point in set(line))

    def reduce(line: Line) -> Line:
        kept = [line[0]]
        for before, point, after in zip(line, line[1:], line[2:], strict=False):
            detour = length_km((kept[-1], point, after)) - length_km((kept[-1], after))
            if uses[point] > 1 or detour > tolerance_km / 10 or before == after:
                kept.append(point)
        return (*kept, line[-1])

    return [reduce(line) for line in lines]


def read_valves(file: Path) -> Iterator[RealPlace]:
    for _, element in ElementTree.iterparse(io.BytesIO(kml(file))):  # noqa: S314 - our own data folder
        if tag(element) != "Placemark":
            continue
        fields = {e.get("name"): e.text or "" for e in element.iter() if tag(e) == "SimpleData"}
        at = next((e.text or "" for e in element.iter() if tag(e) == "coordinates"), "")
        diameter = millimetres(fields.get("Diameter"))
        if at:
            lon, lat = (round(float(v), 6) for v in at.strip().split(",")[:2])
            yield RealPlace(kind="valve", at=(lon, lat), diameter_mm=diameter)
        element.clear()


def millimetres(text: str | None) -> float | None:
    """A diameter without a unit is in millimetres. An unclear text gives no diameter."""
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(mm|cm|m|\"|in)?\s*", text or "")
    if not match or float(match[1]) <= 0:
        return None
    factor = {"cm": 10.0, "m": 1000.0, '"': 25.4, "in": 25.4}.get(match[2] or "mm", 1.0)
    return round(float(match[1]) * factor, 1)
