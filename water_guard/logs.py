"""One JSON object on each log line. All lines of one question have the same trace ID."""

import json
import logging
import re
import sys
import time
import uuid
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any, TextIO

from water_guard import __version__

logger = logging.getLogger("water_guard")
_trace_id: ContextVar[str] = ContextVar("trace_id", default="-")
# The question and the answer go to a trace, if tracing is on. They never go to the log.
PRIVATE_FIELDS = frozenset({"input", "output"})

StepObserver = Callable[[str, dict[str, Any]], AbstractContextManager[None]]
_observer: StepObserver | None = None
_SECRET = re.compile(r"\b(?:gsk|sk|fi)[-_][A-Za-z0-9_-]{12,}")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "trace_id": _trace_id.get(),
            "message": record.getMessage(),
            "version": __version__,
            **getattr(record, "fields", {}),
        }
        if record.exc_info:
            line["exception"] = self.formatException(record.exc_info)
        # Last protection only: the code must not log a key in the first place.
        return _SECRET.sub("[REDACTED]", json.dumps(line, ensure_ascii=False, default=str))


def configure_logging(level: str = "INFO", stream: TextIO | None = None) -> None:
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(JsonFormatter())
    logger.handlers = [handler]
    logger.setLevel(level.upper())
    logger.propagate = False


def observe_steps(observer: StepObserver | None) -> None:
    """Give each step also to a tracing system. None stops this."""
    global _observer
    _observer = observer


def current_trace_id() -> str:
    return _trace_id.get()


@contextmanager
def trace(trace_id: str | None = None) -> Generator[str]:
    """Give one trace ID to all log lines inside this block."""
    current = trace_id or uuid.uuid4().hex[:12]
    token = _trace_id.set(current)
    try:
        yield current
    finally:
        _trace_id.reset(token)


@contextmanager
def log_step(step: str, **fields: Any) -> Generator[dict[str, Any]]:
    """Log one step with its time. Add results to the dictionary that this gives you."""
    fields = {"step": step, **fields}
    start = time.perf_counter()

    def elapsed_ms() -> float:
        return round((time.perf_counter() - start) * 1000, 1)

    def public() -> dict[str, Any]:
        kept = {k: v for k, v in fields.items() if k not in PRIVATE_FIELDS}
        return {**kept, "duration_ms": elapsed_ms()}

    try:
        with _observer(step, fields) if _observer else nullcontext():
            yield fields
    except Exception as error:
        failed = {**public(), "error": type(error).__name__}
        logger.error("step failed", extra={"fields": failed}, exc_info=True)
        raise
    logger.info("step done", extra={"fields": public()})
