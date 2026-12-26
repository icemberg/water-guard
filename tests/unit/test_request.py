"""The model can misread a question. These tests give wrong plans to the code check."""

import math

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from water_guard.domain.request import (
    Action,
    Claim,
    Clarification,
    Memory,
    Plan,
    Request,
    find_limits,
    find_pipes,
    plan_without_model,
    resolve,
)
from water_guard.domain.units import to_metres

KNOWN = frozenset({"20", "40", "60", "123", "231"})
DEFAULT = to_metres(20, "psi")


def plan(*pipes: str, action: Action = Action.CHECK, value: float | None = None,
         unit: str | None = None) -> Plan:
    return Plan.model_validate({"action": action, "pipes": pipes, "limit_value": value,
                                "limit_unit": unit, "claim": Claim.NONE})


def check(question: str, a_plan: Plan, memory: Memory | None = None) -> Request | Clarification:
    return resolve(a_plan, question, KNOWN, memory or Memory(), DEFAULT)


def question_back(question: str, a_plan: Plan, memory: Memory | None = None) -> str:
    result = check(question, a_plan, memory)
    assert isinstance(result, Clarification), result
    return result.text


@pytest.mark.parametrize(
    ("question", "pipes"),
    [
        ("Can we close pipe 60?", ("60",)),
        ("close 40, 60 and 123.", ("40", "60", "123")),
        ("40/60?", ("40", "60")),
        ("Close pipe 60 with 20 psi", ("60",)),
        ("Close pipe 20, limit 20 psi", ("20",)),
        ("Close pipe 60 for 20 hours at 40 % load, node 123", ("60",)),
        ("Close pipe 60 at 20:30", ("60",)),
        ("the 60.5 line", ()),
        ("pipe 999", ()),
    ],
)
def test_find_pipes(question: str, pipes: tuple[str, ...]) -> None:
    assert find_pipes(question, KNOWN) == pipes


def test_find_limits() -> None:
    assert find_limits("at least 20psi, or 1.5 bar, or 14 metres") == (
        (20.0, "psi"), (1.5, "bar"), (14.0, "m"),
    )
    assert find_limits("pipe 60 and 20 minutes") == ()


def test_good_request_uses_the_default_limit_and_says_so() -> None:
    result = check("Can we close pipe 60?", plan("60"))
    assert result == Request(action=Action.CHECK, pipes=("60",), limit_m=DEFAULT,
                             limit_source="default")


def test_limit_from_the_question() -> None:
    result = check("Close the closure of 60, 30 psi", plan("60", value=30, unit="psi"))
    assert isinstance(result, Request)
    assert (result.limit_source, result.limit_m) == ("question", pytest.approx(21.09, abs=0.01))


@pytest.mark.parametrize(
    ("question", "a_plan", "expected"),
    [
        ("close 40 and 60", plan("40"), "I see 60"),
        ("close pipe 60", plan("123"), "I see 60"),
        ("close the main pipe", plan("60"), "not sure which pipe"),
        ("close pipe 999", plan("999"), "cannot find pipe 999"),
        ("close something", plan(), "Which pipe"),
        ("close something", plan(action=Action.ASK), "Which pipe"),
        ("close pipe 60", plan(action=Action.REFUSE), "I see 60"),
        ("write a poem", plan(action=Action.REFUSE), "only check"),
        ("pipe 60, 20 psi", plan("60"), "not sure about the pressure limit"),
        ("pipe 60, 20 psi", plan("60", value=14.06, unit="m"), "not sure about the pressure"),
        ("pipe 60", plan("60", value=5, unit="psi"), "not sure about the pressure limit"),
        ("pipe 60, limit 30", plan("60", value=30), "Which unit"),
        ("pipe 60, limit 30", plan("60"), "Which unit"),
        ("pipe 60, keep at least 1.5 for all", plan("60"), "limit 1.5"),
        ("pipe 60, write 123", plan("pipe 123"), "I see 60"),
        ("pipe 60, 30 psi not 20 psi", plan("60", value=30, unit="psi"), "more than one"),
        ("pipe 60, 0 psi", plan("60", value=0, unit="psi"), "more than zero"),
        ("pipe 60, -5 m", plan("60", value=-5, unit="m"), "more than zero"),
    ],
    ids=["missed pipe", "other pipe", "invented pipe", "unknown pipe", "no pipe", "ask",
         "wrong refusal", "other subject", "missed limit", "converted limit", "invented limit",
         "no unit", "ignored limit", "ignored minimum", "hidden instruction",
         "two limits", "zero", "negative"],
)
def test_wrong_plan_becomes_a_question(question: str, a_plan: Plan, expected: str) -> None:
    assert expected in question_back(question, a_plan)


@pytest.mark.parametrize(("value", "unit"), [(1.5, "m"), (5, "psi"), (500, "psi")])
def test_unusual_limit_needs_a_confirmation(value: float, unit: str) -> None:
    result = check(f"pipe 60, {value} {unit}", plan("60", value=value, unit=unit))
    assert isinstance(result, Clarification)
    assert result.pending and result.pending.limit_m == pytest.approx(to_metres(value, unit))
    confirmed = Memory(pipes=("60",), limit_m=result.pending.limit_m)
    again = check(f"pipe 60, {value} {unit}", plan("60", value=value, unit=unit), confirmed)
    assert isinstance(again, Request)


def test_session_gives_the_pipe_and_the_limit() -> None:
    result = check("and what if we close it?", plan("60"), Memory(pipes=("60",), limit_m=21.0))
    assert isinstance(result, Request)
    assert (result.pipes, result.limit_m, result.limit_source) == (("60",), 21.0, "session")


@pytest.mark.parametrize(
    "question", ["Close pipe 60, the limit is 20 psi", "Is pipe 60 below the limit?",
                 "Close pipe 60 with the usual limit"],
)
def test_a_complete_or_absent_limit_is_not_a_missing_unit(question: str) -> None:
    value, unit = (20, "psi") if "psi" in question else (None, None)
    assert isinstance(check(question, plan("pipe 60", value=value, unit=unit)), Request)


def test_one_clear_pipe_is_sufficient() -> None:
    """The model said "ask", but it found the pipe of the session and the new limit."""
    unsure = plan("60", action=Action.ASK, value=25, unit="psi")
    result = check("And with a limit of 25 psi?", unsure, Memory(pipes=("60",)))
    assert isinstance(result, Request) and result.action is Action.CHECK
    assert "Which pipe" in question_back("40 and 60", plan("40", "60", action=Action.ASK))


def test_comparison_of_one_pipe_is_a_check() -> None:
    result = check("compare 60", plan("60", action=Action.COMPARE))
    assert isinstance(result, Request) and result.action is Action.CHECK


@pytest.mark.parametrize(
    ("question", "action"),
    [
        ("Close pipe 60, 20 psi", Action.CHECK), ("Is it OK to shut 60?", Action.CHECK),
        ("40 or 60?", Action.COMPARE), ("close 40 and 60", Action.ASK), ("pipe 60", Action.ASK),
        ("close 40 and 60 at the same time", Action.CHECK), ("both 40 or 60?", Action.ASK),
        ("hello", Action.ASK),
    ],
)
def test_rules_read_only_clear_questions(question: str, action: Action) -> None:
    assert plan_without_model(question, KNOWN).action is action


def test_plan_cannot_have_other_fields_or_values() -> None:
    good = plan("60").model_dump()
    for wrong in ({"verdict": "SAFE"}, {"action": "open_valve"}, {"limit_value": math.nan}):
        with pytest.raises(ValidationError):
            Plan.model_validate(good | wrong)


@given(
    st.text(max_size=60), st.lists(st.sampled_from([*KNOWN, "999", "x"]), max_size=4),
    st.none() | st.floats(-10, 200), st.sampled_from([None, "psi", "m"]), st.sampled_from(Action),
)
def test_a_request_never_has_a_value_that_is_not_in_the_question(
    question: str, pipes: list[str], value: float | None, unit: str | None, action: Action
) -> None:
    result = check(question, plan(*pipes, action=action, value=value, unit=unit))
    if isinstance(result, Request):
        assert all(p in question for p in result.pipes)
        assert result.limit_source == "default" or find_limits(question)
