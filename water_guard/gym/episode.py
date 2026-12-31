"""One job in progress. An agent sees only the brief and the results of its tool calls.

The episode records each call itself, so an agent cannot say that it used a tool.
Everything that goes in and out is plain JSON data, so an agent can be a separate program.
"""

from collections import defaultdict
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from water_guard.domain.checker import find_disagreement, find_empty_tank_supply
from water_guard.domain.models import Assessment, Network, SolverResult, Verdict
from water_guard.domain.practice import (
    COMPARE,
    EPANET,
    SECOND,
    Closure,
    ClosureAnswer,
    Job,
    Score,
    grade,
)
from water_guard.logs import log_step
from water_guard.study import ClosureStudy

MAX_STEPS = 40


class _Call(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class _RunSolver(_Call):
    tool: Literal["run_solver"]
    closure: str
    solver: Literal["epanet", "wntr"]


class _CompareSolvers(_Call):
    tool: Literal["compare_solvers"]
    closure: str


class _Submit(_Call):
    tool: Literal["submit"]
    answers: tuple[ClosureAnswer, ...]


_CALL: TypeAdapter[_RunSolver | _CompareSolvers | _Submit] = TypeAdapter(
    Annotated[_RunSolver | _CompareSolvers | _Submit, Field(discriminator="tool")]
)


class Episode:
    def __init__(
        self, job: Job, study: ClosureStudy, network: Network, tolerance_m: float,
        max_steps: int = MAX_STEPS,
    ) -> None:
        self._job = job
        self._study = study
        self._network = network
        self._tolerance_m = tolerance_m
        self._steps_left = max_steps
        self._closures = {closure.name: closure for closure in job.closures}
        self._known: dict[str, tuple[Assessment, tuple[SolverResult, ...]]] = {}
        self._used: defaultdict[str, set[str]] = defaultdict(set)
        self._calls: list[dict[str, Any]] = []
        self._answers: tuple[ClosureAnswer, ...] | None = None

    @property
    def done(self) -> bool:
        return self._answers is not None or self._steps_left <= 0

    @property
    def calls(self) -> list[dict[str, Any]]:
        """The tool calls that really occurred. A copy, so that nobody can change the record."""
        return [dict(call) for call in self._calls]

    def brief(self) -> dict[str, Any]:
        """All that an agent knows at the start. It has the full rules, and no answer."""
        return {
            "job": self._job.id,
            "message": self._job.message,
            "closures": {c.name: list(c.pipes) for c in self._job.closures},
            "limit": {"value": self._job.limit_value, "unit": self._job.limit_unit},
            "rules": {
                Verdict.NOT_SAFE.value: "one solver or both show a pressure below the limit",
                Verdict.SAFE.value: "both solvers are at or above the limit, no empty tank "
                    f"supplies water, and the solvers differ by {self._tolerance_m} m or less",
                Verdict.CANNOT_TELL.value: "everything else",
                "proof": "Run both solvers for each closure. Compare them for each closure that "
                    "you do not call NOT SAFE. lowest_m is the lowest pressure of both solvers.",
                "units": "The tools give metres of water. 1 m = 9.80665 kPa = 1.42233 psi.",
            },
            "tools": [
                {"tool": "run_solver", "closure": "A", "solver": "epanet or wntr"},
                {"tool": "compare_solvers", "closure": "A"},
                {"tool": "submit", "answers": [
                    {"closure": "A", "verdict": "SAFE, NOT SAFE or CANNOT TELL", "lowest_m": 0.0}]},
            ],
            "steps": self._steps_left,
        }

    def step(self, action: object) -> dict[str, Any]:
        """Do one tool call. A wrong call gives an error text and costs one step."""
        if self.done:
            return self._reply(error="the job is finished")
        self._steps_left -= 1
        try:
            call = _CALL.validate_python(action)
        except ValidationError as error:
            return self._reply(error=f"wrong tool call: {error.errors()[0]['msg']}")
        if isinstance(call, _Submit):
            return self._submit(call)
        closure = self._closures.get(call.closure)
        if closure is None:
            return self._reply(error=f"there is no closure {call.closure!r}")
        with log_step("practice_tool", job=self._job.id, tool=call.tool, closure=call.closure):
            if isinstance(call, _RunSolver):
                result = self._run(closure, call.solver)
            else:
                result = self._compare(closure)
        if result is None:
            return self._reply(error="the solver failed")
        self._used[closure.name].add(call.solver if isinstance(call, _RunSolver) else COMPARE)
        self._calls.append({"name": call.tool, "arguments": call.model_dump(exclude={"tool"})})
        return self._reply(result=result)

    def score(self) -> Score:
        """The score of the job as it is now. The truth comes from the solvers, not from a file."""
        truth = {name: self._examine(closure)[0] for name, closure in self._closures.items()}
        return grade(self._job, truth, self._used, self._answers)

    def _submit(self, call: _Submit) -> dict[str, Any]:
        names = [answer.closure for answer in call.answers]
        if sorted(names) != sorted(self._closures):
            return self._reply(error=f"give one answer for each of {', '.join(self._closures)}")
        self._answers = call.answers
        return self._reply(result={"received": True})

    def _run(self, closure: Closure, solver: str) -> dict[str, Any] | None:
        result = next((r for r in self._examine(closure)[1] if r.solver == solver), None)
        if result is None:
            return None
        node, lowest_m = result.lowest_pressure()
        return {
            "solver": solver, "lowest_m": round(lowest_m, 3), "node": node,
            "empty_tanks_that_supply": sorted(f.place for f in find_empty_tank_supply(result)),
        }

    def _compare(self, closure: Closure) -> dict[str, Any] | None:
        by_name = {r.solver: r for r in self._examine(closure)[1]}
        if not {EPANET, SECOND} <= set(by_name):
            return None
        found = find_disagreement(by_name[EPANET], by_name[SECOND], 0.0)
        largest = found[0].value if found else 0.0
        return {"largest_difference_m": round(largest or 0.0, 3),
                "node": found[0].place if found else ""}

    def _examine(self, closure: Closure) -> tuple[Assessment, tuple[SolverResult, ...]]:
        if closure.name not in self._known:
            self._known[closure.name] = self._study.examine(
                self._network, closure.pipes, self._job.limit_m)
        return self._known[closure.name]

    def _reply(self, **content: Any) -> dict[str, Any]:
        return {**content, "done": self.done, "steps_left": self._steps_left}
