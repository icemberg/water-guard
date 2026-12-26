"""The interfaces to the outside. The adapters implement them, and tests can replace them."""

from collections.abc import Collection
from typing import Any, Protocol

from water_guard.domain.models import Network, SolverResult


class Solver(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def version(self) -> str:
        """Part of the store key: a new solver version must not use old results."""
        ...

    def run(self, network: Network, closed_pipes: Collection[str]) -> SolverResult:
        """Simulate the network with these pipes closed for the full period.

        Raises UnknownPipeError for a wrong pipe name, and SolverError for each result
        that is incomplete or cannot be trusted.
        """
        ...


class LanguageModel(Protocol):
    @property
    def name(self) -> str: ...

    def fill_form(self, instructions: str, message: str, schema: dict[str, Any]) -> str:
        """Return JSON text that follows the schema.

        Raises ModelUnavailableError if there is no complete answer in the time limit.
        """
        ...


class ResultStore(Protocol):
    def get(self, key: str) -> SolverResult | None: ...

    def put(self, key: str, result: SolverResult) -> None: ...
