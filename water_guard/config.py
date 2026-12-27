"""All settings in one place. Values come from the environment, not from the code."""

import os
from collections.abc import Mapping
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator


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
    fi_api_key: SecretStr | None = None
    fi_secret_key: SecretStr | None = None
    # The demo has only public data. For a real network, set this to false.
    trace_content: bool = True
    log_level: str = "INFO"
    max_stored_results: int = Field(default=5000, gt=0)  # about 0.1 MB each

    # Street maps behind the network. The browser of the user loads them from these services.
    street_maps: bool = True
    # A browser key: each user can see it. Limit it to your address in the Google console.
    google_maps_api_key: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]+$")

    # The web screen. It has no login, so it listens only on this computer by default.
    web_host: str = "127.0.0.1"
    web_port: int = Field(default=8400, gt=0, lt=65536)
    web_allowed_hosts: tuple[str, ...] = ("127.0.0.1", "localhost")
    web_trusted_proxies: tuple[str, ...] = ()  # only these can tell us the address of a user
    web_requests_per_minute: int = Field(default=60, gt=0)  # for each address
    web_max_parallel: int = Field(default=8, gt=0)
    web_max_conversations: int = Field(default=1000, gt=0)
    web_conversation_minutes: float = Field(default=60.0, gt=0)

    @field_validator("web_allowed_hosts", "web_trusted_proxies", mode="before")
    @classmethod
    def _split(cls, value: object) -> object:
        """In the environment, a list is one text with commas."""
        if isinstance(value, str):
            return tuple(part.strip() for part in value.split(",") if part.strip())
        return value

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Settings":
        prefix = "WATER_GUARD_"
        given = {name: env[prefix + name.upper()] for name in cls.model_fields
                 if prefix + name.upper() in env}
        for name in ("groq_api_key", "fi_api_key", "fi_secret_key", "google_maps_api_key"):
            key = env.get(name.upper(), "").strip()
            if key and not key.startswith("your-"):  # the example text is not a key
                given[name] = key
        return cls.model_validate(given)


def load_settings() -> Settings:
    """Read the .env file in the current folder, then the environment."""
    load_dotenv(Path(".env"))
    return Settings.from_env(os.environ)
