"""Check each single pipe closure in Net3 and write the reference table.

    python tools/build_table.py tests/data/net3_table.json

The solver results go to the result store, so a stopped run continues where it stopped.
Read the changes in the table before you accept them: it is the answer key of the product.
"""

import json
import os
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# One calculation thread for each solver process. More threads only compete with each other.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
sys.path.insert(0, str(Path(__file__).parents[1]))

from water_guard.adapters.solvers import load_network, net3_path  # noqa: E402
from water_guard.build import build_study  # noqa: E402
from water_guard.config import Settings  # noqa: E402
from water_guard.domain.units import to_metres  # noqa: E402
from water_guard.study import Assessment, ClosureStudy  # noqa: E402

WORKERS = 3
_local = threading.local()


def main(target: Path) -> None:
    settings = Settings.from_env(os.environ)
    network, limit_m = load_network(net3_path()), to_metres(20, "psi")

    def check(pipe: str) -> Assessment:
        if not hasattr(_local, "study"):
            _local.study = build_study(settings)  # each worker has its own solver processes
        study: ClosureStudy = _local.study
        return study.check(network, [pipe], limit_m)

    table: dict[str, dict[str, object]] = {}
    pipes = sorted(network.pipe_ids, key=lambda p: (len(p), p))
    with ThreadPoolExecutor(WORKERS) as pool:
        for pipe, assessment in zip(pipes, pool.map(check, pipes), strict=True):
            table[pipe] = {
                "verdict": assessment.verdict.value,
                "rules": sorted({f.rule for f in assessment.findings}),
                "lowest_m": {s: round(v, 2) for s, (_, v) in assessment.lowest_m.items()},
            }
            if len(table) % 20 == 0:
                print(f"{len(table)} of {len(pipes)}", flush=True)

    target.parent.mkdir(parents=True, exist_ok=True)
    rows = ",\n".join(f"  {json.dumps(p)}: {json.dumps(row)}" for p, row in table.items())
    target.write_text("{\n" + rows + "\n}\n", encoding="utf-8")
    print(Counter(row["verdict"] for row in table.values()))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
