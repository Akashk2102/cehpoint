from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

from app.core.keys import NAME_PATTERN, is_well_formed
from app.embedding_model import DEFAULT_CACHE_DIR
from app.schemas.memory import ScoreWeights


class Settings(BaseSettings):
    # hide_input_in_errors keeps a rejected password or key out of the start-up error.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_user: str = "memory"
    postgres_password: SecretStr = Field(min_length=1)
    postgres_db: str = "memory"

    # Turns a person's id into a fingerprint for Deletion Certificates. If it changes, earlier
    # certificates can no longer be matched to a person.
    fingerprint_key: SecretStr = Field(min_length=32)

    # Sign-in for the Admin Console. Without these the service does not start.
    admin_username: str = Field(min_length=1, max_length=60, pattern=NAME_PATTERN)
    admin_password: SecretStr = Field(min_length=12)
    session_secret: SecretStr = Field(min_length=32)
    session_hours: float = Field(8, gt=0, le=168)

    # The key of the sample support agent. The service registers it when it starts.
    sample_agent_api_key: SecretStr

    # How many requests one caller may make per minute. That many can also arrive in one burst.
    rate_limit_writes: int = Field(120, ge=1)
    rate_limit_recalls: int = Field(240, ge=1)
    # Sign-in attempts, and separately refused API keys, per network address.
    rate_limit_auth: int = Field(10, ge=1)

    model_cache_dir: str = DEFAULT_CACHE_DIR
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    job_interval_hours: float = Field(24, gt=0)

    weight_meaning: float = Field(0.55, ge=0, le=1)
    weight_recency: float = Field(0.20, ge=0, le=1)
    weight_importance: float = Field(0.15, ge=0, le=1)
    weight_strength: float = Field(0.10, ge=0, le=1)

    summarizer: Literal["extractive", "ollama"] = "extractive"
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = ""

    agent_replies: Literal["rules", "ollama"] = "rules"

    @property
    def weights(self) -> ScoreWeights:
        return ScoreWeights(
            meaning=self.weight_meaning,
            recency=self.weight_recency,
            importance=self.weight_importance,
            strength=self.weight_strength,
        )

    @field_validator("log_level", mode="before")
    @classmethod
    def log_level_in_any_case(cls, value: str) -> str:
        return str(value).upper()

    @field_validator("sample_agent_api_key")
    @classmethod
    def sample_key_has_the_right_form(cls, value: SecretStr) -> SecretStr:
        if not is_well_formed(value.get_secret_value()):
            raise ValueError("SAMPLE_AGENT_API_KEY is missing or malformed. Run the setup script")
        return value

    @model_validator(mode="after")
    def weights_are_valid(self) -> Self:
        # Building the weights checks them, so a bad .env stops the service at start-up.
        _ = self.weights
        return self

    @model_validator(mode="after")
    def ollama_has_a_model(self) -> Self:
        if "ollama" in (self.summarizer, self.agent_replies) and not self.ollama_model:
            raise ValueError("Set OLLAMA_MODEL when SUMMARIZER or AGENT_REPLIES is ollama")
        return self

    def database_url(self, database: str | None = None) -> URL:
        return URL.create(
            "postgresql+asyncpg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=database or self.postgres_db,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
