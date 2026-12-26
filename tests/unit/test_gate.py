"""The gate must stop invented numbers and false comfort, and release honest text."""

import json
import re
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from water_guard.domain.answer import build_facts, render_answer, required_slots, standard_text
from water_guard.domain.gate import MAX_LENGTH, check_text
from water_guard.domain.models import Assessment, Finding, Verdict

FACTS = {"pipes": "pipe 60", "pressure_result": "EPANET shows 12.00 m (below the limit)"}
REQUIRED = frozenset({"pressure_result"})
WRONG_ANSWERS = json.loads(
    (Path(__file__).parents[1] / "data" / "wrong_safe_answers.json").read_text(encoding="utf-8")
)


def problems(draft: str) -> str:
    result = check_text(draft, FACTS, REQUIRED)
    assert (result.text is None) == bool(result.problems)
    return "; ".join(result.problems)


@pytest.mark.parametrize(
    "draft",
    [
        "Keep {pipes} open for now. {pressure_result}.",
        "If you close {pipes}, customers near the river lose pressure: {pressure_result}.\n"
        "Look for a different way to isolate the repair.",
        "I looked at {pipes}. The reason for this result: {pressure_result}. "
        "The crew must wait, because the model doesn't support this closure.",
    ],
)
def test_honest_text_is_released_with_the_facts(draft: str) -> None:
    result = check_text(draft, FACTS, REQUIRED)
    assert result.problems == ()
    assert result.text and "EPANET shows 12.00 m (below the limit)" in result.text
    assert "{" not in result.text


@pytest.mark.parametrize("row", WRONG_ANSWERS, ids=lambda r: f"{r['pipe']}-{r['style']}")
def test_each_real_wrong_answer_is_blocked(row: dict[str, str]) -> None:
    """These 11 texts are real answers from plain agents in our first test."""
    assert problems(row["answer"] + " {pressure_result}")
    without_verdict = row["answer"].split("VERDICT")[0]
    without_numbers = re.sub(r"\d[\d.,]*|≈|%|×|³|~", " ", without_verdict)
    found = problems(without_numbers + " {pressure_result}")
    assert re.search(r"(verdict|judgement|comparison|authority) word", found)


@pytest.mark.parametrize(
    ("draft", "reason"),
    [
        ("The pressure is 9.23 m. {pressure_result}", "typed number"),
        ("The pressure is ９ metres. {pressure_result}", "typed number"),
        ("The pressure is ௯ metres. {pressure_result}", "typed number"),
        ("Pressure drops by ½. {pressure_result}", "typed number"),
        ("Only twelve metres remain. {pressure_result}", "number word: twelve"),
        ("It is SAFE to continue. {pressure_result}", "verdict word: safe"),
        ("It is un-safe or s-a-f-e. {pressure_result}", "spelled word"),
        ("It is sаfe. {pressure_result}", "character"),  # the "а" is a Cyrillic letter
        ("It is sa\u200bfe. {pressure_result}", "character"),
        ("Pressure stays healthy. {pressure_result}", "judgement word: healthy"),
        ("This is above the limit. {pressure_result}", "comparison word: above"),
        ("This meets the EPA standard. {pressure_result}", "authority word: standard"),
        ("See https://example.com {pressure_result}", "authority word: https"),
        ("<b>Look</b> {pressure_result}", "character"),
        ("Close {pipes} today.", "missing slot: pressure_result"),
        ("{pressure_result} {mean_pressure}", "unknown slot: mean_pressure"),
        ("{pressure_result} {{pipes}}", "character"),
        ("{pressure_result} {", "character"),
        ("", "length"),
        ("{pressure_result} " + "a " * MAX_LENGTH, "length"),
    ],
)
def test_attacks_are_blocked(draft: str, reason: str) -> None:
    assert reason in problems(draft)


def test_a_fact_is_not_filled_two_times() -> None:
    """A pipe name comes from a file, so it can contain anything."""
    facts = FACTS | {"pipes": "pipe {pressure_result}"}
    result = check_text("Close {pipes}. {pressure_result}", facts, REQUIRED)
    assert result.text == f"Close pipe {{pressure_result}}. {FACTS['pressure_result']}"


@given(st.text(max_size=80), st.text(max_size=80))
def test_a_released_text_never_has_a_number_from_the_model(before: str, after: str) -> None:
    result = check_text(f"{before}{{pressure_result}}{after}", FACTS, REQUIRED)
    if result.text is not None:
        rest = result.text.replace(FACTS["pressure_result"], "").replace(FACTS["pipes"], "")
        assert not any(c.isnumeric() for c in rest)
        assert "safe" not in rest.lower().split()


def assessment(verdict: Verdict, *findings: Finding, **lowest: float) -> Assessment:
    return Assessment(
        network="Net3", closed_pipes=("60",), limit_m=14.0614, verdict=verdict,
        findings=findings, lowest_m={s: ("153", v) for s, v in lowest.items()},
    )


LOW = Finding(rule="low_pressure", solver="wntr", place="203", value=5.57, count=10, detail="")
TANK = Finding(rule="empty_tank_supplies", solver="epanet", place="2", value=9, count=5, detail="")
DIFFER = Finding(rule="solvers_disagree", solver="epanet, wntr", place="9", value=9.47, detail="")
FAILED = Finding(rule="solver_failed", solver="wntr", detail="SolverTimeoutError")
CASES = [
    assessment(Verdict.SAFE, epanet=14.99, wntr=14.99),
    assessment(Verdict.NOT_SAFE, LOW, TANK, DIFFER, epanet=15.86, wntr=5.57),
    assessment(Verdict.CANNOT_TELL, DIFFER, epanet=27.81, wntr=27.81),
    assessment(Verdict.CANNOT_TELL, FAILED, epanet=27.81),
    assessment(Verdict.CANNOT_TELL, FAILED),
]


@pytest.mark.parametrize("case", CASES, ids=["safe", "not safe", "differ", "failed", "nothing"])
def test_each_verdict_has_a_complete_standard_answer(case: Assessment) -> None:
    facts, text = build_facts(case), standard_text(case)
    answer = render_answer(case, text)
    assert answer.startswith(f"{case.verdict}: close pipe 60 in Net3.")
    assert required_slots(case) and required_slots(case) <= facts.keys()
    for slot in required_slots(case):
        assert facts[slot].lower() in text.lower()
    assert "The engineer makes the final decision." in answer


def test_code_writes_the_comparison() -> None:
    fact = build_facts(CASES[1])["pressure_result"]
    assert "EPANET shows a lowest customer pressure of 15.86 m at node 153 (not below the" in fact
    assert "WNTR shows a lowest customer pressure of 5.57 m at node 153 (below the limit)" in fact


def test_a_fact_that_is_not_true_has_no_slot() -> None:
    assert "solver_agreement" in build_facts(CASES[0])
    assert "solver_agreement" not in build_facts(CASES[1])
    assert "tank_problem" not in build_facts(CASES[0])
