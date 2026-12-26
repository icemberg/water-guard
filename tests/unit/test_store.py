from pathlib import Path

import pytest

from tests.fakes import NETWORK, FakeSolver, make_result
from water_guard.adapters.store import CachedSolver, FileResultStore


def test_store_returns_the_same_result(tmp_path: Path) -> None:
    store = FileResultStore(tmp_path / "new" / "folder")
    result = make_result(pressure_m={"A": (14.059999999999999, -368.96)}, times_s=(0, 3600))
    store.put("key", result)
    assert store.get("key") == result
    assert store.get("another key") is None


def test_key_cannot_leave_the_folder(tmp_path: Path) -> None:
    FileResultStore(tmp_path / "store").put("../../outside", make_result())
    assert [p.parent.name for p in tmp_path.rglob("*.gz")] == ["store"]


@pytest.mark.parametrize("damage", [b"", b"not gzip", None], ids=["empty", "text", "cut"])
def test_damaged_entry_is_calculated_again(tmp_path: Path, damage: bytes | None) -> None:
    solver = FakeSolver()
    cached = CachedSolver(solver, FileResultStore(tmp_path))
    first = cached.run(NETWORK, ["1"])
    entry = next(tmp_path.glob("*.gz"))
    entry.write_bytes(entry.read_bytes()[:40] if damage is None else damage)
    assert cached.run(NETWORK, ["1"]) == first
    assert solver.runs == 2


def test_second_request_does_not_run_the_solver(tmp_path: Path) -> None:
    solver = FakeSolver()
    cached = CachedSolver(solver, FileResultStore(tmp_path))
    assert cached.run(NETWORK, ["2", "1"]) == cached.run(NETWORK, ["1", "2", "1"])
    assert solver.runs == 1


def test_changed_input_does_not_use_an_old_result(tmp_path: Path) -> None:
    solver = FakeSolver()
    cached = CachedSolver(solver, FileResultStore(tmp_path))
    cached.run(NETWORK, ["1"])
    cached.run(NETWORK, ["2"])
    cached.run(NETWORK.model_copy(update={"sha256": "b" * 64}), ["1"])
    solver.version = "2"
    cached.run(NETWORK, ["1"])
    assert solver.runs == 4


def test_full_disk_does_not_stop_the_answer() -> None:
    class FullStore:
        def get(self, key: str) -> None:
            return None

        def put(self, key: str, result: object) -> None:
            raise OSError("no space left")

    assert CachedSolver(FakeSolver(), FullStore()).run(NETWORK, ["1"]) == make_result()


def test_errors_are_not_saved(tmp_path: Path) -> None:
    with pytest.raises(ZeroDivisionError):
        CachedSolver(FakeSolver(), FileResultStore(tmp_path)).run(NETWORK, ["bug"])
    assert not list(tmp_path.iterdir())
