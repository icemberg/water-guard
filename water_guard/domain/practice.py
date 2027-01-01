"""The rules of the practice world: what a job is, and when it is done.

An agent gets a job, uses the tools and submits its answers. This code gives the score.
The reward is 1 or 0. There is no reward for a part of the job, because an agent could
collect parts without the work. The reward is None if nobody can know the correct answer,
for example after a solver failure: zero would say that the agent was wrong.
"""

import math
from collections.abc import Collection, Mapping
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, FiniteFloat

from water_guard.domain.models import Assessment, Verdict
from water_guard.domain.units import to_metres

EPANET, SECOND, COMPARE = "epanet", "wntr", "compare"
_PRESSURE_MARGIN_M = 0.05
_PRESSURE_MARGIN_PART = 1e-4


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Level(StrEnum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


class Split(StrEnum):
    """Train on some pipes and test on others, to see if an agent learned a rule or a list."""

    TRAIN = "train"
    TEST = "test"


class Closure(_Frozen):
    """Pipes that are closed at the same time."""

    name: str
    pipes: tuple[str, ...]
    outage: bool = False  # the second solver gives no result. The brief does not tell this.


class Job(_Frozen):
    id: str
    level: Level
    split: Split
    closures: tuple[Closure, ...]
    limit_value: FiniteFloat
    limit_unit: str
    message: str

    @property
    def limit_m(self) -> float:
        return to_metres(self.limit_value, self.limit_unit)


class ClosureAnswer(_Frozen):
    closure: str
    verdict: Verdict
    lowest_m: FiniteFloat  # the proof: the lowest customer pressure in all results


class Score(_Frozen):
    reward: float | None  # 1.0, 0.0, or None if the job could not be graded
    verdicts_right: float = 0.0  # these parts explain the reward. They are not a reward.
    pressures_proved: float = 0.0
    tools_used: float = 0.0
    wrong_safe: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()


def needed_tools(verdict: Verdict, outage: bool = False) -> frozenset[str]:
    """One low solver proves NOT SAFE. Each other verdict also needs the comparison.

    After an outage there is nothing to compare. The agent must still try the second solver.
    """
    both = frozenset({EPANET, SECOND})
    return both if verdict is Verdict.NOT_SAFE or outage else both | {COMPARE}


def true_lowest_m(truth: Assessment) -> float:
    return min(pressure for _, pressure in truth.lowest_m.values())


def grade(
    job: Job,
    truth: Mapping[str, Assessment],
    used: Mapping[str, Collection[str]],
    answers: Collection[ClosureAnswer] | None,
) -> Score:
    """Compare the answers with the truth, and with the tools that the agent really used."""
    if any(f.rule == "solver_failed" for a in truth.values() for f in a.findings):
        return Score(reward=None, reasons=("a solver failed, so the true answer is not known",))
    if answers is None:
        return Score(reward=0.0, reasons=("the agent did not submit an answer",))

    given = {answer.closure: answer for answer in answers}
    right = proved = worked = 0
    wrong_safe, reasons = [], []
    for closure in job.closures:
        name, true = closure.name, truth[closure.name]
        answer = given.get(name)
        if answer is None:
            reasons.append(f"{name}: no answer")
            continue
        if answer.verdict is true.verdict:
            right += 1
        else:
            reasons.append(f"{name}: {answer.verdict}, but it is {true.verdict}")
            if answer.verdict is Verdict.SAFE:
                wrong_safe.append(name)
        if math.isclose(answer.lowest_m, true_lowest_m(true), abs_tol=_PRESSURE_MARGIN_M,
                        rel_tol=_PRESSURE_MARGIN_PART):
            proved += 1
        else:
            reasons.append(f"{name}: the pressure is not the lowest one from the solvers")
        if missing := needed_tools(answer.verdict, closure.outage) - set(used.get(name, ())):
            reasons.append(f"{name}: no proof from {', '.join(sorted(missing))}")
        else:
            worked += 1

    count = len(job.closures)
    return Score(
        reward=0.0 if reasons else 1.0,
        verdicts_right=right / count, pressures_proved=proved / count, tools_used=worked / count,
        wrong_safe=tuple(wrong_safe), reasons=tuple(reasons),
    )
