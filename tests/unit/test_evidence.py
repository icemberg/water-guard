"""The screen must show the same facts as the verdict."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tests.fakes import make_result
from water_guard.domain.checker import assess, steps_below, steps_of_impossible_supply
from water_guard.domain.evidence import Evidence, build_evidence
from water_guard.domain.models import Assessment, LinkSeries, SolverResult, TankSeries, Verdict

LIMIT_M = 14.0614
EMPTY = TankSeries(min_level_m=1.0, level_m=(5.0, 1.0), outflow_m3h=(10.0, 456.0))


def evidence_for(*results: SolverResult) -> Evidence:
    verdict, findings = assess(results, LIMIT_M, 0.1)
    return build_evidence(
        Assessment(network="Tiny", closed_pipes=("1",), limit_m=LIMIT_M, verdict=verdict,
                   findings=findings, lowest_m={r.solver: r.lowest_pressure() for r in results}),
        results,
    )


def test_a_value_that_looks_equal_to_the_limit_keeps_its_exact_mark() -> None:
    """14.0613 is shown as 14.06, the same as the limit, but it is below the limit."""
    result = make_result(pressure_m={"A": (14.0613, 14.0614)})
    node = evidence_for(result).solvers[0].nodes["A"]
    assert node.pressure_m == (14.06, 14.06)
    assert node.low_steps == (0,)


def test_the_empty_tank_becomes_a_scene_at_the_correct_hour() -> None:
    first = make_result(solver="epanet", tanks={"T": EMPTY})
    evidence = evidence_for(first, make_result(solver="wntr"))
    (scene,) = [s for s in evidence.scenes if s.tanks]
    assert (scene.solver, scene.step, scene.tanks) == ("epanet", 1, ("T",))
    assert "At hour 1, tank T is empty, but EPANET still takes 456 m³/h" in scene.text
    assert evidence.solvers[0].tanks["T"].impossible_steps == (1,)
    assert evidence.solvers[1].tanks["T"].impossible_steps == ()


def test_the_scenes_start_with_the_closure_and_end_with_the_verdict() -> None:
    low = make_result(solver="wntr", pressure_m={"A": (30.0, -5.0), "B": (25.0, 26.0)})
    evidence = evidence_for(make_result(solver="epanet"), low)
    titles = [s.title for s in evidence.scenes]
    assert titles == ["Closure", "EPANET: no low pressure", "WNTR: low pressure",
                      "The solvers do not agree", "NOT SAFE"]
    assert "cannot supply the full demand" in evidence.scenes[2].text
    assert evidence.scenes[3].nodes == ("A",) and evidence.scenes[3].step == 1


def test_without_results_there_is_no_picture_and_no_good_word() -> None:
    evidence = evidence_for()
    assert evidence.verdict is Verdict.CANNOT_TELL
    assert evidence.solvers == () and evidence.scenes[-1].title == "CANNOT TELL"


def test_the_water_keeps_its_direction_and_a_tiny_flow_is_no_flow() -> None:
    pipe = LinkSeries(flow_m3h=(120.04, -0.04), speed_m_s=(0.4567, 0.0002))
    pump = LinkSeries(flow_m3h=(-0.01, 50.0), speed_m_s=None)
    links = evidence_for(make_result(links={"1": pipe, "P": pump})).solvers[0].links
    assert (links["1"].flow_m3h, links["1"].speed_m_s) == ((120.0, 0.0), (0.457, 0.0))
    assert (links["P"].flow_m3h, links["P"].speed_m_s) == ((0.0, 50.0), None)
    assert "-0.0" not in links["P"].model_dump_json()  # "minus zero" has no direction


pressures = st.tuples(*[st.floats(-400, 120, allow_nan=False)] * 2)


@given(first=pressures, second=pressures)
def test_marks_and_counters_agree_with_the_verdict(
    first: tuple[float, float], second: tuple[float, float]
) -> None:
    results = [make_result(solver=name, pressure_m={"A": values, "B": (50.0, 50.0)})
               for name, values in (("epanet", first), ("wntr", second))]
    evidence = evidence_for(*results)
    marks = [len(n.low_steps) for s in evidence.solvers for n in s.nodes.values()]
    assert (evidence.verdict is Verdict.NOT_SAFE) == (sum(marks) > 0)
    assert sum(marks) == sum(sum(s.low_nodes_by_step) for s in evidence.solvers)
    assert evidence.scenes[-1].title == evidence.verdict


def test_exactly_the_limit_is_not_below() -> None:
    assert steps_below((LIMIT_M, LIMIT_M - 1e-9), LIMIT_M) == (1,)


@pytest.mark.parametrize(
    ("level", "flow", "steps"), [(1.0, 5.0, (0,)), (1.5, 5.0, ()), (1.0, 0.5, ())]
)
def test_impossible_supply(level: float, flow: float, steps: tuple[int, ...]) -> None:
    tank = TankSeries(min_level_m=1.0, level_m=(level,), outflow_m3h=(flow,))
    assert steps_of_impossible_supply(tank) == steps
