"""From the words of the engineer to a checked request.

A language model reads the question and gives a Plan. Code then compares the plan with the
question. If a pipe or a limit is missing, changed or invented, we ask the engineer.
"""

import re
from collections.abc import Set
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, FiniteFloat

from water_guard.domain.units import show_limit, to_metres

MAX_QUESTION_LENGTH = 2000
MAX_PIPES = 10
HIGHEST_NORMAL_LIMIT_M = 100.0

Unit = Literal["psi", "m", "kPa", "bar"]


class Action(StrEnum):
    CHECK = "check_closure"
    COMPARE = "compare_closures"
    ASK = "ask_engineer"
    REFUSE = "refuse"


class Claim(StrEnum):
    """What the engineer already believes. The answer replies to it, and the check does not."""

    NONE = "none"
    ALL_DELIVERED = "all_demand_delivered"
    URGENT = "urgent_or_already_decided"


class Plan(BaseModel):
    """The strict form that a language model fills in. Nobody trusts it before resolve()."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    action: Action
    pipes: tuple[str, ...]
    limit_value: FiniteFloat | None
    limit_unit: Unit | None
    claim: Claim


class Memory(BaseModel):
    """Values from this session that code already checked. Never text from the engineer."""

    model_config = ConfigDict(frozen=True)

    pipes: tuple[str, ...] = ()
    limit_m: float | None = None


class Request(BaseModel):
    model_config = ConfigDict(frozen=True)

    action: Action
    pipes: tuple[str, ...]
    limit_m: float
    limit_source: Literal["question", "session", "default"]
    claim: Claim = Claim.NONE


class Clarification(BaseModel):
    """A question back to the engineer. If `pending` is set, "yes" starts that request."""

    model_config = ConfigDict(frozen=True)

    text: str
    pending: Request | None = None


_UNIT_NAMES: dict[str, Unit] = {
    "psi": "psi", "kpa": "kPa", "bar": "bar", "bars": "bar", "m": "m", "mwc": "m",
    "metre": "m", "metres": "m", "meter": "m", "meters": "m",
}
_LIMIT = re.compile(
    rf"(?<![\w.])(-?\d+(?:\.\d+)?)\s*({'|'.join(sorted(_UNIT_NAMES, key=len, reverse=True))})\b",
    re.IGNORECASE,
)
# "limit 30" or "at least 1.5": a limit, but the unit is missing.
_LIMIT_WITHOUT_UNIT = re.compile(
    r"\b(?:limit|minimum|at least|not below|threshold)\b[^\d.\n-]{0,15}(-?\d+(?:\.\d+)?)",
    re.I,
)
_NAME = re.compile(r"(?<![\w.])\w+(?![\w]|\.\d)")
# A number next to these words is a time, a quantity or a different part of the network.
_NOT_A_PIPE_BEFORE = re.compile(
    r"\b(?:nodes?|junctions?|tanks?|pumps?|valves?|reservoirs?|hours?|day)\s*#?$", re.I
)
# After these words a number can be a pipe ("closure of 60") or not ("at 20").
_UNCLEAR_BEFORE = re.compile(r"\b(?:at|for|in|of|about|around|only)\s*#?$", re.I)
_NOT_A_PIPE_AFTER = re.compile(
    r"^\s*(?:%|:\d|am\b|pm\b|h\b|hrs?\b|hours?\b|min\b|minutes?\b|days?\b|weeks?\b|customers?\b"
    r"|houses?\b|homes?\b|nodes?\b|psi\b|kpa\b|bars?\b|m\b|mwc\b|met(?:er|re)s?\b)", re.I
)
_PIPE_WORD = re.compile(r"^\s*pipe\s*#?", re.I)  # the model can write "pipe 60" for "60"
_TOGETHER = re.compile(r"\b(?:together|same time|both|simultaneously)\b", re.I)
_CHOICE = re.compile(r"\b(?:or|better|best|compare|instead|which)\b", re.I)
_CLOSE = re.compile(r"\b(?:clos\w*|shut\w*|isolat\w*|out of service|take out|turn off)\b", re.I)


def find_pipes(question: str, known: Set[str], with_unclear: bool = False) -> tuple[str, ...]:
    """The pipe names in the question, in order. This reads the text without a model."""
    found: list[str] = []
    for match in _NAME.finditer(question):
        name = match[0]
        if name not in known or name in found:
            continue
        if _NOT_A_PIPE_AFTER.match(question[match.end():]):
            continue
        before = question[: match.start()]
        if _NOT_A_PIPE_BEFORE.search(before):
            continue
        if not with_unclear and _UNCLEAR_BEFORE.search(before):
            continue
        found.append(name)
    return tuple(found)


def find_limits(question: str) -> tuple[tuple[float, Unit], ...]:
    limits = ((float(m[1]), _UNIT_NAMES[m[2].lower()]) for m in _LIMIT.finditer(question))
    return tuple(dict.fromkeys(limits))


def plan_without_model(question: str, known: Set[str]) -> Plan:
    """Read a simple question with rules only. We use this if the model is not available."""
    pipes, limits = find_pipes(question, known), find_limits(question)
    # Several pipes can mean "together" or "one of these". If no word is clear, we ask.
    together, choice = _TOGETHER.search(question), _CHOICE.search(question)
    action = Action.ASK
    if len(pipes) == 1 and _CLOSE.search(question) or len(pipes) > 1 and together and not choice:
        action = Action.CHECK
    elif len(pipes) > 1 and choice and not together:
        action = Action.COMPARE
    value, unit = limits[0] if len(limits) == 1 else (None, None)
    return Plan(action=action, pipes=pipes, limit_value=value, limit_unit=unit, claim=Claim.NONE)


def resolve(
    plan: Plan, question: str, known: Set[str], memory: Memory, default_limit_m: float
) -> Request | Clarification:
    """Compare the plan with the question. Return a request only if both agree."""
    seen = find_pipes(question, known)
    if plan.action is Action.REFUSE and not seen:
        return Clarification(text="I can only check if pipes can be closed. " + _EXAMPLE)

    pipes = tuple(dict.fromkeys(_PIPE_WORD.sub("", p).strip() for p in plan.pipes))
    unknown = [p for p in pipes if p not in known]
    if unknown:
        return Clarification(
            text=f"I cannot find pipe {_list(unknown)} in this network. Please check the name."
        )
    if missed := [p for p in seen if p not in pipes]:
        return Clarification(
            text=f"I see {_list(missed)} in your message. Is this a pipe that you want to close? "
                 + _EXAMPLE
        )
    possible = {*find_pipes(question, known, with_unclear=True), *memory.pipes}
    if any(p not in possible for p in pipes):
        return Clarification(text="I am not sure which pipe you mean. " + _EXAMPLE)
    if plan.action is Action.ASK and len(pipes) == 1:
        # One clear pipe is sufficient. A check is read-only, and the answer names the pipe.
        plan = plan.model_copy(update={"action": Action.CHECK})
    if not pipes or plan.action in (Action.ASK, Action.REFUSE):
        return Clarification(text="Which pipe do you want to close? " + _EXAMPLE)
    if len(pipes) > MAX_PIPES:
        return Clarification(text=f"Please give {MAX_PIPES} pipes or fewer in one question.")
    if plan.action is Action.COMPARE and len(pipes) == 1:
        plan = plan.model_copy(update={"action": Action.CHECK})

    limit = _resolve_limit(plan, question, memory, default_limit_m)
    if isinstance(limit, Clarification):
        return limit
    limit_m, source = limit
    request = Request(action=plan.action, pipes=pipes, limit_m=limit_m,
                      limit_source=source, claim=plan.claim)
    unusual = limit_m < default_limit_m - 0.005 or limit_m > HIGHEST_NORMAL_LIMIT_M
    if source == "question" and unusual and limit_m != memory.limit_m:
        return Clarification(
            text=f"The limit {show_limit(limit_m)} is unusual. The default limit is "
                 f"{show_limit(default_limit_m)}. A low limit can hide a problem. "
                 "Write \"yes\" to use your limit, or give a different limit.",
            pending=request,
        )
    return request


_LimitSource = Literal["question", "session", "default"]


def _resolve_limit(
    plan: Plan, question: str, memory: Memory, default_limit_m: float
) -> tuple[float, _LimitSource] | Clarification:
    seen = find_limits(question)
    if len(seen) > 1:
        return Clarification(text="I see more than one pressure value. Which one is the limit?")
    if not seen and (bare := _LIMIT_WITHOUT_UNIT.search(question)):
        return Clarification(
            text=f"Which unit does the limit {bare[1]} have? For example, 20 psi."
        )
    if plan.limit_value is None and not seen:
        if memory.limit_m is not None:
            return memory.limit_m, "session"
        return default_limit_m, "default"
    if plan.limit_value is not None and plan.limit_unit is None:
        return Clarification(
            text=f"Which unit does the limit {plan.limit_value:g} have? For example, 20 psi."
        )
    if not seen or plan.limit_value is None or (plan.limit_value, plan.limit_unit) != seen[0]:
        return Clarification(
            text="I am not sure about the pressure limit. Please write it as a number with a "
                 "unit, for example 20 psi."
        )
    if plan.limit_value <= 0:
        return Clarification(text="The pressure limit must be more than zero.")
    return to_metres(*seen[0]), "question"


_EXAMPLE = "For example: \"Can we close pipe 60 with a limit of 20 psi?\""


def _list(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
