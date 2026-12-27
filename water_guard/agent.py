"""The agent: read the question, check it, run the studies, write the answer.

The steps are fixed. The language model selects the action and reads the values, and code
does all other work. If the model is not available, code reads simple questions.
"""

import json
from importlib.resources import files
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from water_guard.domain.answer import Answer, build_answer
from water_guard.domain.models import Assessment, Network, Verdict
from water_guard.domain.request import (
    MAX_QUESTION_LENGTH,
    Action,
    Claim,
    Clarification,
    Memory,
    Plan,
    Request,
    plan_without_model,
    resolve,
)
from water_guard.errors import ModelUnavailableError
from water_guard.logs import log_step, logger, trace
from water_guard.ports import LanguageModel
from water_guard.study import ClosureStudy

PROMPT_VERSION = "plan_v1"
_YES = {"yes", "y", "ok", "okay", "yes please", "confirm", "use my limit"}

PLAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": [a.value for a in Action]},
        "pipes": {"type": "array", "items": {"type": "string"}},
        "limit_value": {"type": ["number", "null"]},
        "limit_unit": {"type": ["string", "null"], "enum": ["psi", "m", "kPa", "bar", None]},
        "claim": {"type": "string", "enum": [c.value for c in Claim]},
    },
    "required": ["action", "pipes", "limit_value", "limit_unit", "claim"],
    "additionalProperties": False,
}


class Reply(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal["answer", "question", "error"]
    text: str
    trace_id: str
    assessments: tuple[Assessment, ...] = ()
    answer: Answer | None = None
    read_by_model: bool = False


class Agent:
    """One conversation with one engineer. Use a new agent for each conversation."""

    def __init__(
        self, study: ClosureStudy, network: Network, model: LanguageModel | None,
        default_limit_m: float,
    ) -> None:
        self._study = study
        self._network = network
        self._model = model
        self._default_limit_m = default_limit_m
        self._prompt = (files("water_guard") / "prompts" / f"{PROMPT_VERSION}.txt").read_text(
            encoding="utf-8"
        )
        self._memory = Memory()
        self._pending: Request | None = None

    def ask(self, question: str) -> Reply:
        """Answer one message. This never raises an error, and an error is never "safe"."""
        with trace() as trace_id:
            try:
                with log_step("ask", input=question) as fields:
                    reply = self._ask(question.strip(), trace_id)
                    fields.update(output=reply.text, kind=reply.kind,
                                  verdicts=[a.verdict.value for a in reply.assessments],
                                  read_by_model=reply.read_by_model)
                    return reply
            except Exception:  # noqa: BLE001 - the last protection for the user
                logger.error("request failed", exc_info=True)
                return Reply(
                    kind="error", trace_id=trace_id,
                    text=f"{Verdict.CANNOT_TELL}: an internal error stopped this check. "
                         f"Do not use this as an approval. Reference: {trace_id}.",
                )

    def _ask(self, question: str, trace_id: str) -> Reply:
        if not question or len(question) > MAX_QUESTION_LENGTH:
            text = f"Please write a question of 1 to {MAX_QUESTION_LENGTH} characters."
            return Reply(kind="question", text=text, trace_id=trace_id)

        pending, self._pending = self._pending, None
        if pending and question.lower().strip(" .!") in _YES:
            return self._answer(pending, trace_id, read_by_model=False)

        plan, read_by_model = self._read(question)
        with log_step("validate", planned=plan.model_dump(mode="json")) as fields:
            result = resolve(plan, question, self._network.pipe_ids, self._memory,
                             self._default_limit_m)
            fields["result"] = type(result).__name__
        if isinstance(result, Clarification):
            self._pending = result.pending
            return Reply(kind="question", text=result.text, trace_id=trace_id,
                         read_by_model=read_by_model)
        return self._answer(result, trace_id, read_by_model)

    def _read(self, question: str) -> tuple[Plan, bool]:
        if self._model:
            message = json.dumps(
                {"session_pipes": self._memory.pipes, "message": question}, ensure_ascii=False
            )
            try:
                with log_step("read", model=self._model.name, prompt=PROMPT_VERSION):
                    text = self._model.fill_form(self._prompt, message, PLAN_SCHEMA)
                    return Plan.model_validate_json(text), True
            except (ModelUnavailableError, ValidationError) as error:
                logger.warning("model not used", extra={"fields": {"error": type(error).__name__}})
        return plan_without_model(question, self._network.pipe_ids), False

    def _answer(self, request: Request, trace_id: str, read_by_model: bool) -> Reply:
        groups = [[p] for p in request.pipes] if request.action is Action.COMPARE \
            else [list(request.pipes)]
        assessments = tuple(
            self._study.check(self._network, group, request.limit_m) for group in groups
        )
        also_low_when_open = any(_is_low(a) for a in assessments) and _is_low(
            self._study.check(self._network, [], request.limit_m)
        )
        limit_m = request.limit_m if request.limit_source != "default" else None
        self._memory = Memory(pipes=request.pipes, limit_m=limit_m)
        answer = build_answer(assessments, request, also_low_when_open)
        return Reply(
            kind="answer", trace_id=trace_id, assessments=assessments, answer=answer,
            text=answer.text(),
            read_by_model=read_by_model,
        )


def _is_low(assessment: Assessment) -> bool:
    return any(f.rule == "low_pressure" for f in assessment.findings)
