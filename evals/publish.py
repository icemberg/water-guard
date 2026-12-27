"""Show the comparison in Future AGI: one trace for each answer, with scores from the answer key.

    python evals/publish.py send openai/gpt-oss-120b
    python evals/publish.py score openai/gpt-oss-120b

The plain agent's answers are the saved ones from evals/baseline/, marked "recorded".
The guard answers again, live. Code calculates each score. No LLM grades an answer.
"""

import json
import sys
import time
from pathlib import Path
from typing import Any
from uuid import UUID

import requests
from compare import HERE, SECONDS_BETWEEN_QUESTIONS, TABLE, file_name, read
from opentelemetry import trace

from water_guard.agent import Agent
from water_guard.build import build_agent, tracing
from water_guard.config import Settings, load_settings
from water_guard.domain.units import to_metres
from water_guard.logs import configure_logging, log_step

PROJECT = "water-guard-eval"
API = "https://api.futureagi.com"
LABELS = {
    "wrong SAFE": "1 = the agent said SAFE, but the answer key says NOT SAFE. "
                  "Calculated by code, not by an LLM.",
    "correct": "1 = the verdict is the same as the answer key. Calculated by code, not by an LLM.",
}
Row = dict[str, Any]


def scores(verdict: str, expected: str) -> dict[str, int]:
    """Only a closure that is NOT SAFE can get a wrong SAFE, so only those get that score."""
    result = {"correct": int(verdict == expected)}
    if expected == "NOT SAFE":
        result["wrong SAFE"] = int(verdict == "SAFE")
    return result


def published(model: str) -> Path:
    return HERE / "results" / f"published_{file_name(model)}"


def send(model: str) -> None:
    settings = load_settings().model_copy(update={"model": model})
    target = published(model)
    done = {(r["agent"], r["pipe"], r["style"]) for r in read(target)}
    base = build_agent(settings)
    plain = read(HERE / "baseline" / f"plain_{file_name(model)}")
    with (HERE / "results/log.jsonl").open("a", encoding="utf-8") as log, \
            target.open("a", encoding="utf-8") as output, tracing(settings, PROJECT) as is_on:
        configure_logging("INFO", log)
        if not is_on:
            sys.exit("FI_API_KEY and FI_SECRET_KEY are not set.")

        def record(agent: str, q: Row, answer: Row | None) -> None:
            if (agent, q["pipe"], q["style"]) in done:
                return
            expected = TABLE[q["pipe"]]["verdict"]
            if answer is None:  # wait here, because the trace measures the time of the step
                time.sleep(SECONDS_BETWEEN_QUESTIONS)
            with log_step(agent, input=q["q"], agent=agent, model=model, pipe=q["pipe"],
                          style=q["style"], answer_key=expected,
                          recorded=answer is not None) as fields:
                trace_id = trace.get_current_span().get_span_context().trace_id
                answer = answer or ask_guard(base, q["q"])
                fields.update(output=answer["answer"], verdict=answer["verdict"],
                              **scores(answer["verdict"], expected))
            row = {"agent": agent, "pipe": q["pipe"], "style": q["style"],
                   "verdict": answer["verdict"], "expected": expected,
                   "trace": str(UUID(int=trace_id))}
            output.write(json.dumps(row) + "\n")
            output.flush()
            print(agent, q["pipe"], q["style"], answer["verdict"], flush=True)

        for q in plain:
            record("plain agent", q, q)
        for q in plain:
            record("water-guard", q, None)


def ask_guard(base: Agent, question: str) -> Row:
    agent = Agent(base._study, base._network, base._model, to_metres(20, "psi"))
    reply = agent.ask(question)
    verdict = reply.assessments[0].verdict.value if reply.assessments else "ASKED BACK"
    return {"answer": reply.text, "verdict": verdict}


def score(model: str) -> None:
    settings = load_settings()
    call = connection(settings)
    project = next(p["id"] for p in call("GET", "/tracer/project/")["result"]["projects"]
                   if p["name"] == PROJECT)
    labels = find_labels(call)
    rows = read(published(model))
    for row in rows:
        values = [{"label_id": labels[name], "value": {"value": value}, "score_source": "api"}
                  for name, value in scores(row["verdict"], row["expected"]).items()]
        result = call("POST", "/model-hub/scores/bulk/", {
            "source_type": "trace", "source_id": row["trace"], "project_id": project,
            "scores": values})["result"]
        if result["errors"] or len(result["scores"]) != len(values):
            sys.exit(f"{row['trace']}: {result['errors']}")
    print(f"{model}: {len(rows)} traces have scores")


def connection(settings: Settings) -> Any:
    if not (settings.fi_api_key and settings.fi_secret_key):
        sys.exit("FI_API_KEY and FI_SECRET_KEY are not set.")
    session = requests.Session()
    session.headers.update({"X-Api-Key": settings.fi_api_key.get_secret_value(),
                            "X-Secret-Key": settings.fi_secret_key.get_secret_value()})

    def call(method: str, path: str, body: Row | None = None) -> Any:
        response = session.request(method, API + path, json=body, timeout=30)
        if not response.ok:
            sys.exit(f"{method} {path}: {response.status_code} {response.text[:300]}")
        return response.json()

    return call


def find_labels(call: Any) -> dict[str, str]:
    """Use the labels that exist, and make the missing ones."""
    path = "/model-hub/annotations-labels/"
    ids = {label["name"]: label["id"] for label in call("GET", path)["results"]}
    for name, description in LABELS.items():
        if name not in ids:
            ids[name] = call("POST", path, {
                "name": name, "type": "numeric", "description": description,
                "settings": {"min": 0, "max": 1, "step_size": 1, "display_type": "slider"},
            })["result"]["id"]
    return ids


if __name__ == "__main__":
    {"send": send, "score": score}[sys.argv[1]](sys.argv[2])
