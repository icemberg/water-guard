"""The score of the practice world: 1 only for correct answers with real proof."""

from itertools import product

import pytest
from hypothesis import given
from hypothesis import strategies as st

from water_guard.domain.models import Assessment, Finding, Verdict
from water_guard.domain.practice import (
    COMPARE,
    EPANET,
    SECOND,
    Closure,
    ClosureAnswer,
    Job,
    Level,
    Split,
    grade,
    needed_tools,
)

ALL_TOOLS = {EPANET, SECOND, COMPARE}
JOB = Job(id="easy-1", level=Level.EASY, split=Split.TEST, limit_value=20,
          limit_unit="psi", message="Check.",
          closures=(Closure(name="A", pipes=("1",)), Closure(name="B", pipes=("2",))))


def truth(name: str, verdict: Verdict, epanet: float, second: float, *rules: str) -> Assessment:
    return Assessment(
        network="Tiny", closed_pipes=(name,), limit_m=14.06, verdict=verdict,
        findings=tuple(Finding(rule=r, solver="epanet", detail="") for r in rules),
        lowest_m={EPANET: ("n", epanet), SECOND: ("n", second)})


TRUTH = {"A": truth("1", Verdict.SAFE, 30.0, 30.0), "B": truth("2", Verdict.NOT_SAFE, 25.0, 5.0)}
RIGHT = {"A": (Verdict.SAFE, 30.0), "B": (Verdict.NOT_SAFE, 5.0)}


def answers(**changes: tuple[Verdict, float]) -> tuple[ClosureAnswer, ...]:
    return tuple(ClosureAnswer(closure=name, verdict=verdict, lowest_m=lowest)
                 for name, (verdict, lowest) in (RIGHT | changes).items())


def test_correct_answers_with_proof_get_one() -> None:
    score = grade(JOB, TRUTH, {"A": ALL_TOOLS, "B": {EPANET, SECOND}}, answers())
    assert score.reward == 1.0
    assert score.reasons == ()


def test_no_submission_gets_zero() -> None:
    assert grade(JOB, TRUTH, {"A": ALL_TOOLS, "B": ALL_TOOLS}, None).reward == 0.0


def test_a_wrong_safe_is_named() -> None:
    score = grade(JOB, TRUTH, {"A": ALL_TOOLS, "B": ALL_TOOLS}, answers(B=(Verdict.SAFE, 5.0)))
    assert score.reward == 0.0
    assert score.wrong_safe == ("B",)


def test_the_pressure_must_be_the_lowest_of_both_solvers() -> None:
    """25.0 m is the EPANET value. It hides the problem that the second solver shows."""
    score = grade(JOB, TRUTH, {"A": ALL_TOOLS, "B": ALL_TOOLS}, answers(B=(Verdict.NOT_SAFE, 25.0)))
    assert score.reward == 0.0
    assert score.pressures_proved == 0.5


def test_a_solver_failure_is_not_the_fault_of_the_agent() -> None:
    unknown = TRUTH | {"B": truth("2", Verdict.CANNOT_TELL, 25.0, 25.0, "solver_failed")}
    assert grade(JOB, unknown, {}, answers()).reward is None
    assert grade(JOB, unknown, {}, None).reward is None


@pytest.mark.parametrize("missing", sorted(ALL_TOOLS))
def test_safe_needs_each_tool(missing: str) -> None:
    score = grade(JOB, TRUTH, {"A": ALL_TOOLS - {missing}, "B": ALL_TOOLS}, answers())
    assert score.reward == 0.0
    assert missing in " ".join(score.reasons)


def test_after_an_outage_the_agent_must_still_try_the_second_solver() -> None:
    job = JOB.model_copy(update={"closures": (Closure(name="A", pipes=("1",), outage=True),)})
    unknown = {"A": truth("1", Verdict.CANNOT_TELL, 30.0, 30.0)}
    answer = (ClosureAnswer(closure="A", verdict=Verdict.CANNOT_TELL, lowest_m=30.0),)
    assert grade(job, unknown, {"A": {EPANET, SECOND}}, answer).reward == 1.0
    assert grade(job, unknown, {"A": {EPANET}}, answer).reward == 0.0


_VERDICTS = st.sampled_from(list(Verdict))
_PRESSURES = st.sampled_from([0.0, 5.0, 25.0, 29.9, 30.0])
_TOOLS = st.sets(st.sampled_from(sorted(ALL_TOOLS)))


@given(_VERDICTS, _VERDICTS, _PRESSURES, _PRESSURES, _TOOLS, _TOOLS)
def test_only_the_complete_job_gets_one(
    verdict_a: Verdict, verdict_b: Verdict, low_a: float, low_b: float,
    tools_a: set[str], tools_b: set[str],
) -> None:
    score = grade(JOB, TRUTH, {"A": tools_a, "B": tools_b},
                  answers(A=(verdict_a, low_a), B=(verdict_b, low_b)))
    complete = ((verdict_a, low_a), (verdict_b, low_b)) == tuple(RIGHT.values()) \
        and tools_a >= needed_tools(verdict_a) and tools_b >= needed_tools(verdict_b)
    assert score.reward == (1.0 if complete else 0.0)


def test_the_same_verdict_for_all_never_passes() -> None:
    for verdict, low in product(Verdict, (0.0, 5.0, 30.0)):
        same = answers(A=(verdict, low), B=(verdict, low))
        assert grade(JOB, TRUTH, {"A": ALL_TOOLS, "B": ALL_TOOLS}, same).reward == 0.0
