"""The words and numbers that code gives to the answer.

Each fact is a full statement with its number, its place and its comparison. A language
model can only select where a fact goes. Thus it cannot show the number of the wrong pipe
or write "above the limit" for a pressure that is below it.
"""

from collections.abc import Sequence

from water_guard.domain.models import Assessment, Finding, Verdict
from water_guard.domain.units import show_limit

_SOLVER_NAMES = {"epanet": "EPANET", "wntr": "WNTR"}


def build_facts(assessment: Assessment) -> dict[str, str]:
    """The slots that a text about this closure can use. A fact that is not true has no slot."""
    facts = {
        "pipes": _pipes(assessment),
        "network": assessment.network,
        "limit": show_limit(assessment.limit_m),
    }
    if assessment.lowest_m:
        facts["pressure_result"] = _join([
            f"{_solver(solver)} shows a lowest customer pressure of {pressure:.2f} m at node {node}"
            f" ({'below' if pressure < assessment.limit_m else 'not below'} the limit)"
            for solver, (node, pressure) in assessment.lowest_m.items()
        ])

    by_rule: dict[str, list[Finding]] = {}
    for finding in assessment.findings:
        by_rule.setdefault(finding.rule, []).append(finding)

    if low := by_rule.get("low_pressure"):
        facts["low_nodes"] = _join([
            f"{_solver(f.solver)} shows {_count(f.count, 'customer node')} below the limit"
            for f in low
        ])
    if tanks := by_rule.get("empty_tank_supplies"):
        solvers = _join(sorted({_solver(f.solver) for f in tanks}))
        names = _join(sorted({f.place for f in tanks}))
        facts["tank_problem"] = (
            f"in the {solvers} result, water continues to come from an empty tank "
            f"(tank {names}), which is impossible"
        )
    if differ := by_rule.get("solvers_disagree"):
        worst = differ[0]
        facts["solver_difference"] = (
            f"the two solvers differ by up to {worst.value:.2f} m (node {worst.place})"
        )
    if failed := by_rule.get("solver_failed"):
        names = _join([_solver(f.solver) for f in failed])
        facts["solver_failure"] = f"{names} gave no result that we can trust"
    if assessment.verdict is Verdict.SAFE:
        facts["solver_agreement"] = "the two solvers agree"
    return facts


def required_slots(assessment: Assessment) -> frozenset[str]:
    """The facts that a text must not hide: the reason for the verdict."""
    facts = build_facts(assessment)
    if assessment.verdict is Verdict.CANNOT_TELL:
        reasons = {"tank_problem", "solver_difference", "solver_failure"}
    else:
        reasons = {"pressure_result"}
    return frozenset(reasons & facts.keys())


def standard_text(assessment: Assessment) -> str:
    """The explanation without a language model. It is always available."""
    facts = build_facts(assessment)
    order = ("pressure_result", "low_nodes", "tank_problem", "solver_difference",
             "solver_failure", "solver_agreement")
    return " ".join(_sentence(facts[name]) for name in order if name in facts)


def render_answer(assessment: Assessment, explanation: str) -> str:
    """The full answer. Code writes the verdict first, before all other text."""
    meaning = {
        Verdict.SAFE: "No customer node goes below the limit in the simulation.",
        Verdict.NOT_SAFE: "Customers can have a pressure below the limit.",
        Verdict.CANNOT_TELL: "The evidence is not sufficient. Do not use this as an approval.",
    }[assessment.verdict]
    return "\n".join([
        f"{assessment.verdict}: close {_pipes(assessment)} in {assessment.network}.",
        f"{meaning} Limit: {show_limit(assessment.limit_m)}.",
        "",
        explanation,
        "",
        "This is a simulation. The engineer makes the final decision.",
    ])


def _pipes(assessment: Assessment) -> str:
    names = assessment.closed_pipes
    return f"{'pipe' if len(names) == 1 else 'pipes'} {_join(names)}"


def _solver(name: str) -> str:
    return _SOLVER_NAMES.get(name, name)


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def _join(parts: Sequence[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def _sentence(text: str) -> str:
    return f"{text[0].upper()}{text[1:]}."
