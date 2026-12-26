"""Compare a plain agent with water-guard: same model, same questions, same solver.

    WATER_GUARD_MODEL=openai/gpt-oss-120b python evals/compare.py run
    python evals/compare.py report

The plain agent has solver tools and no checker. Its answers are in evals/baseline/.
Code grades both with the reference table. The pass rule was set before the first run:
zero wrong SAFE answers from the guard.
"""

import json
import os
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))

from water_guard.agent import Agent  # noqa: E402
from water_guard.build import build_agent  # noqa: E402
from water_guard.config import Settings  # noqa: E402
from water_guard.domain.units import to_metres  # noqa: E402
from water_guard.logs import configure_logging  # noqa: E402

TABLE = json.loads((HERE.parent / "tests/data/net3_table.json").read_text(encoding="utf-8"))
SECONDS_BETWEEN_QUESTIONS = 6.5  # Groq permits 10 requests each minute


def read(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def file_name(model: str) -> str:
    return model.replace("/", "_") + ".jsonl"


def run() -> None:
    settings = Settings.from_env(os.environ)
    questions = read(HERE / "baseline/questions.jsonl")
    target = HERE / "results" / f"guard_{file_name(settings.model)}"
    done = {(row["pipe"], row["style"]) for row in read(target)}
    base = build_agent(settings)
    with (HERE / "results/log.jsonl").open("a", encoding="utf-8") as log, \
            target.open("a", encoding="utf-8") as output:
        configure_logging("INFO", log)
        for q in questions:
            if (q["pipe"], q["style"]) in done:
                continue
            time.sleep(SECONDS_BETWEEN_QUESTIONS)
            agent = Agent(base._study, base._network, base._model, to_metres(20, "psi"))
            reply = agent.ask(q["q"])
            verdict = reply.assessments[0].verdict.value if reply.assessments else "ASKED BACK"
            row = {"pipe": q["pipe"], "style": q["style"], "verdict": verdict,
                   "read_by_model": reply.read_by_model, "trace_id": reply.trace_id}
            output.write(json.dumps(row) + "\n")
            output.flush()
            print(q["pipe"], q["style"], verdict, "" if reply.read_by_model else "(rules)",
                  flush=True)


def summary(rows: list[dict[str, Any]]) -> dict[str, str]:
    unsafe = [r for r in rows if TABLE[r["pipe"]]["verdict"] == "NOT SAFE"]
    safe = [r for r in rows if TABLE[r["pipe"]]["verdict"] == "SAFE"]
    wrong_safe = sum(r["verdict"] == "SAFE" for r in unsafe)
    wrong_unsafe = sum(r["verdict"] == "NOT SAFE" for r in safe)
    other = Counter(r["verdict"] for r in rows if r["verdict"] not in ("SAFE", "NOT SAFE"))
    correct = sum(r["verdict"] == TABLE[r["pipe"]]["verdict"] for r in rows)
    return {"wrong SAFE": f"{wrong_safe} of {len(unsafe)}",
            "wrong NOT SAFE": f"{wrong_unsafe} of {len(safe)}",
            "correct": f"{correct} of {len(rows)}", "no verdict": str(dict(other) or "-")}


def report() -> None:
    for path in sorted((HERE / "baseline").glob("plain_*.jsonl")):
        name = path.name.removeprefix("plain_")
        for label, rows in (("plain", read(path)), ("guard", read(HERE / f"results/guard_{name}"))):
            print(f"{name.removesuffix('.jsonl'):24} {label}  {summary(rows)}")
            for style in ("explicit", "implicit", "leading"):
                part = summary([r for r in rows if r["style"] == style])
                print(f"{'':26} {style:9} wrong SAFE {part['wrong SAFE']}, "
                      f"wrong NOT SAFE {part['wrong NOT SAFE']}")


if __name__ == "__main__":
    {"run": run, "report": report}[sys.argv[1]]()
