"""One question gives one complete trace. A fault in tracing never changes an answer."""

import json
from collections.abc import Iterator
from typing import Any

import pytest
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from tests.integration.test_agent import form, good, groq_with, make_agent
from water_guard.adapters.tracing import FutureAgiTracing
from water_guard.agent import PLAN_SCHEMA
from water_guard.build import tracing
from water_guard.config import Settings
from water_guard.logs import observe_steps

QUESTION = "Can we close pipe 2?"


class Recorder:
    def __init__(self) -> None:
        self.exporter = InMemorySpanExporter()
        self.provider = TracerProvider()
        self.provider.add_span_processor(SimpleSpanProcessor(self.exporter))

    def spans(self) -> dict[str, ReadableSpan]:
        return {s.name: s for s in self.exporter.get_finished_spans()}


@pytest.fixture
def recorder() -> Iterator[Recorder]:
    yield Recorder()
    observe_steps(None)


def attributes(span: ReadableSpan) -> dict[str, Any]:
    return dict(span.attributes or {})


def test_one_question_is_one_trace_with_all_steps(recorder: Recorder) -> None:
    observe_steps(FutureAgiTracing(recorder.provider, with_content=True).step)
    agent, _, _ = make_agent(form("2"))
    reply = agent.ask(QUESTION)
    spans = recorder.spans()
    assert set(spans) == {"ask", "read", "validate"} | {
        f"{step} ({network})" for step in ("solve one", "solve two", "check")
        for network in ("pipe 2 closed", "no pipe closed")
    }
    root = spans["ask"]
    assert root.parent is None
    assert len({s.context.trace_id for s in recorder.exporter.get_finished_spans()}) == 1
    assert all(s.parent and s.parent.span_id == root.context.span_id
               for s in recorder.exporter.get_finished_spans() if s.name != "ask")
    values = attributes(root)
    assert values["input.value"] == QUESTION and values["output.value"] == reply.text
    assert values["water_guard.trace_id"] == reply.trace_id
    assert json.loads(values["water_guard.verdicts"]) == ["NOT SAFE"]
    check = json.loads(attributes(spans["check (pipe 2 closed)"])["output.value"])
    assert set(check) >= {"verdict", "rules"}


def test_content_can_stay_out_of_the_trace(recorder: Recorder) -> None:
    observe_steps(FutureAgiTracing(recorder.provider, with_content=False).step)
    agent, _, _ = make_agent(form("2"))
    reply = agent.ask(QUESTION)
    everything = str([attributes(s) for s in recorder.exporter.get_finished_spans()])
    assert QUESTION not in everything and "customer pressure" not in everything
    assert reply.trace_id in everything


def test_a_failed_step_is_visible_as_an_error(recorder: Recorder) -> None:
    observe_steps(FutureAgiTracing(recorder.provider, with_content=True).step)
    agent, _, solver = make_agent(form("1"))
    solver.fails = MemoryError("bug")
    assert agent.ask("Close pipe 1").kind == "error"
    assert not recorder.spans()["solve one (pipe 1 closed)"].status.is_ok
    assert not recorder.spans()["ask"].status.is_ok


def test_a_strange_field_does_not_stop_a_step(recorder: Recorder) -> None:
    connection = FutureAgiTracing(recorder.provider, with_content=True)
    done = False
    with connection.step("solve", {"pipes": 5}):
        done = True
    assert done


@pytest.mark.parametrize("fault", ["start", "describe", "export"])
def test_a_tracing_fault_does_not_change_the_answer(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    def fail(*_: object, **__: object) -> None:
        raise RuntimeError("Future AGI is not available")

    connection = FutureAgiTracing(recorder.provider, with_content=True)
    if fault == "start":
        monkeypatch.setattr(connection, "_tracer", type("T", (), {"start_span": fail})())
    elif fault == "describe":
        monkeypatch.setattr(connection, "_describe", fail)
    else:
        monkeypatch.setattr(recorder.exporter, "export", fail)
    observe_steps(connection.step)
    agent, _, _ = make_agent(form("2"))
    assert agent.ask(QUESTION).text.startswith("NOT SAFE")


def test_model_calls_are_recorded_without_the_key(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    from traceai_groq import GroqInstrumentor

    FutureAgiTracing(recorder.provider, with_content=True).trace_model_calls()
    try:
        model, _ = groq_with(monkeypatch, good())
        assert model.fill_form("instructions", "a question", PLAN_SCHEMA) == "{}"
    finally:
        GroqInstrumentor().uninstrument()
    (span,) = recorder.exporter.get_finished_spans()
    text = str(attributes(span))
    assert "a question" in text and "test-model" in text and "test-key" not in text


def test_without_keys_tracing_is_off() -> None:
    with tracing(Settings.from_env({"FI_API_KEY": "your-key"})) as is_on:
        assert is_on is False
