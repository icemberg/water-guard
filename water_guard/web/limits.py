"""Protection against too many requests, and the store of open conversations.

Both live in this process. Run one server process. For more than one, move them to a shared store.
"""

import secrets
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass, field

from water_guard.agent import Agent

_WINDOW_S = 60.0
_MAX_ADDRESSES = 10_000


class RequestLimit:
    """A maximum number of requests from one address in one minute."""

    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic) -> None:
        self._per_minute = per_minute
        self._clock = clock
        self._lock = threading.Lock()
        self._times: OrderedDict[str, deque[float]] = OrderedDict()

    def seconds_to_wait(self, address: str) -> float:
        """Count this request. Zero means that it can continue."""
        now = self._clock()
        with self._lock:
            times = self._times.setdefault(address, deque())
            self._times.move_to_end(address)
            while len(self._times) > _MAX_ADDRESSES:
                self._times.popitem(last=False)
            while times and now - times[0] >= _WINDOW_S:
                times.popleft()
            if len(times) >= self._per_minute:
                return _WINDOW_S - (now - times[0])
            times.append(now)
            return 0.0


@dataclass
class Conversation:
    agent: Agent
    last_used: float
    # Two questions at the same time must not mix their memory.
    lock: threading.Lock = field(default_factory=threading.Lock)


class Conversations:
    """Each browser tab has its own agent, so one engineer never sees the memory of another."""

    def __init__(
        self, new_agent: Callable[[], Agent], max_open: int, max_idle_s: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._new_agent = new_agent
        self._max_open = max_open
        self._max_idle_s = max_idle_s
        self._clock = clock
        self._lock = threading.Lock()
        self._open: OrderedDict[str, Conversation] = OrderedDict()  # the oldest is first

    def get(self, key: str | None) -> tuple[str, Conversation]:
        """An unknown or old key gives a new conversation with a new key and no memory."""
        now = self._clock()
        with self._lock:
            while self._open and now - next(iter(self._open.values())).last_used > self._max_idle_s:
                self._open.popitem(last=False)
            conversation = self._open.get(key) if key else None
            if key is None or conversation is None:
                key, conversation = secrets.token_urlsafe(24), Conversation(self._new_agent(), now)
                self._open[key] = conversation
            conversation.last_used = now
            self._open.move_to_end(key)
            while len(self._open) > self._max_open:
                self._open.popitem(last=False)
            return key, conversation
