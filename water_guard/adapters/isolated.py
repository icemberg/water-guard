"""Run a solver in a separate process, so that we can stop it.

Python cannot stop a thread that calculates. A process can be stopped, and a crash in the
solver library then does not stop our program. The process stays alive between runs,
because loading the solver library takes several seconds.

Each process has a private folder for temporary files. EPANET selects its hidden
temporary file by itself, and two processes in one folder can select the same name. Then
one study silently reads the water flows of a different study.
"""

import multiprocessing
import os
import tempfile
import threading
from collections.abc import Collection
from multiprocessing.process import BaseProcess
from typing import Any, Protocol

from water_guard.domain.models import Network, SolverResult
from water_guard.errors import SolverError, SolverTimeoutError, WaterGuardError
from water_guard.ports import Solver


class _Channel(Protocol):
    """The connection to the process. Windows and Linux use different classes for it."""

    def send(self, obj: Any, /) -> None: ...
    def recv(self) -> Any: ...
    def poll(self, timeout: float = ..., /) -> bool: ...
    def close(self) -> None: ...


class IsolatedSolver:
    """Adds a time limit to a solver. It has the same interface as the solver inside it."""

    def __init__(self, solver: Solver, timeout_s: float, start_timeout_s: float = 60.0) -> None:
        self._solver = solver
        self._timeout_s = timeout_s
        self._start_timeout_s = start_timeout_s
        self._lock = threading.Lock()
        self._process: BaseProcess | None = None
        self._pipe: _Channel | None = None
        self._folder: tempfile.TemporaryDirectory[str] | None = None

    @property
    def name(self) -> str:
        return self._solver.name

    @property
    def version(self) -> str:
        return self._solver.version

    def run(self, network: Network, closed_pipes: Collection[str]) -> SolverResult:
        with self._lock:
            try:
                pipe = self._connect()
                pipe.send((network, closed_pipes))
                answer = self._receive(pipe, self._timeout_s)
            except (EOFError, OSError) as error:
                self._stop()
                raise SolverError(f"The process of {self.name} stopped early.") from error
        if isinstance(answer, SolverResult):
            return answer
        if isinstance(answer, WaterGuardError):
            raise answer
        raise SolverError(f"{self.name} failed: {answer!r}")

    def close(self) -> None:
        with self._lock:
            self._stop()

    def _connect(self) -> _Channel:
        if self._pipe and self._process and self._process.is_alive():
            return self._pipe
        self._stop()
        context = multiprocessing.get_context("spawn")
        parent, child = context.Pipe()
        self._pipe = parent
        self._folder = tempfile.TemporaryDirectory(prefix="wg_", ignore_cleanup_errors=True)
        arguments = (self._solver, child, self._folder.name)
        self._process = context.Process(target=_serve, args=arguments, daemon=True)
        self._process.start()
        child.close()
        self._receive(parent, self._start_timeout_s)  # the "ready" message
        return parent

    def _receive(self, pipe: _Channel, timeout_s: float) -> object:
        if not pipe.poll(timeout_s):
            self._stop()
            raise SolverTimeoutError(f"{self.name} did not finish in {timeout_s:g} seconds.")
        return pipe.recv()

    def _stop(self) -> None:
        if self._process:
            self._process.kill()
            self._process.join(5)
        if self._pipe:
            self._pipe.close()
        if self._folder:
            self._folder.cleanup()
        self._process = self._pipe = self._folder = None


def _serve(solver: Solver, pipe: _Channel, folder: str) -> None:
    """The loop of the separate process: one request in, one answer out."""
    # Set this before the first run, because the EPANET library reads it when it loads.
    os.environ.update(TMP=folder, TEMP=folder, TMPDIR=folder)
    tempfile.tempdir = None
    pipe.send("ready")
    while True:
        try:
            network, closed_pipes = pipe.recv()
        except (EOFError, OSError):
            return  # the main program ended
        try:
            answer: object = solver.run(network, closed_pipes)
        except WaterGuardError as error:
            answer = error
        except Exception as error:  # noqa: BLE001 - report it to the main process as text
            answer = f"{type(error).__name__}: {error}"
        pipe.send(answer)
