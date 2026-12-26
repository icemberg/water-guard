"""The answer key: the verdict for each of the 117 pipes in Net3.

If a row changes, find the reason first. Then build the table again with
tools/build_table.py and read the difference.
"""

import json
import os
from pathlib import Path
from typing import Any

import pytest

from water_guard.adapters.isolated import IsolatedSolver
from water_guard.adapters.solvers import EpanetSolver, WntrSolver, load_network, net3_path
from water_guard.adapters.store import CachedSolver, FileResultStore
from water_guard.config import Settings
from water_guard.domain.units import to_metres
from water_guard.study import ClosureStudy

LIMIT_M = to_metres(20, "psi")
TABLE: dict[str, dict[str, Any]] = json.loads(
    (Path(__file__).parents[1] / "data" / "net3_table.json").read_text(encoding="utf-8")
)


def test_table_has_each_pipe_and_agrees_with_itself() -> None:
    assert set(TABLE) == load_network(net3_path()).pipe_ids
    for pipe, row in TABLE.items():
        assert set(row["lowest_m"]) == {"epanet", "wntr"}, pipe
        is_low = min(row["lowest_m"].values()) < LIMIT_M
        assert (row["verdict"] == "NOT SAFE") == is_low, pipe
        assert (row["verdict"] == "SAFE") == (row["rules"] == []), pipe


@pytest.mark.slow
def test_the_product_gives_the_same_table() -> None:
    """EPANET runs again for each pipe. The slow second solver uses saved results if possible.

    test_solvers.py runs the second solver again for some pipes, so an old saved result
    cannot hide a change in it.
    """
    settings = Settings.from_env(os.environ)
    second = IsolatedSolver(WntrSolver(), settings.solver_timeout_s)
    cached = CachedSolver(second, FileResultStore(settings.cache_dir))
    study = ClosureStudy([EpanetSolver(), cached], settings.solver_tolerance_m)
    network = load_network(net3_path())
    different = {}
    try:
        for pipe, row in TABLE.items():
            found = study.check(network, [pipe], LIMIT_M)
            rules = sorted({f.rule for f in found.findings})
            lowest = {s: round(v, 2) for s, (_, v) in found.lowest_m.items()}
            same_numbers = lowest == pytest.approx(row["lowest_m"], abs=0.02, rel=1e-4)
            if (found.verdict.value, rules) != (row["verdict"], row["rules"]) or not same_numbers:
                different[pipe] = (found.verdict.value, rules, lowest)
    finally:
        second.close()
    assert different == {}
