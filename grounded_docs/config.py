"""Settings from the environment. Unsafe combinations stop the start."""

from typing import Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MIN_KEY_LENGTH = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_ignore_empty=True, hide_input_in_errors=True)

    # Set by the platform. Instances there are short-lived and share nothing.
    vercel: bool = False
    vercel_project_production_url: str = ""

    # Used for links that have to be absolute, such as the canonical one.
    public_url: str = ""

    anthropic_api_key: SecretStr | None = None
    anthropic_model: str = "claude-opus-5-5"

    ingest_enabled: bool = False
    ingest_api_key: SecretStr | None = None
    database_url: SecretStr | None = None

    requests_per_minute: int = Field(default=20, ge=1, le=1000)

    @property
    def origin(self) -> str:
        if self.public_url:
            return self.public_url.rstrip("/")
        if self.vercel_project_production_url:
            return f"https://{self.vercel_project_production_url}"
        return "http://localhost:8000"

    @model_validator(mode="after")
    def refuse_unsafe_setups(self) -> Self:
        if not self.ingest_enabled:
            return self
        key = self.ingest_api_key
        if key is None or len(key.get_secret_value()) < MIN_KEY_LENGTH:
            raise ValueError(f"INGEST_API_KEY needs at least {MIN_KEY_LENGTH} characters")
        if self.vercel and self.database_url is None:
            raise ValueError("DATABASE_URL is required to ingest on Vercel: memory does not last")
        return self
