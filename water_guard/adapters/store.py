"""Save solver results in files. The same inputs always give the same result."""

import gzip
import hashlib
import json
import os
import tempfile
from collections.abc import Collection
from pathlib import Path

from water_guard.domain.models import Network, SolverResult
from water_guard.logs import logger
from water_guard.ports import ResultStore, Solver

# Increase this number when the fields of SolverResult change.
_FORMAT_VERSION = 2


class FileResultStore:
    def __init__(self, folder: Path, max_entries: int = 5000) -> None:
        self._folder = folder
        self._max_entries = max_entries

    def get(self, key: str) -> SolverResult | None:
        path = self._path(key)
        try:
            return SolverResult.model_validate_json(gzip.decompress(path.read_bytes()))
        except FileNotFoundError:
            return None
        except (OSError, EOFError, ValueError) as error:
            # A damaged entry is not an answer. The caller calculates it again.
            fields = {"key": key, "error": type(error).__name__}
            logger.warning("damaged store entry ignored", extra={"fields": fields})
            return None

    def put(self, key: str, result: SolverResult) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        data = gzip.compress(result.model_dump_json().encode())
        # Write to a second file first. If the program stops now, the entry is never half written.
        handle, temporary = tempfile.mkstemp(dir=self._folder, suffix=".tmp")
        try:
            with os.fdopen(handle, "wb") as file:
                file.write(data)
            os.replace(temporary, self._path(key))
        except OSError:
            Path(temporary).unlink(missing_ok=True)
            raise
        self._remove_oldest()

    def _remove_oldest(self) -> None:
        """Keep a limit, so that many different questions cannot fill the disk."""
        entries = list(self._folder.glob("*.json.gz"))
        if len(entries) <= self._max_entries:
            return
        by_age = sorted(entries, key=lambda path: path.stat().st_mtime)
        for path in by_age[: len(entries) - self._max_entries + self._max_entries // 10]:
            path.unlink(missing_ok=True)

    def _path(self, key: str) -> Path:
        # The hash makes a safe file name from any key.
        return self._folder / f"{hashlib.sha256(key.encode()).hexdigest()}.json.gz"


class CachedSolver:
    """Adds a result store to a solver. It has the same interface as the solver inside it."""

    def __init__(self, solver: Solver, store: ResultStore) -> None:
        self._solver = solver
        self._store = store

    @property
    def name(self) -> str:
        return self._solver.name

    @property
    def version(self) -> str:
        return self._solver.version

    def run(self, network: Network, closed_pipes: Collection[str]) -> SolverResult:
        closed = tuple(sorted(set(closed_pipes)))
        key = json.dumps([_FORMAT_VERSION, network.sha256, self.name, self.version, closed])
        found = self._store.get(key)
        if found and (found.solver, found.network_sha256, found.closed_pipes) == (
            self.name, network.sha256, closed,
        ):
            return found
        result = self._solver.run(network, closed_pipes)
        try:
            self._store.put(key, result)
        except OSError as error:
            # A full disk must not stop an answer. We have the result.
            fields = {"error": type(error).__name__}
            logger.warning("result not saved", extra={"fields": fields})
        return result
