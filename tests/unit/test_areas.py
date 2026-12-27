"""Real areas: correct lengths and groups, honest gaps, and a safe import."""

import random
import sys
import zipfile
import zlib
from datetime import date
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from water_guard.adapters.areas import FOLDER, load_areas
from water_guard.domain.areas import Area, RealPipe, draw, group_sizes, length_km

sys.path.insert(0, str(Path(__file__).parents[2] / "tools"))
from bwssb import (  # noqa: E402
    LEGEND,
    Line,
    diameters,
    millimetres,
    read_lines,
    read_valves,
    to_metres,
    without_extra_points,
)

HEAD = ('<?xml version="1.0" encoding="UTF-8"?>'
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>')
LINE = "<Placemark><LineString><coordinates>{}</coordinates></LineString></Placemark>"
LINES = HEAD + "".join(LINE.format(points) for points in (
    "77.5,12.9,0 77.505,12.9,0 77.51,12.9,0 77.52,12.9,0",  # 77.505 is extra, 77.51 is shared
    "77.52,12.9,0 77.51,12.9,0 77.505,12.9,0 77.5,12.9,0",  # a copy in the other direction
    "77.51,12.9,0 77.51,12.91,0", "77.7,12.7,0 77.71,12.7,0",
)) + """<Placemark><LinearRing><coordinates>77.5,12.9 77.5,12.9</coordinates>
</LinearRing></Placemark></Document></kml>"""
VALVE = ('<Placemark><ExtendedData><SchemaData><SimpleData name="Diameter">{}</SimpleData>'
         "</SchemaData></ExtendedData><Point><coordinates>77.5,12.9</coordinates></Point></Placemark>")
VALVES = HEAD + "".join(VALVE.format(d) for d in (450, 300, 0)) + "</Document></kml>"


def test_length_has_the_known_value() -> None:
    assert length_km([(77.0, 0.0), (78.0, 0.0)]) == pytest.approx(111.19, abs=0.01)
    assert length_km([(77.0, 60.0), (78.0, 60.0)]) == pytest.approx(55.6, abs=0.05)


def test_lines_are_connected_only_if_they_share_a_point() -> None:
    a, b, c = [(0.0, 0.0), (1.0, 1.0)], [(5.0, 5.0), (1.0, 1.0)], [(9.0, 9.0), (8.0, 8.0)]
    assert group_sizes([a, b, c]) == [2, 1]
    assert group_sizes([]) == []


@given(st.lists(st.lists(st.tuples(st.integers(0, 9), st.integers(0, 9)), min_size=2, max_size=4)))
def test_each_line_is_in_one_group(lines: list[list[tuple[float, float]]]) -> None:
    assert sum(group_sizes(lines)) == len(lines)


@pytest.mark.parametrize(("text", "value"), [
    ("300", 300), ("300 mm", 300), ("1.2 m", 1200), ("30 cm", 300), ('12"', 304.8),
    ("0", None), ("about 300", None), ("300;400", None), ("", None), (None, None),
])
def test_an_unclear_diameter_is_not_a_guess(text: str | None, value: float | None) -> None:
    assert millimetres(text) == value


def kmz(folder: Path, name: str, text: str) -> None:
    with zipfile.ZipFile(folder / name, "w") as archive:
        archive.writestr("doc.kml", text)


def pdf_page(lines: list[Line], sizes: list[int]) -> bytes:
    """A page like the one of the water board: turned, smaller, and with a colour for each size."""
    colour = {size: f"0 0 {i / 100}" for i, size in enumerate(LEGEND)}
    text = ["/OC /OC3 BDC"]
    for line, size in zip(lines, sizes, strict=True):
        points = [((x * 0.9998 - y * 0.02) / 16 + 900, (x * 0.02 + y * 0.9998) / 16 + 1500)
                  for x, y in to_metres(line)]
        way = " ".join(f"{x:.5f} {y:.5f} {'l' if i else 'm'}" for i, (x, y) in enumerate(points))
        text.append(f"{colour[size]} RG {way} S")
    text.append("EMC /OC /OC8 BDC")
    text += [f"0 0 {i / 100} RG 5 {500 - i * 10} m 9 {500 - i * 10} l S"
             for i in range(len(LEGEND))]
    page = zlib.compress("\n".join([*text, "EMC"]).encode())
    return b"%PDF-1.5\n1 0 obj << >> stream\r\n" + page + b"\r\nendstream endobj"


def test_the_colour_of_the_pdf_gives_the_diameter(tmp_path: Path) -> None:
    rng = random.Random(7)  # noqa: S311 - test data
    lines: list[Line] = []
    for _ in range(300):
        lon, lat = rng.uniform(77.5, 77.7), rng.uniform(12.9, 13.05)
        lines.append(((lon, lat), (lon + rng.uniform(-.01, .01), lat + rng.uniform(-.01, .01))))
    sizes = [rng.choice([63, 100, 150, 300]) for _ in lines]
    pdf = tmp_path / "map.pdf"
    # One more line at the same place with a different size: now this size is not certain.
    pdf.write_bytes(pdf_page([*lines, lines[0]], [*sizes, 200]))
    assert diameters(lines, pdf) == [None, *sizes[1:]]
    unknown = ((77.6, 12.97), (77.601, 12.971))
    assert diameters([*lines, unknown], pdf)[-1] is None


def test_a_pdf_that_does_not_fit_is_refused(tmp_path: Path) -> None:
    rng = random.Random(1)  # noqa: S311 - test data

    def anything() -> list[Line]:
        return [tuple((rng.uniform(77.5, 77.7), rng.uniform(12.9, 13.05)) for _ in range(2))
                for _ in range(60)]

    pdf = tmp_path / "map.pdf"
    pdf.write_bytes(pdf_page(anything(), [100] * 60))
    with pytest.raises(SystemExit, match="does not fit"):
        diameters(anything(), pdf)


def test_lines_and_valves_of_the_water_board(tmp_path: Path) -> None:
    kmz(tmp_path, "lines.kmz", LINES)
    kmz(tmp_path, "valves.kmz", VALVES)
    lines = without_extra_points(read_lines(tmp_path / "lines.kmz"))
    # The copy, the ring with one point and the point on a straight part are away.
    assert [len(line) for line in lines] == [3, 2, 2]
    assert group_sizes(lines) == [2, 1]
    assert [v.diameter_mm for v in read_valves(tmp_path / "valves.kmz")] == [450, 300, None]


def test_the_stored_areas_are_good_and_have_a_source() -> None:
    areas = load_areas()
    assert len(areas) == len(list(FOLDER.glob("*.json"))) >= 12
    for area in areas.values():
        assert area.licence and area.source and area.read_on >= date(2026, 12, 27)
        drawn = draw(area)
        west, south, east, north = drawn.box
        assert west < east and south < north
        assert "no verdict" in drawn.note
        # Each pipe touches the area, or the map would show it at a wrong place.
        for pipe in drawn.pipes:
            xs, ys = zip(*pipe.points, strict=True)
            assert min(xs) <= east and max(xs) >= west and min(ys) <= north and max(ys) >= south


def test_the_most_frequent_sizes_come_first() -> None:
    def pipe(degrees: float, size: float | None) -> RealPipe:
        return RealPipe(points=((0, 0), (degrees, 0)), diameter_mm=size)

    area = Area(id="a", name="A", country="C", source="S", source_url="https://example.com",
                licence="L", read_on=date(2026, 12, 27), west=0, south=0, east=1, north=1,
                pipes=(pipe(.1, 100), pipe(.5, 150), pipe(.2, 100), pipe(1, None)))
    assert area.facts.main_sizes == ((150, 55.6), (100, 33.4))
    assert area.facts.with_diameter == 3


def test_a_damaged_file_hides_only_one_area(tmp_path: Path) -> None:
    good = Area(id="a", name="A", country="C", source="S", source_url="https://example.com",
                licence="L", read_on=date(2026, 12, 27), west=0, south=0, east=1, north=1,
                pipes=(RealPipe(points=((0, 0), (1, 1))),))
    (tmp_path / "a.json").write_text(good.model_dump_json(exclude={"facts"}), encoding="utf-8")
    (tmp_path / "b.json").write_text("{", encoding="utf-8")
    assert list(load_areas(tmp_path)) == ["a"]
