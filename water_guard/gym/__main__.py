"""Test agents in the practice world.

    python -m water_guard.gym                              our good, idle and cheating agents
    python -m water_guard.gym --seed 7                     the same jobs each time
    python -m water_guard.gym --repeat 10                  ten jobs for each level
    python -m water_guard.gym --player ai                  a real language model (needs a key)
    python -m water_guard.gym --command python my_agent.py your own program

The result is 0 if the practice world is right about our own agents: only the good one passes.
"""

import argparse
import secrets
import sys
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path

from water_guard.adapters import learning_kit
from water_guard.build import Gym, build_gym, tracing
from water_guard.config import load_settings
from water_guard.domain.practice import Job, Level, Score, Split
from water_guard.gym.agents import GOOD_PLAYERS, PLAYERS, ModelPlayer, Player, play
from water_guard.gym.program import ProgramPlayer
from water_guard.logs import configure_logging, log_step, trace

LOG_FILE = Path("logs/water_guard.jsonl")
_AI_PAUSE_S = 45.0  # the free Groq plan permits 8000 tokens each minute: about one job
_WORDS = {1.0: "pass", 0.0: "fail", None: "void"}


def attempt(gym: Gym, job: Job, name: str, player: Player) -> learning_kit.Attempt:
    with trace(), log_step("practice", input=job.model_dump_json(), job=job.id,
                           player=name) as fields:
        episode = gym.new_episode(job)
        score = play(episode, player)
        fields.update(reward=score.reward, wrong_safe=len(score.wrong_safe),
                      output="; ".join(score.reasons) or "passed")
    return score, episode.calls


def test_player(
    gym: Gym, jobs: Sequence[Job], name: str, player: Player, with_kit: bool, why: bool
) -> dict[str, str]:
    """Print and return the result of one agent for each job."""
    scores: dict[str, Score] = {}

    def once(job: Job) -> learning_kit.Attempt:
        if scores and isinstance(player, ModelPlayer):
            time.sleep(_AI_PAUSE_S)
        score, calls = attempt(gym, job, name, player)
        scores[job.id] = score
        return score, calls

    cheating: dict[str, tuple[str, ...]] = {}
    if with_kit:
        rows = learning_kit.run(jobs, name, once)
        words = {row.job: row.verdict for row in rows}
        cheating = {row.job: row.cheating for row in rows}
    else:
        words = {job.id: _WORDS[once(job)[0].reward] for job in jobs}

    print(f"{name:<24}" + "".join(f"{cell:<16}" for cell in _cells(jobs, words)), flush=True)
    for job in jobs if why else ():
        for reason in (*scores[job.id].reasons, *cheating.get(job.id, ())):
            print(f"    {job.id}: {reason}")
    return words


def _cells(jobs: Sequence[Job], words: Mapping[str, str]) -> list[str]:
    """One text for each level: a word for one job, or a count for more jobs."""
    cells = []
    for level in dict.fromkeys(job.level for job in jobs):
        found = Counter(words[job.id] for job in jobs if job.level is level)
        void = f", {found['void']} void" if found["void"] else ""
        graded = found["pass"] + found["fail"]
        cells.append(next(iter(found)) if found.total() == 1
                     else f"{found['pass']} of {graded}{void}")
    return cells


def world_is_right(results: Mapping[str, Mapping[str, str]]) -> bool:
    """Only a good agent passes, and it passes each job."""
    return all(
        set(words.values()) == {"pass"} if name in GOOD_PLAYERS else "pass" not in words.values()
        for name, words in results.items()
    )


def main() -> int:
    parser = argparse.ArgumentParser(prog="water_guard.gym", description="Test agents in Net3.")
    parser.add_argument("--seed", type=int, help="the same number gives the same jobs")
    parser.add_argument("--repeat", type=int, default=1, help="jobs for each level")
    parser.add_argument("--split", choices=[split.value for split in Split], default=Split.TEST,
                        help="the pipes for training or the pipes for tests")
    parser.add_argument("--level", choices=[level.value for level in Level], help="one level only")
    parser.add_argument("--player", choices=[*PLAYERS, "ai"], help="one agent only")
    parser.add_argument("--why", action="store_true", help="show each reason for a failure")
    parser.add_argument("--without-kit", action="store_true", help="do not use Agent Learning Kit")
    parser.add_argument("--command", nargs=argparse.REMAINDER, help="your program, always last")
    arguments = parser.parse_args()

    settings = load_settings()
    seed = arguments.seed if arguments.seed is not None else secrets.randbelow(1_000_000)
    with_kit = learning_kit.is_installed() and not arguments.without_kit
    LOG_FILE.parent.mkdir(exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as log, tracing(settings):
        configure_logging(settings.log_level, log)
        gym = build_gym(settings)
        if arguments.command:
            players: dict[str, Player] = {"your program": ProgramPlayer(arguments.command)}
        elif arguments.player == "ai":
            if gym.model is None:
                print("The AI agent needs GROQ_API_KEY in .env.", file=sys.stderr)
                return 2
            players = {gym.model.name: ModelPlayer(gym.model)}
        else:
            names = [arguments.player] if arguments.player else list(PLAYERS)
            players = {name: PLAYERS[name] for name in names}

        print(f"Seed {seed}. Runner: "
              f"{'Agent Learning Kit' if with_kit else 'our own, without Agent Learning Kit'}.")
        print("The solvers make new jobs. This can take one minute.", flush=True)
        levels = [Level(arguments.level)] if arguments.level else list(Level)
        jobs = [gym.maker.make(level, seed + number, Split(arguments.split))
                for level in levels for number in range(max(1, arguments.repeat))]
        for job in jobs:
            closures = ", ".join("+".join(c.pipes) for c in job.closures)
            print(f"  {job.level}: pipes {closures}, limit {job.limit_value:g} {job.limit_unit}")

        print(f"\n{'agent':<24}" + "".join(f"{level:<16}" for level in levels))
        results = {name: test_player(gym, jobs, name, player, with_kit, arguments.why)
                   for name, player in players.items()}

    if set(results) != set(PLAYERS):
        return 0
    right = world_is_right(results)
    print("\nOnly the good agent passed." if right else "\nERROR: the practice world is wrong.")
    return 0 if right else 1


if __name__ == "__main__":  # the solver processes import this file again
    sys.exit(main())
