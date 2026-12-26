import io
import json
from typing import Any

import pytest
from pydantic import ValidationError

from water_guard.config import Settings
from water_guard.logs import configure_logging, log_step, logger, trace


@pytest.fixture
def output() -> io.StringIO:
    stream = io.StringIO()
    configure_logging("INFO", stream)
    return stream


def lines(output: io.StringIO) -> list[dict[str, Any]]:
    return [json.loads(line) for line in output.getvalue().splitlines()]


def test_all_lines_of_one_question_have_the_same_trace_id(output: io.StringIO) -> None:
    with trace() as trace_id:
        with log_step("solve", pipe="60") as fields:
            fields["lowest_m"] = 12.0
        logger.warning("second line")
    logger.info("outside")
    solve, second, outside = lines(output)
    assert solve["trace_id"] == second["trace_id"] == trace_id
    assert outside["trace_id"] == "-"
    assert (solve["step"], solve["pipe"], solve["lowest_m"]) == ("solve", "60", 12.0)
    assert solve["duration_ms"] >= 0


def test_failed_step_is_logged_and_the_error_continues(output: io.StringIO) -> None:
    with pytest.raises(ValueError, match="broken"), log_step("check"):
        raise ValueError("broken")
    (line,) = lines(output)
    assert (line["level"], line["error"]) == ("ERROR", "ValueError")
    assert "Traceback" in line["exception"]


def test_line_breaks_and_keys_cannot_damage_the_log(output: io.StringIO) -> None:
    fake_key = "gsk_" + "x" * 30
    logger.info("text\n{\"level\": \"FALSE\"} %s", fake_key)
    (line,) = lines(output)
    assert line["level"] == "INFO"
    assert fake_key not in output.getvalue()


def test_question_and_answer_are_not_in_the_log(output: io.StringIO) -> None:
    with log_step("ask", input="private question") as fields:
        fields.update(output="private answer", kind="answer")
    assert lines(output)[0]["kind"] == "answer"
    assert "private" not in output.getvalue()


def test_example_text_is_not_a_key() -> None:
    environment = {"FI_API_KEY": "your-key", "FI_SECRET_KEY": "", "GROQ_API_KEY": "real"}
    settings = Settings.from_env(environment)
    assert settings.fi_api_key is None and settings.fi_secret_key is None
    assert settings.groq_api_key


def test_settings_come_from_the_environment() -> None:
    settings = Settings.from_env({"WATER_GUARD_SOLVER_TIMEOUT_S": "5", "OTHER": "x"})
    assert settings.solver_timeout_s == 5
    with pytest.raises(ValidationError):
        Settings.from_env({"WATER_GUARD_SOLVER_TIMEOUT_S": "0"})
