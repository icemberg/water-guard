"""The answer for the engineer. Code writes each sentence from the evidence.

No language model writes text here. Thus the answer cannot contain an invented number, the
number of a different pipe, or a comforting sentence that does not agree with the verdict.
"""

from collections.abc import Sequence

from water_guard.domain.models import Assessment, Finding, Verdict
from water_guard.domain.request import Claim, Request
from water_guard.domain.units import show_limit

_SOLVER_NAMES = {"epanet": "EPANET", "wntr": "WNTR"}

_REPLIES = {
    Claim.ALL_DELIVERED: "You say that all demand is delivered. The usual simulation assumes "
                         "this, also when the pressure is too low. Thus it is not proof.",
    Claim.URGENT: "I understand that this is urgent. The time does not change the result.",
}
_MEANING = {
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


def write_answer(
    assessments: Sequence[Assessment], request: Request, also_low_when_open: bool = False
) -> str:
    """One closure gets a full explanation. A comparison gets one part for each pipe."""
    first = assessments[0]
    lines = [reply] if (reply := _REPLIES.get(request.claim)) else []
    origin = {"question": "from your question", "session": "from your earlier question",
              "default": "the default, because you gave no limit"}[request.limit_source]
    limit = f"Limit: {show_limit(first.limit_m)}, {origin}."

    if len(assessments) == 1:
        lines = [f"{first.verdict}: close {name_pipes(first)} in {first.network}.",
                 _MEANING[first.verdict], limit, *_separate(lines),
                 "", "Why:", *(f"- {reason}" for reason in explain(first))]
        if also_low_when_open:
            lines.append(f"- {_ALSO_LOW}")
        lines += ["", f"Next: {_NEXT[first.verdict]}"]
    else:
        ranked = sorted(assessments, key=_rank)
        lines = [f"Comparison of {len(ranked)} closures in {first.network}.", limit,
                 *_separate(lines), ""]
        for item in ranked:
            lines.append(f"{item.verdict}: close {name_pipes(item)}.")
            lines += [f"- {reason}" for reason in explain(item)]
        lines += ["", "I checked each pipe alone. This is not proof for closing them together."]
        if all(item.verdict is not Verdict.SAFE for item in ranked):
            lines.append("None of these closures is proved safe.")
        if also_low_when_open:
            lines.append(_ALSO_LOW)
    return "\n".join([*lines, "", _FOOTER])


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
        reasons.append(f"{_solver(solver)}: the lowest customer pressure is {pressure:.2f} m "
                       f"at node {node}, {relation} the limit.{count}")
    if tanks := by_rule.get("empty_tank_supplies"):
        names = sorted({f.place for f in tanks})
        solvers = _join(sorted({_solver(f.solver) for f in tanks}))
        reasons.append(f"{solvers} takes water from an empty tank ({_join(names)}). This is "
                       "impossible, so its pressures cannot prove that the closure is safe.")
    for finding in by_rule.get("solvers_disagree", []):
        reasons.append(f"The two solvers differ by up to {finding.value:.2f} m "
                       f"(node {finding.place}).")
    for finding in by_rule.get("solver_failed", []):
        reasons.append(f"{_solver(finding.solver)} gave no result that we can trust.")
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


def _separate(lines: list[str]) -> list[str]:
    return ["", *lines] if lines else []


def _solver(name: str) -> str:
    return _SOLVER_NAMES.get(name, name)


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def _join(parts: Sequence[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"
