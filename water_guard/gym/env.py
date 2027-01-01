"""The usual interface of an RL environment: `reset` starts a job, and `step` does one action.

The five values of `step` have the order and the meaning of Gymnasium, so a training program
that knows Gymnasium can use this world. We do not need the Gymnasium package for that.
"""

from collections.abc import Callable
from typing import Any

from water_guard.domain.practice import Job, Level, Score, Split
from water_guard.gym.episode import Episode

Step = tuple[dict[str, Any], float, bool, bool, dict[str, Any]]


class PracticeEnv:
    def __init__(
        self, make_job: Callable[[Level, int, Split], Job], new_episode: Callable[[Job], Episode],
        level: Level = Level.EASY, split: Split = Split.TRAIN,
    ) -> None:
        self._make_job = make_job
        self._new_episode = new_episode
        self._level = level
        self._split = split
        self._next_seed = 0
        self._episode: Episode | None = None

    def reset(self, *, seed: int | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
        """Start a job. Without a seed, the next job starts."""
        number = self._next_seed if seed is None else seed
        self._next_seed = number + 1
        job = self._make_job(self._level, number, self._split)
        self._episode = self._new_episode(job)
        return self._episode.brief(), {"job": job.id, "split": job.split.value}

    def step(self, action: object) -> Step:
        """The observation, the reward, terminated, truncated, and more information.

        The reward comes only at the end. If `info["graded"]` is false, a solver failed: do
        not learn from this job, because the zero does not mean that the agent was wrong.
        """
        if self._episode is None or self._episode.done:
            raise RuntimeError("Call reset() first.")
        observation = self._episode.step(action)
        if not self._episode.done:
            return observation, 0.0, False, False, {}
        score: Score = self._episode.score()
        info = {"graded": score.reward is not None, "reasons": list(score.reasons),
                "wrong_safe": list(score.wrong_safe)}
        return observation, score.reward or 0.0, self._episode.submitted, \
            not self._episode.submitted, info
