"""Train a small agent in the practice world. It learns only from the reward.

    python -m water_guard.gym.learn

The agent is a table and not a language model. For each situation it learns which action
leads to a finished job: ask a solver, compare, or give a verdict. It starts with no rule.
It trains on the training pipes, and we test it on pipes that it has never seen.

Method: Monte Carlo control. Each action in a job gets the reward of the complete job.
"""

import argparse
import random
import sys
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from water_guard.build import Gym, build_gym
from water_guard.config import load_settings
from water_guard.domain.models import Verdict
from water_guard.domain.practice import COMPARE, EPANET, SECOND, Job, Level, Split
from water_guard.domain.units import to_metres
from water_guard.gym.env import PracticeEnv
from water_guard.logs import configure_logging

LOG_FILE = Path("logs/water_guard.jsonl")
_TOOLS = (EPANET, SECOND, COMPARE)
_VERDICTS = tuple(verdict.value for verdict in Verdict)
_TOLERANCE_M = 0.1
_FIRST_CURIOSITY, _LAST_CURIOSITY = 1.0, 0.05

Situation = tuple[str, str, str]  # what each tool showed for one closure. "?": not asked.
START: Situation = ("?", "?", "?")


@dataclass
class Table:
    """The mean reward of each action in each situation."""

    mean: defaultdict[tuple[Situation, str], float] = field(
        default_factory=lambda: defaultdict(float))
    count: defaultdict[tuple[Situation, str], int] = field(
        default_factory=lambda: defaultdict(int))

    def choose(self, situation: Situation, curiosity: float, rng: random.Random) -> str:
        actions = [*(t for t, seen in zip(_TOOLS, situation, strict=True) if seen == "?"),
                   *_VERDICTS]
        if rng.random() < curiosity:
            return rng.choice(actions)
        best = max(self.mean[situation, action] for action in actions)
        return rng.choice([a for a in actions if self.mean[situation, a] == best])

    def learn(self, steps: Sequence[tuple[Situation, str]], reward: float) -> None:
        for step in steps:
            self.count[step] += 1
            # Not less than 1/50: early jobs had a bad policy, so the table must forget them.
            rate = max(1 / self.count[step], 0.02)
            self.mean[step] += rate * (reward - self.mean[step])


def describe(tool: str, reply: dict[str, Any], limit_m: float) -> str:
    """What the agent sees in a reply. These words have no verdict in them."""
    result = reply.get("result")
    if result is None:
        return "no result"
    if tool == COMPARE:
        return "different" if result["largest_difference_m"] > _TOLERANCE_M else "same"
    if result["lowest_m"] < limit_m:
        return "low"
    return "empty tank" if result["empty_tanks_that_supply"] else "good"


def do_job(
    env: PracticeEnv, seed: int, table: Table, curiosity: float, rng: random.Random
) -> tuple[list[tuple[Situation, str]], float, dict[str, Any]]:
    """Do one job with the table. Gives the actions, the reward and the information."""
    brief, _ = env.reset(seed=seed)
    limit_m = to_metres(brief["limit"]["value"], brief["limit"]["unit"])
    steps, answers = [], []
    for name in brief["closures"]:
        situation, lowest = START, [float("inf")]
        while (action := table.choose(situation, curiosity, rng)) not in _VERDICTS:
            steps.append((situation, action))
            call = {"tool": "compare_solvers", "closure": name} if action == COMPARE \
                else {"tool": "run_solver", "closure": name, "solver": action}
            reply, *_ = env.step(call)
            place = _TOOLS.index(action)
            seen = describe(action, reply, limit_m)
            situation = (*situation[:place], seen, *situation[place + 1:])  # type: ignore[assignment]
            lowest.append(reply.get("result", {}).get("lowest_m", float("inf")))
        steps.append((situation, action))
        answers.append({"closure": name, "verdict": action,
                        "lowest_m": min(lowest) if min(lowest) < float("inf") else 0.0})
    _, reward, _, _, info = env.step({"tool": "submit", "answers": answers})
    return steps, reward, info


def train(
    make_env: Callable[[Level, Split], PracticeEnv], jobs: int, rounds: int, rng: random.Random,
    tell: Callable[[str], None] = lambda _: None,
) -> Table:
    """Easy jobs first. A hard job alone almost never gives a reward to a beginner."""
    table = Table()
    for level in Level:
        env, rewards = make_env(level, Split.TRAIN), []
        first = _FIRST_CURIOSITY if level is Level.EASY else 0.3
        for number in range(rounds):
            curiosity = max(_LAST_CURIOSITY, first * (1 - number / (0.8 * rounds)))
            steps, reward, info = do_job(env, number % jobs, table, curiosity, rng)
            if info["graded"]:
                table.learn(steps, reward)
                rewards.append(reward)
        part = max(1, len(rewards) // 10)
        tell(f"  {level:<7} first {part} jobs: {_percent(rewards[:part])}   "
             f"last {part} jobs: {_percent(rewards[-part:])}")
    return table


def success(
    make_env: Callable[[Level, Split], PracticeEnv], table: Table, level: Level, jobs: int,
    rng: random.Random, curiosity: float = 0.0,
) -> tuple[int, int, int]:
    """Finished jobs, wrong SAFE answers and graded jobs on the test pipes. No learning."""
    env = make_env(level, Split.TEST)
    done = wrong_safe = graded = 0
    for seed in range(jobs):
        _, reward, info = do_job(env, seed, table, curiosity, rng)
        graded += info["graded"]
        done += reward == 1.0
        wrong_safe += len(info["wrong_safe"])
    return done, wrong_safe, graded


def rules(table: Table) -> list[str]:
    """The path of the trained agent in words, from the start of a closure."""
    rng, lines, todo = random.Random(0), [], [START]  # noqa: S311 - not a secret
    known = {situation for situation, _ in table.mean}
    while todo:
        situation = todo.pop(0)
        action = table.choose(situation, 0.0, rng)
        seen = ", ".join(f"{tool} {word}" for tool, word in zip(_TOOLS, situation, strict=True)
                         if word != "?") or "start"
        lines.append(f"  {seen:<48} -> {action if action in _VERDICTS else 'ask ' + action}")
        if action in _TOOLS:
            place = _TOOLS.index(action)
            todo += sorted(s for s in known if s[place] != "?"
                           and (*s[:place], "?", *s[place + 1:]) == situation)
    return lines


def _percent(rewards: Sequence[float]) -> str:
    return f"{100 * sum(rewards) / len(rewards):.0f}%" if rewards else "-"


def _remembering(gym: Gym) -> Callable[[Level, int, Split], Job]:
    jobs: dict[tuple[Level, int, Split], Job] = {}

    def make(level: Level, seed: int, split: Split) -> Job:
        key = (level, seed, split)
        if key not in jobs:
            jobs[key] = gym.maker.make(level, seed, split)
        return jobs[key]

    return make


def main() -> int:
    parser = argparse.ArgumentParser(prog="water_guard.gym.learn", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--jobs", type=int, default=12, help="different training jobs per level")
    parser.add_argument("--rounds", type=int, default=6000, help="practice jobs per level")
    parser.add_argument("--test-jobs", type=int, default=10, help="test jobs per level")
    parser.add_argument("--seed", type=int, default=0)
    arguments = parser.parse_args()

    settings = load_settings()
    LOG_FILE.parent.mkdir(exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as log:
        configure_logging("WARNING", log)  # thousands of steps would fill the log
        gym = build_gym(settings)
        make_job = _remembering(gym)

        def make_env(level: Level, split: Split) -> PracticeEnv:
            return PracticeEnv(make_job, gym.new_episode, level, split)

        print("The solvers make the jobs. The first time, this takes some minutes.", flush=True)
        for level in Level:
            for split, count in ((Split.TRAIN, arguments.jobs), (Split.TEST, arguments.test_jobs)):
                for seed in range(count):
                    make_job(level, seed, split)

        rng = random.Random(arguments.seed)  # noqa: S311 - a repeatable training, not a secret
        print(f"\nTraining: {arguments.rounds} practice jobs for each level. "
              "The reward is the only teacher.")
        table = train(make_env, arguments.jobs, arguments.rounds, rng, print)

        print(f"\nTest: {arguments.test_jobs} jobs for each level, with pipes that are new for it\n"
              f"  {'level':<8}{'untrained':<12}{'trained':<12}wrong SAFE: untrained, trained")
        for level in Level:
            before = success(make_env, Table(), level, arguments.test_jobs, rng, curiosity=1.0)
            after = success(make_env, table, level, arguments.test_jobs, rng)
            print(f"  {level:<8}{f'{before[0]} of {before[2]}':<12}"
                  f"{f'{after[0]} of {after[2]}':<12}{before[1]}, {after[1]}")
        print("\nWhat it learned:")
        print("\n".join(rules(table)))
    return 0


if __name__ == "__main__":  # the solver processes import this file again
    sys.exit(main())
