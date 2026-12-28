"""The connection check: correct links, honest gaps, and never a verdict."""

from datetime import date

import networkx as nx
import pytest
from hypothesis import given
from hypothesis import strategies as st

from water_guard.adapters.areas import load_areas
from water_guard.domain.areas import Area, Point, RealPipe
from water_guard.domain.connections import (
    SMALL_GAP_M,
    WIDE_GAP_M,
    Connections,
    largest_effect,
)

METRE = 1 / 111_195  # in degrees, at the equator


def pipe(*points: Point, large: bool = False) -> RealPipe:
    """The points are in metres."""
    return RealPipe(points=tuple((x * METRE, y * METRE) for x, y in points),
                    over_mm=300 if large else None, up_to_mm=None if large else 300)


def area(*pipes: RealPipe, size_m: float = 1000) -> Area:
    return Area(id="a", name="A", country="C", source="S", source_url="https://example.com",
                licence="L", read_on=date(2026, 12, 28), west=0, south=0, east=size_m * METRE,
                north=size_m * METRE, pipes=pipes)


MAIN = pipe((100, 100), (900, 100), large=True)


def test_a_street_with_one_way_in_loses_its_link() -> None:
    check = Connections(area(MAIN, pipe((200, 100), (200, 300)), pipe((200, 300), (200, 500)),
                             pipe((400, 100), (400, 300)))).check(1)
    assert (check.result, check.lost, check.lost_km) == ("others lose their link", (2,), 0.2)
    assert check.title == "1 other pipe loses its link"
    assert "200 m" in check.text


def test_a_ring_keeps_its_link_but_the_text_promises_no_pressure() -> None:
    check = Connections(area(MAIN, pipe((200, 100), (200, 300)), pipe((200, 300), (400, 300)),
                             pipe((400, 300), (400, 100)))).check(1)
    assert (check.result, check.lost) == ("others keep their link", ())
    assert "too low" in check.text


@pytest.mark.parametrize(("gap_m", "result"), [
    (SMALL_GAP_M - 0.1, "others lose their link"), (SMALL_GAP_M + 0.1, "cannot tell"),
    (WIDE_GAP_M - 0.1, "cannot tell"), (WIDE_GAP_M + 0.1, "others keep their link"),
])
def test_a_result_that_depends_on_a_gap_is_not_certain(gap_m: float, result: str) -> None:
    feeder = pipe((200, 100), (200, 300))
    # The street ends near the middle of the feeder, not near its end.
    check = Connections(area(MAIN, feeder, pipe((200 + gap_m, 200), (400, 200)))).check(1)
    assert check.result == result


def test_a_possible_second_way_makes_the_result_uncertain() -> None:
    """In the first version, the example of the centre was such a false loss (2026-12-28)."""
    main_2 = pipe((100, 600), (900, 600), large=True)
    streets = pipe((200, 100), (200, 300)), pipe((200, 300), (200, 590))  # 10 m before main_2
    check = Connections(area(MAIN, *streets, main_2)).check(1)
    assert (check.result, check.lost) == ("cannot tell", ())
    assert "small gap" in check.text


@pytest.mark.parametrize(("number", "reason"), [
    (0, "large pipe"), (1, "out of the view"), (2, "no link"),
])
def test_it_says_cannot_tell_if_the_map_is_not_enough(number: int, reason: str) -> None:
    check = Connections(area(MAIN, pipe((900, 500), (1100, 500)),
                             pipe((500, 500), (600, 500)))).check(number)
    assert (check.result, check.lost) == ("cannot tell", ())
    assert reason in check.text


def test_the_example_has_the_largest_effect() -> None:
    first, second = pipe((200, 100), (200, 300)), pipe((200, 300), (200, 500))
    third = pipe((200, 500), (200, 600))
    assert largest_effect(area(MAIN, second, first, third)) == 2
    assert largest_effect(area(MAIN)) is None


corner = st.tuples(st.integers(1, 5), st.integers(1, 5))
street = st.tuples(corner, corner).filter(lambda ends: ends[0] != ends[1])


@given(st.lists(street, min_size=1, max_size=12), st.integers(1, 3))
def test_it_agrees_with_a_graph_library(streets: list[tuple[Point, Point]], mains: int) -> None:
    # The corners are not in straight lines, so few streets go near another corner by accident.
    at = {(x, y): (x * 150 + 37 * y % 41, y * 150 + 53 * x % 47)
          for x in range(1, 6) for y in range(1, 6)}
    pipes = [pipe(at[a], at[b], large=i < mains) for i, (a, b) in enumerate(streets)]
    connections = Connections(area(*pipes))
    graphs = []
    for reading in connections._readings:
        for i, ends in enumerate(streets):
            for j, other in enumerate(streets):
                assert i == j or not set(ends) & set(other) or j in reading[i]
        graph = nx.Graph([(i, j) for i, group in enumerate(reading) for j in group])
        graph.add_nodes_from(range(len(pipes)))
        graphs.append(graph)
    large = set(range(min(mains, len(pipes))))

    def linked(network: nx.Graph) -> set[int]:
        return set().union(*(nx.node_connected_component(network, i) for i in large))

    for i in range(len(large), len(pipes)):
        lost = []
        for graph in graphs:
            rest = graph.copy()
            rest.remove_node(i)
            lost.append(linked(graph) - linked(rest) - {i})
        check = connections.check(i)
        if i not in linked(graphs[0]):
            assert check.result == "cannot tell"
        else:
            assert set(check.lost) == lost[0] & lost[1]
            assert (check.result == "others keep their link") == (not lost[0] and not lost[1])


def test_only_the_areas_with_all_pipes_have_the_check() -> None:
    areas = load_areas()
    with_check = {key: a for key, a in areas.items() if a.example_pipe is not None}
    assert set(with_check) == {f"bangalore-{part}-bwssb"
                               for part in ("centre", "koramangala", "whitefield")}
    for found in with_check.values():
        assert found.example_pipe is not None
        check = Connections(found).check(found.example_pipe)
        assert check.lost_km > 1
        # Never a word that an engineer can read as an approval.
        assert "safe" not in check.model_dump_json().lower()
        assert "not a verdict" in check.note
