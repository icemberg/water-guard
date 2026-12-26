"""All settings in one place. Values come from the environment, not from the code."""

from collections.abc import Mapping
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True)

    cache_dir: Path = Path(".cache/solver-results")
    solver_timeout_s: float = Field(default=60.0, gt=0)
    solver_start_timeout_s: float = Field(default=60.0, gt=0)
    solver_tolerance_m: float = Field(default=0.1, ge=0)
    default_limit_psi: float = Field(default=20.0, gt=0)
    model: str = "openai/gpt-oss-120b"
    model_timeout_s: float = Field(default=20.0, gt=0)
    groq_api_key: SecretStr | None = None  # SecretStr prevents a key in a log or an error
    log_level: str = "INFO"

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Settings":
        prefix = "WATER_GUARD_"
        given = {name: env[prefix + name.upper()] for name in cls.model_fields
                 if prefix + name.upper() in env}
        if key := env.get("GROQ_API_KEY"):
            given["groq_api_key"] = key
        return cls.model_validate(given)
