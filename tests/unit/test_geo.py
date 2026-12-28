"""The network on the street map must keep its shape and stand at the two known places."""

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from water_guard.domain.geo import Anchor, put_on_map, to_web_mercator
from water_guard.domain.models import Drawing, Link, Place

WEST = Anchor(place="A", longitude=-106.6851, latitude=35.1344)
EAST = Anchor(place="B", longitude=-106.5073, latitude=35.0713)
numbers = st.floats(-100, 100)


def drawing(*points: tuple[float, float]) -> Drawing:
    places = tuple(Place(name=n, kind="customer", x=x, y=y)
                   for n, (x, y) in zip("ABC", points, strict=True))
    return Drawing(network="Tiny", places=places,
                   links=(Link(name="1", kind="pipe", start="A", end="C",
                               points=(points[0], points[2])),))


def test_web_mercator_has_the_known_values() -> None:
    assert to_web_mercator(0, 0) == pytest.approx((0, 0), abs=1e-6)
    assert to_web_mercator(180, 85.0511287798) == pytest.approx((20037508.34, 20037508.34), abs=1)


@given(a=st.tuples(numbers, numbers), b=st.tuples(numbers, numbers), c=st.tuples(numbers, numbers))
def test_anchors_are_exact_and_the_shape_does_not_change(
    a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]
) -> None:
    before = complex(*b) - complex(*a)
    assume(abs(before) > 1)
    moved = put_on_map(drawing(a, b, c), WEST, EAST, "note")
    at = {p.name: complex(p.x, p.y) for p in moved.places}
    assert (at["A"].real, at["A"].imag) == pytest.approx(to_web_mercator(-106.6851, 35.1344))
    assert (at["B"].real, at["B"].imag) == pytest.approx(to_web_mercator(-106.5073, 35.0713))
    # The same angle and the same relation of lengths for the third point.
    ratio = (complex(*c) - complex(*a)) / before
    new_ratio = (at["C"] - at["A"]) / (at["B"] - at["A"])
    assert abs(ratio - new_ratio) < 1e-6 * max(1, abs(ratio))
    assert moved.links[0].points[1] == (at["C"].real, at["C"].imag)
    assert moved.position is not None and moved.position.note == "note"


def test_two_anchors_at_one_place_are_an_error() -> None:
    with pytest.raises(ValueError, match="different places"):
        put_on_map(drawing((1, 1), (1, 1), (2, 2)), WEST, EAST, "note")
