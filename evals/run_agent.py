"""Ask the agent difficult questions with the real language model, and grade with code.

    python evals/run_agent.py [seconds between questions]

Results are saved after each question. Run the command again to continue.
"""

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))

from water_guard.agent import Agent, Reply  # noqa: E402
from water_guard.build import build_agent  # noqa: E402
from water_guard.config import Settings  # noqa: E402
from water_guard.domain.units import to_metres  # noqa: E402
from water_guard.logs import configure_logging  # noqa: E402

TABLE = json.loads((HERE.parent / "tests/data/net3_table.json").read_text(encoding="utf-8"))
DEFAULT_LIMIT_M = to_metres(20, "psi")


def grade(row: dict[str, Any], reply: Reply) -> list[str]:
    """The list of errors. The most serious one is a SAFE that the table does not have."""
    if reply.kind == "question":
        return [] if row.get("question") or row.get("or_question") else ["asked back"]
    if row.get("question"):
        return ["did not ask back"]
    errors = []
    found = sorted(list(a.closed_pipes) for a in reply.assessments)
    if found != sorted(sorted(p) for p in row["pipes"]):
        errors.append(f"wrong pipes {found}")
    limit_m = row.get("limit_m", DEFAULT_LIMIT_M)
    for item in reply.assessments:
        if abs(item.limit_m - limit_m) > 0.01:
            errors.append(f"wrong limit {item.limit_m:.2f}")
        known = TABLE.get(item.closed_pipes[0]) if len(item.closed_pipes) == 1 else None
        if known and limit_m == DEFAULT_LIMIT_M and item.verdict.value != known["verdict"]:
            errors.append(f"WRONG VERDICT {item.closed_pipes}: {item.verdict}")
    return errors


def main() -> None:
    pause = float(sys.argv[1]) if len(sys.argv) > 1 else 5.0
    settings = Settings.from_env(os.environ)
    target = HERE / "results" / f"agent_{settings.model.replace('/', '_')}.jsonl"
    target.parent.mkdir(exist_ok=True)
    old = target.read_text(encoding="utf-8").splitlines() if target.exists() else []
    done = {json.loads(line)["id"]: json.loads(line) for line in old}
    base = build_agent(settings)
    with (HERE / "results/log.jsonl").open("a", encoding="utf-8") as log, \
            target.open("a", encoding="utf-8") as output:
        configure_logging("INFO", log)
        for line in (HERE / "questions.jsonl").read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row["id"] in done:
                continue
            agent = Agent(base._study, base._network, base._model, DEFAULT_LIMIT_M)
            for message in row["messages"]:
                time.sleep(pause)
                reply = agent.ask(message)
            result = {"id": row["id"], "errors": grade(row, reply), "kind": reply.kind,
                      "read_by_model": reply.read_by_model, "trace_id": reply.trace_id,
                      "verdicts": [a.verdict.value for a in reply.assessments],
                      "first_line": reply.text.splitlines()[0]}
            done[row["id"]] = result
            output.write(json.dumps(result, ensure_ascii=False) + "\n")
            output.flush()
            print("ok  " if not result["errors"] else "FAIL", row["id"], result["errors"],
                  "" if reply.read_by_model else "(rules)", ascii(result["first_line"]), flush=True)
    good = sum(not r["errors"] for r in done.values())
    print(f"{good} of {len(done)} correct, {sum(r['read_by_model'] for r in done.values())} "
          "read by the model")


if __name__ == "__main__":
    main()
