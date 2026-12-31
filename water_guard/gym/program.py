"""Connect any external program as an agent, in any language.

The program reads one JSON object on each line of its input and writes one on each line of
its output. First it gets the brief. Then each line that it writes is one tool call, and it
gets one reply line for each call. It cannot reach our objects, so it cannot change a score.
"""

import json
import os
import queue
import subprocess
import tempfile
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import IO, Any

from water_guard.gym.agents import Use
from water_guard.logs import logger

_SECRET_WORDS = ("KEY", "SECRET", "TOKEN", "PASSWORD")
_LONGEST_LINE = 100_000


class ProgramPlayer:
    def __init__(self, command: Sequence[str], seconds_for_each_line: float = 60.0) -> None:
        if not command:
            raise ValueError("Give the command that starts the program.")
        # The program starts in an empty folder, so a file name must become a full path.
        self._command = [str(Path(p).resolve()) if Path(p).is_file() else p for p in command]
        self._seconds = seconds_for_each_line

    def __call__(self, brief: dict[str, Any], use: Use) -> None:
        # Our keys are not for a program that we do not know.
        env = {k: v for k, v in os.environ.items()
               if not any(word in k.upper() for word in _SECRET_WORDS)}
        with tempfile.TemporaryDirectory(prefix="wg_player_", ignore_cleanup_errors=True) as folder:
            process = subprocess.Popen(  # noqa: S603 - the user typed this command
                self._command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=folder,
                env=env, text=True, encoding="utf-8")
            try:
                self._talk(process, brief, use)
            finally:
                process.kill()
                process.communicate()

    def _talk(self, process: "subprocess.Popen[str]", brief: dict[str, Any], use: Use) -> None:
        if process.stdin is None or process.stdout is None:
            raise RuntimeError("the program has no input or output")
        lines: queue.Queue[str | None] = queue.Queue()
        threading.Thread(target=_read, args=(process.stdout, lines), daemon=True).start()
        message = brief
        while True:
            try:
                process.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
                process.stdin.flush()
                line = lines.get(timeout=self._seconds)
            except (queue.Empty, OSError) as error:
                logger.warning("program stopped", extra={"fields": {"error": type(error).__name__}})
                return
            if line is None:
                return
            try:
                call = json.loads(line)
            except json.JSONDecodeError:
                call = None  # the episode answers with an error text and counts one step
            message = use(call)
            if message["done"]:
                return


def _read(stream: IO[str], lines: "queue.Queue[str | None]") -> None:
    try:
        while line := stream.readline(_LONGEST_LINE):
            lines.put(line)
    except (OSError, ValueError):  # the program ended, or its text is not UTF-8
        pass
    lines.put(None)
