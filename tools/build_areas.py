"""Store real pipes of real places for the screen (map only, no verdict).

    python tools/build_areas.py osm                      all areas from OpenStreetMap
    python tools/build_areas.py osm mumbai london        only these
    python tools/build_areas.py bwssb                    Bangalore, from data/bangalore-water/

OpenStreetMap: one question for each area, with a pause, as the service asks.
"""

import json
import math
import sys
import time
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path[:0] = [str(Path(__file__).parents[1]), str(Path(__file__).parent)]

import bwssb  # noqa: E402

from water_guard.adapters.areas import FOLDER  # noqa: E402
from water_guard.domain.areas import Area, RealPipe, RealPlace  # noqa: E402

SERVICES = ("https://overpass-api.de/api/interpreter",
            "https://overpass.private.coffee/api/interpreter")
HALF_SIZE_DEGREES = 0.045  # about 5 km to the north and to the south
CENTRES = {
    "bangalore-centre": ("Bangalore, centre", "India", 12.9716, 77.5946),
    "bangalore-koramangala": ("Bangalore, Koramangala", "India", 12.9352, 77.6245),
    "bangalore-whitefield": ("Bangalore, Whitefield", "India", 12.9698, 77.7500),
    "chennai": ("Chennai", "India", 13.0827, 80.2707),
    "delhi": ("Delhi", "India", 28.6139, 77.2090),
    "hyderabad": ("Hyderabad", "India", 17.3850, 78.4867),
    "mumbai": ("Mumbai", "India", 19.0760, 72.8777),
    "berlin": ("Berlin", "Germany", 52.5200, 13.4050),
    "london": ("London", "United Kingdom", 51.5074, -0.1278),
    "new-york": ("New York", "United States", 40.7128, -74.0060),
    "singapore": ("Singapore", "Singapore", 1.3521, 103.8198),
    "vancouver": ("Vancouver", "Canada", 49.2500, -123.1200),
}
KINDS = {"water_tower": "tower", "water_works": "works", "pumping_station": "pumps",
         "reservoir_covered": "tank", "storage_tank": "tank"}


def from_osm(key: str) -> Area:
    name, country, lat, lon = CENTRES[key]
    dy, dx = HALF_SIZE_DEGREES, HALF_SIZE_DEGREES / math.cos(math.radians(lat))
    west, south, east, north = (round(v, 5) for v in (lon - dx, lat - dy, lon + dx, lat + dy))
    box = f"({south},{west},{north},{east})"
    found = ask(f"""[out:json][timeout:40];
        way["man_made"="pipeline"]{box}; out tags geom;
        (nwr["man_made"~"^(water_tower|water_works|pumping_station|reservoir_covered)$"]{box};
         nwr["man_made"="storage_tank"]["content"="water"]{box};); out tags center;""")
    pipes, places = [], []
    for item in found["elements"]:
        tags = item.get("tags", {})
        if tags.get("man_made") == "pipeline":
            if "water" in tags.get("substance", tags.get("type", "")).split(";")[0] \
                    and "waste" not in tags.get("substance", ""):
                points = tuple((p["lon"], p["lat"]) for p in item["geometry"])
                pipes.append(RealPipe(
                    points=points, diameter_mm=bwssb.millimetres(tags.get("diameter")),
                                      name=tags.get("name", "")[:200]))
        else:
            at = item.get("center", item)
            places.append(RealPlace(kind=KINDS[tags["man_made"]], at=(at["lon"], at["lat"]),
                                    name=tags.get("name", "")[:200]))
    return Area(
        id=key, name=name, country=country, source="OpenStreetMap contributors",
        source_url="https://www.openstreetmap.org/copyright", licence="ODbL 1.0",
        read_on=datetime.now(UTC).date(), west=west, south=south, east=east, north=north,
        pipes=tuple(pipes), places=tuple(places),
    )


def ask(question: str) -> dict[str, Any]:
    body = urllib.parse.urlencode({"data": question}).encode()
    problem: Exception | None = None
    for service in SERVICES * 2:
        request = urllib.request.Request(  # noqa: S310 - only the fixed addresses above
            service, body, {"User-Agent": "map-area-tool/1.0"})
        try:
            with urllib.request.urlopen(request, timeout=50) as answer:  # noqa: S310 - fixed https
                result: dict[str, Any] = json.load(answer)
                return result
        except OSError as error:
            problem = error
            time.sleep(5)
    raise SystemExit(f"OpenStreetMap does not answer: {problem}")


def save(area: Area) -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    text = area.model_dump_json(exclude={"facts"}, exclude_defaults=True)
    (FOLDER / f"{area.id}.json").write_text(text + "\n", encoding="utf-8", newline="\n")
    print(area.name, area.facts.model_dump(), flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "osm":
        for wanted in sys.argv[2:] or CENTRES:
            save(from_osm(wanted))
            time.sleep(2)
    else:
        for found in bwssb.areas(Path(__file__).parents[1] / "data/bangalore-water"):
            save(found)
