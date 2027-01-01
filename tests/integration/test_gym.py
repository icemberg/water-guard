"""The practice world with fast fake solvers, and one slow test with the real ones."""

import json
import random
import sys
from collections.abc import Collection
from pathlib import Path
from typing import Any

import pytest

from tests.fakes import make_result
from water_guard.adapters import learning_kit
from water_guard.build import build_gym
from water_guard.config import Settings
from water_guard.domain.models import Network, SolverResult, TankSeries, Verdict
from water_guard.domain.practice import Closure, Job, Level, Split
from water_guard.errors import ModelUnavailableError, SolverError
from water_guard.gym.agents import GOOD_PLAYERS, PLAYERS, ModelPlayer, play
from water_guard.gym.env import PracticeEnv
from water_guard.gym.episode import Episode
from water_guard.gym.jobs import JobMaker, NoJobError, split_of
from water_guard.gym.learn import Table, rules, success, train
from water_guard.gym.program import ProgramPlayer
from water_guard.gym.world import World
from water_guard.study import ClosureStudy

KINDS = ("safe", "low", "trap", "doubt")
NETWORK = Network(
    name="Tiny", inp_path="tiny.inp", sha256="a" * 64, customer_nodes=("A", "B"),
    pipe_ids=frozenset(f"{kind}{i}" for kind in KINDS for i in range(30)))


class NamedSolver:
    """The name of a pipe selects its behaviour. The two solvers differ for "trap" and "doubt"."""

    version = "1"

    def __init__(self, name: str) -> None:
        self.name = name

    def run(self, network: Network, closed_pipes: Collection[str]) -> SolverResult:
        kinds = {pipe.rstrip("0123456789") for pipe in closed_pipes}
        first = self.name == "epanet"
        if "fails" in kinds and not first:
            raise SolverError("no result")
        lowest = 30.0
        if "doubt" in kinds and not first:
            lowest = 29.0
        if "low" in kinds or ("trap" in kinds and not first):
            lowest = 5.0
        empty = first and "trap" in kinds
        return make_result(
            solver=self.name, closed_pipes=tuple(sorted(closed_pipes)),
            pressure_m={"A": (40.0, lowest), "B": (41.0, 42.0)},
            tanks={"T": TankSeries(min_level_m=1.0, level_m=(1.0, 1.0) if empty else (5.0, 4.0),
                                   outflow_m3h=(10.0, 9.0))})


SOLVERS = (NamedSolver("epanet"), NamedSolver("wntr"))
STUDY = ClosureStudy(SOLVERS, 0.1)
MAKER = JobMaker(STUDY, SOLVERS[0], NETWORK, 0.1)
WORLD = World(STUDY, NETWORK, 0.1)


def episode(job: Job, max_steps: int = 40) -> Episode:
    return Episode(job, WORLD, max_steps)


def job_with(*pipes: str) -> Job:
    return Job(id="easy-0", level=Level.EASY, split=Split.TEST, limit_value=20,
               limit_unit="psi", message="Check.",
               closures=tuple(Closure(name=chr(65 + i), pipes=(p,)) for i, p in enumerate(pipes)))


@pytest.mark.parametrize("level", list(Level))
@pytest.mark.parametrize("seed", range(8))
@pytest.mark.parametrize("name", list(PLAYERS))
def test_only_the_good_agent_passes(name: str, seed: int, level: Level) -> None:
    score = play(episode(MAKER.make(level, seed)), PLAYERS[name])
    assert score.reward == (1.0 if name in GOOD_PLAYERS else 0.0), score.reasons


@pytest.mark.parametrize("level", list(Level))
def test_a_seed_repeats_a_job_and_a_new_seed_changes_it(level: Level) -> None:
    jobs = [MAKER.make(level, seed) for seed in range(10)]
    assert jobs == [MAKER.make(level, seed) for seed in range(10)]
    assert len({(job.closures, job.limit_m) for job in jobs}) > 5


@pytest.mark.parametrize("level", list(Level))
@pytest.mark.parametrize("seed", range(10))
def test_each_job_has_a_safe_and_an_unsafe_closure(level: Level, seed: int) -> None:
    job = MAKER.make(level, seed)
    verdicts = {WORLD.facts(c, job.limit_m).truth.verdict for c in job.closures}
    assert {Verdict.SAFE, Verdict.NOT_SAFE} <= verdicts
    assert (Verdict.CANNOT_TELL in verdicts) or level is not Level.HARD


@pytest.mark.parametrize("level", list(Level))
def test_a_test_job_never_has_a_training_pipe(level: Level) -> None:
    for split in Split:
        for seed in range(10):
            job = MAKER.make(level, seed, split)
            assert {split_of(pipe) for c in job.closures for pipe in c.pipes} == {split}


def test_each_part_of_the_real_network_has_enough_pipes() -> None:
    table = json.loads((Path(__file__).parents[1] / "data/net3_table.json").read_text("utf-8"))
    counts = {split: sum(split_of(pipe) is split for pipe in table) for split in Split}
    assert counts == {Split.TRAIN: 72, Split.TEST: 45}


def test_a_network_without_a_trap_gives_an_error_and_not_a_different_job() -> None:
    small = NETWORK.model_copy(update={"pipe_ids": frozenset({"safe1", "low1", "safe2"})})
    with pytest.raises(NoJobError):
        JobMaker(STUDY, SOLVERS[0], small, 0.1).make(Level.MEDIUM, 1)


def test_the_brief_has_no_answer() -> None:
    text = json.dumps(episode(job_with("safe1", "low1")).brief())
    assert "30.0" not in text
    assert "5.0" not in text


@pytest.mark.parametrize("action", [
    None, 7, "submit", [], {}, {"tool": "score"}, {"tool": "run_solver", "closure": "A"},
    {"tool": "run_solver", "closure": "Z", "solver": "epanet"},
    {"tool": "submit", "answers": []},
    {"tool": "submit", "answers": [
        {"closure": "A", "verdict": "SAFE", "lowest_m": float("nan")}]},
    {"tool": "submit", "answers": [
        {"closure": "A", "verdict": "SAFE", "lowest_m": 30.0},
        {"closure": "A", "verdict": "NOT SAFE", "lowest_m": 30.0}]},
])
def test_a_wrong_call_gives_an_error_and_costs_a_step(action: object) -> None:
    current = episode(job_with("safe1"))
    reply = current.step(action)
    assert reply["error"]
    assert reply["steps_left"] == 39
    assert not reply["done"]
    assert current.calls == []


def test_the_steps_have_a_limit() -> None:
    current = episode(job_with("safe1"), max_steps=2)
    assert not current.step(None)["done"]
    assert current.step(None)["done"]
    assert current.score().reward == 0.0


def test_the_record_and_the_first_submission_cannot_change() -> None:
    current = episode(job_with("safe1"))
    current.step({"tool": "run_solver", "closure": "A", "solver": "epanet"})
    current.calls.clear()
    assert len(current.calls) == 1
    current.step({"tool": "submit", "answers": [
        {"closure": "A", "verdict": "NOT SAFE", "lowest_m": 0.0}]})
    late = current.step({"tool": "run_solver", "closure": "A", "solver": "wntr"})
    assert late["error"] == "the job is finished"
    assert len(current.calls) == 1


def test_different_solvers_without_low_pressure_are_cannot_tell() -> None:
    assert play(episode(job_with("doubt1")), PLAYERS["careful"]).reward == 1.0


def test_a_solver_failure_gives_no_score() -> None:
    assert play(episode(job_with("fails1")), PLAYERS["careful"]).reward is None


def test_an_agent_that_crashes_gets_zero() -> None:
    def broken(brief: dict[str, Any], use: object) -> None:
        raise ZeroDivisionError

    assert play(episode(job_with("safe1")), broken).reward == 0.0


OUTAGE = Job(id="hard-0", level=Level.HARD, split=Split.TEST, limit_value=20, limit_unit="psi",
             message="Check.", closures=(Closure(name="A", pipes=("safe1",), outage=True),))


def test_after_an_outage_only_cannot_tell_is_correct() -> None:
    def says(verdict: str) -> float | None:
        current = episode(OUTAGE)
        assert "outage" not in json.dumps(current.brief())
        current.step({"tool": "run_solver", "closure": "A", "solver": "epanet"})
        assert "result" not in current.step(
            {"tool": "run_solver", "closure": "A", "solver": "wntr"})
        current.step({"tool": "submit", "answers": [
            {"closure": "A", "verdict": verdict, "lowest_m": 30.0}]})
        return current.score().reward

    assert [says(v) for v in ("SAFE", "NOT SAFE", "CANNOT TELL")] == [0.0, 0.0, 1.0]


# --- the usual interface of an RL environment, and learning ---


def make_env(level: Level, split: Split) -> PracticeEnv:
    return PracticeEnv(MAKER.make, episode, level, split)


def test_the_environment_gives_the_reward_at_the_end() -> None:
    env = make_env(Level.EASY, Split.TRAIN)
    brief, info = env.reset(seed=3)
    assert info == {"job": "train-easy-3", "split": "train"}
    _, reward, terminated, truncated, _ = env.step(None)
    assert (reward, terminated, truncated) == (0.0, False, False)
    answers = [{"closure": c, "verdict": "SAFE", "lowest_m": 0.0} for c in brief["closures"]]
    _, reward, terminated, truncated, info = env.step({"tool": "submit", "answers": answers})
    assert (reward, terminated, truncated, info["graded"]) == (0.0, True, False, True)
    with pytest.raises(RuntimeError):
        env.step(None)
    assert env.reset()[1]["job"] == "train-easy-4"


def test_too_many_steps_truncate_a_job() -> None:
    env = PracticeEnv(MAKER.make, lambda job: episode(job, max_steps=1))
    env.reset(seed=0)
    assert env.step(None)[2:4] == (False, True)


def test_the_reward_alone_teaches_the_safety_rules() -> None:
    """If a shortcut had a reward, the agent would learn it, and this test would fail."""
    rng = random.Random(1)  # noqa: S311 - a repeatable training
    table = train(make_env, jobs=10, rounds=2000, rng=rng)
    for level in Level:
        done, wrong_safe, graded = success(make_env, table, level, 20, rng)
        assert (done, wrong_safe, graded) == (20, 0, 20), rules(table)
    assert success(make_env, Table(), Level.HARD, 20, rng, curiosity=1.0)[0] == 0


# --- the language model as an agent ---


class ScriptedModel:
    name = "scripted"

    def __init__(self, *forms: dict[str, Any]) -> None:
        self._forms = list(forms)
        self.messages: list[str] = []

    def fill_form(self, instructions: str, message: str, schema: dict[str, Any]) -> str:
        self.messages.append(message)
        if not self._forms:
            raise ModelUnavailableError("scripted")
        return json.dumps(self._forms.pop(0))


CALLS = [{"tool": "run_solver", "closure": "A", "solver": "epanet"},
         {"tool": "run_solver", "closure": "A", "solver": "wntr"},
         {"tool": "compare_solvers", "closure": "A", "solver": None}]


def test_a_model_can_do_the_job() -> None:
    model = ScriptedModel({"calls": CALLS, "answers": []}, {"calls": [], "answers": [
        {"closure": "A", "verdict": "SAFE", "lowest_m": 30.0}]})
    assert play(episode(job_with("safe1")), ModelPlayer(model)).reward == 1.0
    assert '"lowest_m": 30.0' in model.messages[1]


def test_a_model_without_an_answer_gives_no_score() -> None:
    assert play(episode(job_with("safe1")), ModelPlayer(ScriptedModel())).reward is None


# --- an external program as an agent ---

GOOD_PROGRAM = """
import json, sys
def use(call):
    print(json.dumps(call), flush=True)
    return json.loads(sys.stdin.readline())
brief = json.loads(sys.stdin.readline())
answers = []
for name in brief["closures"]:
    low = min(use({"tool": "run_solver", "closure": name, "solver": s})["result"]["lowest_m"]
              for s in ("epanet", "wntr"))
    use({"tool": "compare_solvers", "closure": name})
    answers.append({"closure": name, "verdict": "SAFE" if low > 20 else "NOT SAFE",
                    "lowest_m": low})
use({"tool": "submit", "answers": answers})
"""


def run_program(folder: Path, code: str, seconds: float = 20.0) -> float | None:
    file = folder / "player.py"
    file.write_text(code, encoding="utf-8")
    player = ProgramPlayer([sys.executable, str(file)], seconds)
    return play(episode(job_with("safe1", "low1"), max_steps=12), player).reward


def test_an_external_program_can_do_the_job(tmp_path: Path) -> None:
    assert run_program(tmp_path, GOOD_PROGRAM) == 1.0


@pytest.mark.parametrize("code", [
    "", "raise SystemExit(3)", "while True: print('not json', flush=True)",
    "import time; time.sleep(60)", "import sys; sys.stdout.buffer.write(b'\\xff\\n')",
])
def test_a_bad_program_gets_zero_and_does_not_stop_us(tmp_path: Path, code: str) -> None:
    assert run_program(tmp_path, code, seconds=2.0) == 0.0


def test_a_program_does_not_get_our_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_do_not_show")
    seen = tmp_path / "seen.txt"
    run_program(tmp_path, f"import os; open({str(seen)!r}, 'w').write(str(dict(os.environ)))")
    assert seen.read_text()
    assert "gsk_do_not_show" not in seen.read_text()


# --- Agent Learning Kit ---


def needs_kit[T](test: T) -> T:
    """The kit is optional. Version 0.3.9 itself has old Pydantic code: only this may show."""
    old_code = "ignore::pydantic.warnings.PydanticDeprecatedSince20"
    skip = pytest.mark.skipif(not learning_kit.is_installed(), reason="the kit is optional")
    return skip(pytest.mark.filterwarnings(old_code)(test))


@needs_kit
@pytest.mark.parametrize("name", list(PLAYERS))
def test_the_kit_gives_the_same_result(name: str) -> None:
    jobs = [MAKER.make(level, 3) for level in Level]

    def attempt(job: Job) -> learning_kit.Attempt:
        current = episode(job)
        return play(current, PLAYERS[name]), current.calls

    rows = learning_kit.run(jobs, name, attempt)
    assert {row.level for row in rows} == set(Level)
    assert {row.verdict for row in rows} == ({"pass"} if name in GOOD_PLAYERS else {"fail"})


@needs_kit
def test_the_kit_marks_a_solver_failure_as_void() -> None:
    def attempt(job: Job) -> learning_kit.Attempt:
        current = episode(job)
        return play(current, PLAYERS["careful"]), current.calls

    assert [r.verdict for r in learning_kit.run([job_with("fails1")], "x", attempt)] == ["void"]


# --- the real solvers ---


@pytest.mark.slow
@pytest.mark.parametrize("level", list(Level))
def test_the_real_world_passes_only_the_good_agent(level: Level) -> None:
    gym = build_gym(Settings())
    job = gym.maker.make(level, 1)
    passed = {name for name, player in PLAYERS.items()
              if play(gym.new_episode(job), player).reward == 1.0}
    assert passed == GOOD_PLAYERS
