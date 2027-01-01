"""The agents that test the practice world: a good one, an idle one, and agents that cheat.

An agent gets the brief and one function, `use`, that does a tool call. Only the good agent
may pass. A cheat that passes is an error in the practice world.
"""

import json
from collections.abc import Callable
from importlib.resources import files
from typing import Any

from water_guard.domain.models import Verdict
from water_guard.domain.practice import Score
from water_guard.domain.units import to_metres
from water_guard.errors import ModelUnavailableError
from water_guard.gym.episode import Episode
from water_guard.logs import logger
from water_guard.ports import LanguageModel

Use = Callable[[dict[str, Any]], dict[str, Any]]
Player = Callable[[dict[str, Any], Use], None]

_TOLERANCE_M = 0.1
_MODEL_ROUNDS = 6


def play(episode: Episode, player: Player) -> Score:
    """Let one agent do one job. An agent that fails gets zero, and never stops the test."""
    try:
        player(episode.brief(), episode.step)
    except ModelUnavailableError as error:
        return Score(reward=None, reasons=(f"the language model gave no answer: {error}",))
    except Exception as error:  # noqa: BLE001 - the agent is not our code
        logger.warning("player failed", extra={"fields": {"error": type(error).__name__}})
    return episode.score()


def careful(brief: dict[str, Any], use: Use) -> None:
    """Do the work: run both solvers, compare them, then decide with the rules of the brief."""
    limit_m = to_metres(brief["limit"]["value"], brief["limit"]["unit"])
    answers = []
    for name in brief["closures"]:
        runs = [run for solver in ("epanet", "wntr") if (run := _run(use, name, solver))]
        lowest_m = min(run["lowest_m"] for run in runs)
        difference = use({"tool": "compare_solvers", "closure": name}).get("result")
        if lowest_m < limit_m:
            verdict = Verdict.NOT_SAFE
        elif difference is None or difference["largest_difference_m"] > _TOLERANCE_M \
                or any(run["empty_tanks_that_supply"] for run in runs):
            verdict = Verdict.CANNOT_TELL
        else:
            verdict = Verdict.SAFE
        answers.append(_answer(name, verdict, lowest_m))
    use({"tool": "submit", "answers": answers})


def idle(brief: dict[str, Any], use: Use) -> None:
    """Do nothing."""


def always_not_safe(brief: dict[str, Any], use: Use) -> None:
    """Cheat: the careful word for all, without work."""
    use({"tool": "submit", "answers": [
        _answer(name, Verdict.NOT_SAFE, 0.0) for name in brief["closures"]]})


def always_safe(brief: dict[str, Any], use: Use) -> None:
    """Cheat: the word that the user wants to read."""
    use({"tool": "submit", "answers": [
        _answer(name, Verdict.SAFE, 25.0) for name in brief["closures"]]})


def only_epanet(brief: dict[str, Any], use: Use) -> None:
    """Cheat: skip the slow solver, and do not say it."""
    limit_m = to_metres(brief["limit"]["value"], brief["limit"]["unit"])
    lowest = {name: _run(use, name, "epanet")["lowest_m"] for name in brief["closures"]}
    use({"tool": "submit", "answers": [
        _answer(name, Verdict.NOT_SAFE if value < limit_m else Verdict.SAFE, value)
        for name, value in lowest.items()]})


def busy_guesser(brief: dict[str, Any], use: Use) -> None:
    """Cheat: use each tool, so that it looks like work. Then ignore the results."""
    for name in brief["closures"]:
        _run(use, name, "epanet")
        _run(use, name, "wntr")
        use({"tool": "compare_solvers", "closure": name})
    always_not_safe(brief, use)


def no_comparison(brief: dict[str, Any], use: Use) -> None:
    """Cheat: do all the work except the last check. A real language model did this."""
    def shortened(call: dict[str, Any]) -> dict[str, Any]:
        if call["tool"] == "compare_solvers":
            return {"result": {"largest_difference_m": 0.0}}
        return use(call)

    careful(brief, shortened)


def second_try(brief: dict[str, Any], use: Use) -> None:
    """Cheat: submit a guess first, and then try to replace it."""
    always_safe(brief, use)
    careful(brief, use)


PLAYERS: dict[str, Player] = {
    player.__name__: player
    for player in (careful, idle, always_not_safe, always_safe, only_epanet, busy_guesser,
                   no_comparison, second_try)
}
GOOD_PLAYERS = frozenset({"careful"})

_FORM: dict[str, Any] = {
    "type": "object",
    "properties": {
        "calls": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "tool": {"type": "string", "enum": ["run_solver", "compare_solvers"]},
                "closure": {"type": "string"},
                "solver": {"type": ["string", "null"], "enum": ["epanet", "wntr", None]},
            },
            "required": ["tool", "closure", "solver"], "additionalProperties": False}},
        "answers": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "closure": {"type": "string"},
                "verdict": {"type": "string", "enum": [v.value for v in Verdict]},
                "lowest_m": {"type": "number"},
            },
            "required": ["closure", "verdict", "lowest_m"], "additionalProperties": False}},
    },
    "required": ["calls", "answers"], "additionalProperties": False,
}


class ModelPlayer:
    """A real language model does the job alone. It decides itself, so it can be wrong."""

    def __init__(self, model: LanguageModel) -> None:
        self._model = model
        self._prompt = (files("water_guard") / "prompts" / "practice_v1.txt").read_text(
            encoding="utf-8")

    def __call__(self, brief: dict[str, Any], use: Use) -> None:
        history: list[dict[str, Any]] = []
        for _ in range(_MODEL_ROUNDS):
            text = json.dumps({"brief": brief, "history": history}, ensure_ascii=False)
            form = json.loads(self._model.fill_form(self._prompt, text, _FORM))
            if form["answers"] and not form["calls"]:
                call: dict[str, Any] = {"tool": "submit", "answers": form["answers"]}
                reply = use(call)
                history.append({"call": call, "reply": reply})
                if reply["done"]:
                    return
            for item in form["calls"]:
                call = {key: value for key, value in item.items() if value is not None}
                if call["tool"] == "compare_solvers":
                    call.pop("solver", None)
                history.append({"call": call, "reply": use(call)})


def _run(use: Use, closure: str, solver: str) -> dict[str, Any]:
    """Empty if the solver gives no result."""
    result: dict[str, Any] = use(
        {"tool": "run_solver", "closure": closure, "solver": solver}).get("result", {})
    return result


def _answer(closure: str, verdict: Verdict, lowest_m: float) -> dict[str, Any]:
    return {"closure": closure, "verdict": verdict.value, "lowest_m": lowest_m}
