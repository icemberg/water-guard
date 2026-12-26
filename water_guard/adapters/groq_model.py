"""The language model on Groq. This is the only file that knows the provider."""

import random
import time
from typing import Any

import groq

from water_guard.errors import ModelUnavailableError
from water_guard.logs import log_step

_MAX_WAIT_S = 8.0  # a limit for each minute often needs about 6 seconds
_ATTEMPTS = 2


class GroqModel:
    def __init__(self, api_key: str, model: str, timeout_s: float) -> None:
        # We retry here and only here, so the library must not retry also.
        self._client = groq.Groq(api_key=api_key, timeout=timeout_s, max_retries=0)
        self._model = model

    @property
    def name(self) -> str:
        return self._model

    def fill_form(self, instructions: str, message: str, schema: dict[str, Any]) -> str:
        for attempt in range(1, _ATTEMPTS + 1):
            try:
                with log_step("model", model=self._model, attempt=attempt) as fields:
                    return self._request(instructions, message, schema, fields)
            except (groq.APIConnectionError, groq.InternalServerError, groq.RateLimitError) as e:
                wait = _wait_before_retry(e)
                if attempt == _ATTEMPTS or wait > _MAX_WAIT_S:
                    raise ModelUnavailableError(f"{self._model}: {type(e).__name__}") from e
                time.sleep(wait)
            except groq.GroqError as e:  # for example a wrong key: a retry cannot help
                raise ModelUnavailableError(f"{self._model}: {type(e).__name__}") from e
        raise ModelUnavailableError(self._model)

    def _request(
        self, instructions: str, message: str, schema: dict[str, Any], fields: dict[str, Any]
    ) -> str:
        answer = self._client.chat.completions.create(
            model=self._model,
            temperature=0,
            max_completion_tokens=1000,
            messages=[
                {"role": "system", "content": instructions},
                {"role": "user", "content": message},
            ],
            response_format={
                "type": "json_schema",
                "json_schema": {"name": "form", "strict": True, "schema": schema},
            },
        )
        choice = answer.choices[0]
        fields.update(finish=choice.finish_reason,
                      tokens=answer.usage.total_tokens if answer.usage else None)
        if choice.finish_reason != "stop" or not choice.message.content:
            raise ModelUnavailableError(f"{self._model}: the answer is not complete")
        return choice.message.content


def _wait_before_retry(error: groq.APIError) -> float:
    if isinstance(error, groq.RateLimitError):
        try:
            return float(error.response.headers["retry-after"])
        except (KeyError, ValueError):
            return _MAX_WAIT_S + 1  # unknown time: do not wait
    return random.uniform(0.2, 1.0)  # noqa: S311 - a random delay, not a secret
