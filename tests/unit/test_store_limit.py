"""Many different questions must not fill the disk."""

from pathlib import Path

from tests.fakes import make_result
from water_guard.adapters.store import FileResultStore


def test_the_oldest_results_go_first(tmp_path: Path) -> None:
    store = FileResultStore(tmp_path, max_entries=10)
    for number in range(30):
        store.put(str(number), make_result())
    assert len(list(tmp_path.iterdir())) <= 10
    assert store.get("29") is not None and store.get("0") is None
