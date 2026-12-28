"""The data behind one verdict, ready to draw.

The screen draws this and decides nothing. Each "below the limit" mark and each sentence comes
from here, and it uses the same rules as the checker.
"""

from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict

from water_guard.domain.answer import MEANING, explain, name_pipes, solver_label
from water_guard.domain.checker import steps_below, steps_of_impossible_supply
from water_guard.domain.models import Assessment, LinkSeries, SolverResult, Verdict
from water_guard.domain.units import show_limit

_SECONDS_PER_HOUR = 3600
_WIDE_FOCUS = 8  # with more low nodes than this, show the full network


class _Data(BaseModel):
    model_config = ConfigDict(frozen=True)


class NodeEvidence(_Data):
    pressure_m: tuple[float, ...]
    low_steps: tuple[int, ...]
    lowest_step: int


class TankEvidence(_Data):
    level_m: tuple[float, ...]
    outflow_m3h: tuple[float, ...]
    impossible_steps: tuple[int, ...]


class LinkEvidence(_Data):
    """The water in one link. A flow of 0.0 m³/h after rounding is shown as no flow at all."""

    flow_m3h: tuple[float, ...]  # positive: from the start of the link to its end
    speed_m_s: tuple[float, ...] | None


class SolverEvidence(_Data):
    name: str
    label: str
    nodes: dict[str, NodeEvidence]
    tanks: dict[str, TankEvidence]
    links: dict[str, LinkEvidence]
    lowest_by_step_m: tuple[float, ...]
    low_nodes_by_step: tuple[int, ...]


class Scene(_Data):
    """One step of the explanation: what to show, at which hour, and one or two sentences."""

    title: str
    text: str
    solver: str = ""  # empty: keep the solver that is on the screen
    step: int = 0
    nodes: tuple[str, ...] = ()
    tanks: tuple[str, ...] = ()
    wide: bool = True


class Evidence(_Data):
    network: str
    pipes: tuple[str, ...]
    name: str
    verdict: Verdict
    limit_m: float
    limit: str
    hours: tuple[float, ...]
    solvers: tuple[SolverEvidence, ...]
    reasons: tuple[str, ...]
    scenes: tuple[Scene, ...]


def build_evidence(assessment: Assessment, results: Sequence[SolverResult]) -> Evidence:
    is_closed = bool(assessment.closed_pipes)
    return Evidence(
        network=assessment.network,
        pipes=assessment.closed_pipes,
        name=name_pipes(assessment) if is_closed else "all pipes open",
        verdict=assessment.verdict,
        limit_m=assessment.limit_m,
        limit=show_limit(assessment.limit_m),
        hours=tuple(t / _SECONDS_PER_HOUR for t in results[0].times_s) if results else (),
        solvers=tuple(_solver_evidence(r, assessment.limit_m) for r in results),
        reasons=tuple(explain(assessment)),
        scenes=_scenes(assessment, results) if is_closed else (),
    )


def _solver_evidence(result: SolverResult, limit_m: float) -> SolverEvidence:
    nodes = {
        node: NodeEvidence(pressure_m=_rounded(values), low_steps=steps_below(values, limit_m),
                           lowest_step=values.index(min(values)))
        for node, values in result.pressure_m.items()
    }
    low_nodes = [0] * len(result.times_s)
    for item in nodes.values():
        for step in item.low_steps:
            low_nodes[step] += 1
    return SolverEvidence(
        name=result.solver, label=solver_label(result.solver), nodes=nodes,
        tanks={
            name: TankEvidence(level_m=_rounded(tank.level_m),
                               outflow_m3h=_rounded(tank.outflow_m3h),
                               impossible_steps=steps_of_impossible_supply(tank))
            for name, tank in result.tanks.items()
        },
        links={name: _link_evidence(link) for name, link in result.links.items()},
        lowest_by_step_m=_rounded([min(v) for v in zip(*result.pressure_m.values(), strict=True)]),
        low_nodes_by_step=tuple(low_nodes),
    )


def _link_evidence(link: LinkSeries) -> LinkEvidence:
    flow = tuple(round(v, 1) + 0.0 for v in link.flow_m3h)  # + 0.0 changes -0.0 to 0.0
    if link.speed_m_s is None:
        return LinkEvidence(flow_m3h=flow, speed_m_s=None)
    speed = tuple(round(v, 3) if f else 0.0 for v, f in zip(link.speed_m_s, flow, strict=True))
    return LinkEvidence(flow_m3h=flow, speed_m_s=speed)


def _scenes(assessment: Assessment, results: Sequence[SolverResult]) -> tuple[Scene, ...]:
    name = name_pipes(assessment)
    verb = "is" if len(assessment.closed_pipes) == 1 else "are"
    hours = f"{results[0].times_s[-1] / _SECONDS_PER_HOUR:g} hours" if results else "period"
    scenes = [Scene(title="Closure", text=f"{name.capitalize()} {verb} closed for all {hours}. "
                                          "Now the simulation runs.")]
    for result in results:
        scenes.append(_pressure_scene(result, assessment.limit_m))
        if scene := _tank_scene(result):
            scenes.append(scene)
    for finding in assessment.findings:
        if finding.rule == "solvers_disagree":
            scenes.append(_difference_scene(results[0], results[1], finding.place))
        if finding.rule == "solver_failed":
            scenes.append(Scene(title="No result", text=f"{solver_label(finding.solver)} gave no "
                                                        "result that we can trust."))
    last = scenes[-1]
    scenes.append(Scene(title=assessment.verdict, text=MEANING[assessment.verdict],
                        solver=last.solver, step=last.step))
    return tuple(scenes)


def _pressure_scene(result: SolverResult, limit_m: float) -> Scene:
    node, value = result.lowest_pressure()
    step = result.pressure_m[node].index(value)
    label, hour = solver_label(result.solver), _hour(result, step)
    low = [n for n, values in result.pressure_m.items() if steps_below(values, limit_m)]
    if not low:
        text = (f"{label}: the lowest customer pressure is {value:.2f} m, at node {node} at hour "
                f"{hour}. This is not below the limit of {limit_m:.2f} m.")
        return Scene(title=f"{label}: no low pressure", text=text, solver=result.solver, step=step,
                     nodes=(node,), wide=False)
    who = "1 customer node goes" if len(low) == 1 else f"{len(low)} customer nodes go"
    text = (f"{label}: {who} below the limit of {limit_m:.2f} m. The lowest pressure is "
            f"{value:.2f} m, at node {node} at hour {hour}.")
    if value < 0:
        text += " A negative pressure shows that the network cannot supply the full demand."
    return Scene(title=f"{label}: low pressure", text=text, solver=result.solver, step=step,
                 nodes=(node,), wide=len(low) > _WIDE_FOCUS)


def _tank_scene(result: SolverResult) -> Scene | None:
    """The first hour in which an empty tank supplies water, for the first such tank."""
    steps = {name: found[0] for name, tank in result.tanks.items()
             if (found := steps_of_impossible_supply(tank))}
    if not steps:
        return None
    name = min(steps, key=lambda n: (steps[n], n))
    step, label = steps[name], solver_label(result.solver)
    others = len(steps) - 1
    more = f" The same occurs at {others} more tank{'s' if others > 1 else ''}." if others else ""
    text = (f"At hour {_hour(result, step)}, tank {name} is empty, but {label} still takes "
            f"{result.tanks[name].outflow_m3h[step]:.0f} m³/h from it. This is impossible, so the "
            f"{label} pressures cannot prove that the closure is safe.{more}")
    return Scene(title=f"{label}: water from an empty tank", text=text, solver=result.solver,
                 step=step, tanks=tuple(sorted(steps)), wide=False)


def _difference_scene(first: SolverResult, second: SolverResult, node: str) -> Scene:
    pairs = zip(first.pressure_m[node], second.pressure_m[node], strict=True)
    differences = [abs(a - b) for a, b in pairs]
    value = max(differences)
    step = differences.index(value)
    text = (f"At node {node} at hour {_hour(first, step)}, {solver_label(first.solver)} gives "
            f"{first.pressure_m[node][step]:.2f} m and {solver_label(second.solver)} gives "
            f"{second.pressure_m[node][step]:.2f} m. The difference is {value:.2f} m. If the two "
            "solvers do not agree, the answer is never SAFE.")
    return Scene(title="The solvers do not agree", text=text, solver=second.solver, step=step,
                 nodes=(node,), wide=False)


def _hour(result: SolverResult, step: int) -> str:
    return f"{result.times_s[step] / _SECONDS_PER_HOUR:g}"


def _rounded(values: Sequence[float]) -> tuple[float, ...]:
    return tuple(round(v, 2) for v in values)
