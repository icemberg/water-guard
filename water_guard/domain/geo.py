"""Put a drawing on the earth: turn it, scale it and move it. The shape does not change.

Many network files have positions that are only a drawing. Two known places are sufficient
to give each other place a position. The result is in Web Mercator metres, the system of
street maps.
"""

import math

from pydantic import BaseModel, ConfigDict

from water_guard.domain.models import Drawing, MapPosition

_EARTH_RADIUS_M = 6378137.0


class Anchor(BaseModel):
    """One place of the drawing with its position on the earth."""

    model_config = ConfigDict(frozen=True)

    place: str
    longitude: float
    latitude: float


def to_web_mercator(longitude: float, latitude: float) -> tuple[float, float]:
    x = math.radians(longitude) * _EARTH_RADIUS_M
    y = math.log(math.tan(math.pi / 4 + math.radians(latitude) / 2)) * _EARTH_RADIUS_M
    return x, y


def put_on_map(drawing: Drawing, first: Anchor, second: Anchor, note: str) -> Drawing:
    """`note` tells the reader if this position is real. The screen always shows it."""
    places = {p.name: complex(p.x, p.y) for p in drawing.places}
    start, end = places[first.place], places[second.place]
    if start == end:
        raise ValueError("The two anchors must be at different places.")
    target = complex(*to_web_mercator(first.longitude, first.latitude))
    target_end = complex(*to_web_mercator(second.longitude, second.latitude))
    # One complex factor turns and scales. That is why the shape cannot change.
    factor = (target_end - target) / (end - start)

    def move(x: float, y: float) -> tuple[float, float]:
        point = target + factor * (complex(x, y) - start)
        return point.real, point.imag

    return drawing.model_copy(update={
        "places": tuple(
            p.model_copy(update=dict(zip(("x", "y"), move(p.x, p.y), strict=True)))
            for p in drawing.places
        ),
        "links": tuple(
            link.model_copy(update={"points": tuple(move(*point) for point in link.points)})
            for link in drawing.links
        ),
        "position": MapPosition(note=note),
    })
