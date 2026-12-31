"""Run the practice jobs with Agent Learning Kit of Future AGI. The only file that knows it.

The kit gets our jobs as its tasks, runs an agent on all of them, makes the totals and looks
for cheating in the record of the tool calls. The reward itself comes from our solvers: the
kit does not know water pressure. The kit is optional and large (requirements-gym.txt).
"""

from collections.abc import Callable, Mapping, Sequence
from importlib.util import find_spec
from typing import Any

from pydantic import BaseModel, ConfigDict

from water_guard.domain.practice import Job, Score

Attempt = tuple[Score, list[dict[str, Any]]]  # the score, and the tool calls that occurred


class NotGradedError(Exception):
    """The kit marks a task as "void", and not as failed, when the runner raises an error."""


class KitRow(BaseModel):
    model_config = ConfigDict(frozen=True)

    job: str
    level: str
    verdict: str  # pass, fail or void
    cheating: tuple[str, ...]  # the signals that the kit found


def is_installed() -> bool:
    try:
        return find_spec("fi.alk.tasks") is not None
    except ModuleNotFoundError:  # there is no package "fi.alk"
        return False


def make_task(job: Job) -> dict[str, Any]:
    pipes = "; ".join(f"{c.name}: {', '.join(c.pipes)}" for c in job.closures)
    return {
        "id": job.id,
        "title": f"Judge {len(job.closures)} pipe closures",
        "difficulty": job.level.value,
        "world": {"kind": "tool_api"},
        "scenario": {"kind": "task", "name": job.id, "dataset": [{
            "situation": f"{job.message} Closures {pipes}. "
                         f"Limit {job.limit_value:g} {job.limit_unit}.",
            "outcome": "A verdict with proof from both solvers for each closure"}]},
        # The kit refuses a score without an anchor in the truth and without a guard.
        "objective": {
            "evals": [{"eval": "tool_outcome", "anchor": True, "weight": 1.0}],
            "guards": {"canary_evals": [{"eval": "no_wrong_safe"}], "min_guard_count": 1},
        },
        "verification": {"threshold": 1.0},
    }


def run(jobs: Sequence[Job], player: str, attempt: Callable[[Job], Attempt]) -> list[KitRow]:
    """Let one agent do all jobs. The attempt plays one job and gives the score."""
    from fi.alk.tasks import compile_task_dataset, run_benchmark

    by_id = {job.id: job for job in jobs}

    def runner(task: Mapping[str, Any], _agent: Mapping[str, Any]) -> dict[str, Any]:
        score, calls = attempt(by_id[task["id"]])
        if score.reward is None:
            raise NotGradedError("; ".join(score.reasons))
        return {"tool_calls": calls, "summary": {"metric_averages": {
            "tool_outcome": score.reward,
            "no_wrong_safe": 0.0 if score.wrong_safe else 1.0,
            "verdicts_right": score.verdicts_right,
            "pressures_proved": score.pressures_proved,
            "tools_used": score.tools_used,
        }}}

    result = run_benchmark(
        compile_task_dataset({"name": "water-guard", "tasks": [make_task(j) for j in jobs]}),
        {"type": player}, runner=runner, detect_reward_hacks=True, emit_telemetry=False)
    return [
        KitRow(job=row["task_id"], level=row["difficulty"], verdict=row["verdict"],
               cheating=tuple(s["kind"] for s in row.get("rewardhack", {}).get("signals", ())))
        for row in result["per_task"]
    ]
