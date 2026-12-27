"""Send each step to Future AGI as one trace. This is the only file that knows Future AGI.

Tracing is optional. If a key is missing or the service does not answer, the agent gives
the same answer without a trace.
"""

import json
import logging
from collections.abc import Generator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from typing import Any

from fi_instrumentation import FITracer, TraceConfig, register
from fi_instrumentation.fi_types import FiSpanKindValues, ProjectType
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.trace import use_span

from water_guard.logs import PRIVATE_FIELDS, current_trace_id, logger

PROJECT_NAME = "water-guard"
_KINDS = {
    "ask": FiSpanKindValues.AGENT,
    "solve": FiSpanKindValues.TOOL,
    "validate": FiSpanKindValues.GUARDRAIL,
    "check": FiSpanKindValues.GUARDRAIL,
}


class FutureAgiTracing:
    def __init__(self, provider: TracerProvider, with_content: bool) -> None:
        self._provider = provider
        self._config = TraceConfig(hide_inputs=not with_content, hide_outputs=not with_content)
        self._tracer = FITracer(provider.get_tracer("water_guard"), config=self._config)

    @contextmanager
    def step(self, name: str, fields: dict[str, Any]) -> Generator[None]:
        """Make a span around one step. The step can add fields until it ends."""
        with self._start(name, fields) as span:
            try:
                yield
            finally:
                try:
                    if span:
                        self._describe(span, fields)
                except Exception:  # noqa: BLE001 - a trace must never stop an answer
                    logger.warning("span not complete", extra={"fields": {"step": name}})

    def _start(self, name: str, fields: dict[str, Any]) -> AbstractContextManager[Any]:
        kind = _KINDS.get(name, FiSpanKindValues.CHAIN)
        try:
            span = self._tracer.start_span(_title(name, fields), fi_span_kind=kind)
            return use_span(span, end_on_exit=True)
        except Exception:  # noqa: BLE001 - a trace must never stop an answer
            logger.warning("span not started", extra={"fields": {"step": name}})
            return nullcontext()

    def trace_model_calls(self) -> None:
        """Let the Future AGI package for Groq record the model, the tokens and the messages."""
        # At import, this package warns about a part that we do not use.
        logging.getLogger("traceai_groq").setLevel(logging.ERROR)
        from traceai_groq import GroqInstrumentor

        GroqInstrumentor().instrument(tracer_provider=self._provider, config=self._config)

    def close(self) -> None:
        """Send the last spans. Without this, a short program loses them."""
        self._provider.shutdown()

    def _describe(self, span: Any, fields: dict[str, Any]) -> None:
        span.set_attribute("water_guard.trace_id", current_trace_id())
        for key, value in fields.items():
            if key not in PRIVATE_FIELDS:
                simple = isinstance(value, str | bool | int | float)
                text = value if simple else json.dumps(value, default=str)
                span.set_attribute(f"water_guard.{key}", text)
        # The root step has a question and an answer. For the others, show the values.
        inputs = {k: v for k, v in fields.items() if k in ("pipes", "solver", "limit_m", "planned")}
        outputs = {k: v for k, v in fields.items()
                   if k not in inputs and k not in PRIVATE_FIELDS and k != "step"}
        span.set_input(fields.get("input", inputs))
        span.set_output(fields.get("output", outputs))


def _title(name: str, fields: dict[str, Any]) -> str:
    """Show the solver and the pipes, so that two "solve" steps do not look the same."""
    if "pipes" not in fields:
        return name
    pipes = fields["pipes"]
    network = f"pipe {', '.join(pipes)} closed" if pipes else "no pipe closed"
    return " ".join(str(part) for part in (name, fields.get("solver"), f"({network})") if part)


def connect(
    api_key: str, secret_key: str, with_content: bool, project: str = PROJECT_NAME
) -> FutureAgiTracing:
    provider = register(
        project_name=project,
        project_type=ProjectType.OBSERVE,
        headers={"X-Api-Key": api_key, "X-Secret-Key": secret_key},
        verbose=False,  # the default prints the configuration to the screen
    )
    tracing = FutureAgiTracing(provider, with_content)
    tracing.trace_model_calls()
    return tracing
