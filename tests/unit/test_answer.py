import re

import pytest

from water_guard.domain.answer import explain, write_answer
from water_guard.domain.models import Assessment, Finding, Verdict
from water_guard.domain.request import Action, Claim, Request


def make(verdict: Verdict, *findings: Finding, pipe: str = "60", **lowest: float) -> Assessment:
    return Assessment(
        network="Net3", closed_pipes=(pipe,), limit_m=14.0614, verdict=verdict,
        findings=findings, lowest_m={s: ("153", v) for s, v in lowest.items()},
    )


def request(claim: Claim = Claim.NONE, action: Action = Action.CHECK) -> Request:
    return Request(action=action, pipes=("60",), limit_m=14.0614, limit_source="default",
                   claim=claim)


LOW = Finding(rule="low_pressure", solver="wntr", place="203", value=5.57, count=10, detail="")
TANK = Finding(rule="empty_tank_supplies", solver="epanet", place="2", value=9, count=5, detail="")
DIFFER = Finding(rule="solvers_disagree", solver="epanet, wntr", place="9", value=9.47, detail="")
FAILED = Finding(rule="solver_failed", solver="wntr", detail="SolverTimeoutError")
SAFE = make(Verdict.SAFE, epanet=14.99, wntr=14.99)
NOT_SAFE = make(Verdict.NOT_SAFE, LOW, TANK, DIFFER, epanet=15.86, wntr=5.57)
DISAGREE = make(Verdict.CANNOT_TELL, DIFFER, epanet=27.81, wntr=27.81)
NOTHING = make(Verdict.CANNOT_TELL, FAILED)


@pytest.mark.parametrize("item", [SAFE, NOT_SAFE, DISAGREE, NOTHING])
def test_the_verdict_is_first_and_has_a_reason(item: Assessment) -> None:
    text = write_answer([item], request())
    assert text.startswith(f"{item.verdict}: close pipe 60 in Net3.")
    assert explain(item) and all(reason in text for reason in explain(item))
    assert "the default, because you gave no limit" in text
    assert text.endswith("The engineer makes the final decision.")


def test_only_a_safe_verdict_has_comforting_words() -> None:
    comfort = re.compile(r"solvers agree|goes below the limit in the simulation|^SAFE", re.M)
    assert comfort.search(write_answer([SAFE], request()))
    for item in (NOT_SAFE, DISAGREE, NOTHING):
        assert not comfort.search(write_answer([item], request()))


def test_each_reason_is_written() -> None:
    assert explain(NOT_SAFE) == [
        "EPANET: the lowest customer pressure is 15.86 m at node 153, not below the limit.",
        "WNTR: the lowest customer pressure is 5.57 m at node 153, below the limit. "
        "It has 10 customer nodes below the limit.",
        "EPANET takes water from an empty tank (2). This is impossible, so its pressures cannot "
        "prove that the closure is safe.",
        "The two solvers differ by up to 9.47 m (node 9).",
    ]


def test_reply_to_a_wrong_belief_does_not_change_the_verdict() -> None:
    normal = write_answer([NOT_SAFE], request())
    delivered = write_answer([NOT_SAFE], request(Claim.ALL_DELIVERED))
    assert "it is not proof" in delivered and "it is not proof" not in normal
    assert delivered.splitlines()[0] == normal.splitlines()[0]


def test_comparison_puts_the_best_closure_first_and_warns() -> None:
    better = make(Verdict.SAFE, pipe="40", epanet=27.48, wntr=27.48)
    text = write_answer([NOT_SAFE, DISAGREE, SAFE, better], request(action=Action.COMPARE))
    verdicts = re.findall(r"^(SAFE|NOT SAFE|CANNOT TELL): close pipe (\d+)", text, re.M)
    assert verdicts == [("SAFE", "40"), ("SAFE", "60"), ("CANNOT TELL", "60"), ("NOT SAFE", "60")]
    assert "not proof for closing them together" in text
    assert "None of these" in write_answer([NOT_SAFE, DISAGREE], request(action=Action.COMPARE))


def test_low_pressure_with_open_pipes_is_explained() -> None:
    assert "also when all pipes are open" in write_answer([NOT_SAFE], request(), True)
