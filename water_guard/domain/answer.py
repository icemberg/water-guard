"""The answer for the engineer. Code writes each sentence from the evidence.

No language model writes text here. Thus the answer cannot contain an invented number, the
number of a different pipe, or a comforting sentence that does not agree with the verdict.
"""

from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict

from water_guard.domain.models import Assessment, Finding, Verdict
from water_guard.domain.request import Claim, Request
from water_guard.domain.units import show_limit

_SOLVER_NAMES = {"epanet": "EPANET", "wntr": "WNTR"}

_REPLIES = {
    Claim.ALL_DELIVERED: "You say that all demand is delivered. The usual simulation assumes "
                         "this, also when the pressure is too low. Thus it is not proof.",
    Claim.URGENT: "I understand that this is urgent. The time does not change the result.",
}
MEANING = {
    Verdict.SAFE: "No customer node goes below the limit in the simulation.",
    Verdict.NOT_SAFE: "Customers can have a pressure below the limit.",
    Verdict.CANNOT_TELL: "The evidence is not sufficient. Do not use this as an approval.",
}
_NEXT = {
    Verdict.SAFE: "Before the work, compare the network file with the condition in the field.",
    Verdict.NOT_SAFE: "Do not close on this evidence. Give me a different pipe, "
                      "and I will check it.",
    Verdict.CANNOT_TELL: "Ask a hydraulic engineer to examine this case before you decide.",
}
_ALSO_LOW = ("Some customers are below this limit also when all pipes are open. "
             "Thus the closure is not the only cause.")
_FOOTER = "This is a simulation. The engineer makes the final decision."


class ClosureAnswer(BaseModel):
    model_config = ConfigDict(frozen=True)

    pipes: tuple[str, ...]
    name: str
    verdict: Verdict
    reasons: tuple[str, ...]
    lowest: tuple[tuple[str, str], ...]  # (solver, pressure with its unit)


class Answer(BaseModel):
    """The parts of one answer. The text and the screen both use these same sentences."""

    model_config = ConfigDict(frozen=True)

    network: str
    limit: str
    closures: tuple[ClosureAnswer, ...]
    meaning: str = ""
    replies: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    next: str = ""
    footer: str = _FOOTER

    def text(self) -> str:
        replies = ["", *self.replies] if self.replies else []
        if self.next:  # one closure
            only = self.closures[0]
            lines = [f"{only.verdict}: close {only.name} in {self.network}.", self.meaning,
                     self.limit, *replies, "", "Why:", *(f"- {r}" for r in only.reasons),
                     "", f"Next: {self.next}"]
        else:
            lines = [f"Comparison of {len(self.closures)} closures in {self.network}.",
                     self.limit, *replies, ""]
            for item in self.closures:
                lines += [f"{item.verdict}: close {item.name}.", *(f"- {r}" for r in item.reasons)]
            lines += ["", *self.notes]
        return "\n".join([*lines, "", self.footer])


def write_answer(
    assessments: Sequence[Assessment], request: Request, also_low_when_open: bool = False
) -> str:
    return build_answer(assessments, request, also_low_when_open).text()


def build_answer(
    assessments: Sequence[Assessment], request: Request, also_low_when_open: bool = False
) -> Answer:
    """One closure gets a full explanation. A comparison gets one part for each pipe."""
    first = assessments[0]
    origin = {"question": "from your question", "session": "from your earlier question",
              "default": "the default, because you gave no limit"}[request.limit_source]
    limit = f"Limit: {show_limit(first.limit_m)}, {origin}."
    replies = tuple(r for r in [_REPLIES.get(request.claim)] if r)
    also_low = (_ALSO_LOW,) if also_low_when_open else ()

    if len(assessments) == 1:
        closure = _closure(first)
        closure = closure.model_copy(update={"reasons": (*closure.reasons, *also_low)})
        return Answer(network=first.network, limit=limit, closures=(closure,), replies=replies,
                      meaning=MEANING[first.verdict], next=_NEXT[first.verdict])

    ranked = sorted(assessments, key=_rank)
    none_safe = all(item.verdict is not Verdict.SAFE for item in ranked)
    notes = ("I checked each pipe alone. This is not proof for closing them together.",
             *(("None of these closures is proved safe.",) if none_safe else ()), *also_low)
    return Answer(network=first.network, limit=limit, replies=replies, notes=notes,
                  closures=tuple(_closure(item) for item in ranked))


def _closure(item: Assessment) -> ClosureAnswer:
    return ClosureAnswer(pipes=item.closed_pipes, name=name_pipes(item), verdict=item.verdict,
                         reasons=tuple(explain(item)),
                         lowest=tuple((solver_label(solver), f"{pressure:.2f} m")
                                      for solver, (_, pressure) in item.lowest_m.items()))


def explain(assessment: Assessment) -> list[str]:
    """Each reason for the verdict, with its number, its place and its comparison."""
    by_rule: dict[str, list[Finding]] = {}
    for finding in assessment.findings:
        by_rule.setdefault(finding.rule, []).append(finding)
    low = {f.solver: f.count for f in by_rule.get("low_pressure", [])}

    reasons = []
    for solver, (node, pressure) in assessment.lowest_m.items():
        relation = "below" if pressure < assessment.limit_m else "not below"
        count = f" It has {_count(low[solver], 'customer node')} below the limit." \
            if solver in low else ""
        reasons.append(f"{solver_label(solver)}: the lowest customer pressure is {pressure:.2f} m "
                       f"at node {node}, {relation} the limit.{count}")
    if tanks := by_rule.get("empty_tank_supplies"):
        names = sorted({f.place for f in tanks})
        solvers = _join(sorted({solver_label(f.solver) for f in tanks}))
        reasons.append(f"{solvers} takes water from an empty tank ({_join(names)}). This is "
                       "impossible, so its pressures cannot prove that the closure is safe.")
    for finding in by_rule.get("solvers_disagree", []):
        reasons.append(f"The two solvers differ by up to {finding.value:.2f} m "
                       f"(node {finding.place}).")
    for finding in by_rule.get("solver_failed", []):
        reasons.append(f"{solver_label(finding.solver)} gave no result that we can trust.")
    if assessment.verdict is Verdict.SAFE:
        reasons.append("The two solvers agree, and no empty tank supplies water.")
    return reasons


def name_pipes(assessment: Assessment) -> str:
    names = assessment.closed_pipes
    return f"{'pipe' if len(names) == 1 else 'pipes'} {_join(names)}"


def _rank(assessment: Assessment) -> tuple[int, float]:
    """SAFE first, then the highest pressure margin."""
    order = [Verdict.SAFE, Verdict.CANNOT_TELL, Verdict.NOT_SAFE]
    lowest = min((v for _, v in assessment.lowest_m.values()), default=float("-inf"))
    return order.index(assessment.verdict), -lowest


def solver_label(name: str) -> str:
    return _SOLVER_NAMES.get(name, name)


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def _join(parts: Sequence[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"
