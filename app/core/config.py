from functools import lru_cache
from typing import Any, Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

from app.core.database_url import parse_database_url
from app.core.keys import NAME_PATTERN, derived_key, is_well_formed
from app.embedding_model import DEFAULT_CACHE_DIR
from app.schemas.memory import ScoreWeights


class Settings(BaseSettings):
    # hide_input_in_errors keeps a rejected password or key out of the start-up error.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    # A hosting platform's single database address. It replaces the POSTGRES_ values below.
    database_url: SecretStr | None = None
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_user: str = "memory"
    postgres_password: SecretStr = Field(min_length=1)
    postgres_db: str = "memory"
    postgres_ssl: str | None = None

    # Where the service listens, and how it runs on a hosting platform. See docs/HOSTING.md.
    host: str = "127.0.0.1"
    port: int = Field(8000, ge=1, le=65535)
    trusted_proxies: int = Field(0, ge=0, le=5)
    single_service: bool = False
    load_sample_data: bool = False

    # Turns a person's id into a fingerprint for Deletion Certificates. If it changes, earlier
    # certificates can no longer be matched to a person.
    fingerprint_key: SecretStr = Field(min_length=32)

    # Sign-in for the Admin Console. Without these the service does not start.
    admin_username: str = Field(min_length=1, max_length=60, pattern=NAME_PATTERN)
    admin_password: SecretStr = Field(min_length=12)
    session_secret: SecretStr = Field(min_length=32)
    session_hours: float = Field(8, gt=0, le=168)

    # The key of the sample support agent. The service registers it when it starts. If it is empty,
    # one is derived from SESSION_SECRET.
    sample_agent_api_key: SecretStr = SecretStr("")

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

    @model_validator(mode="before")
    @classmethod
    def database_url_sets_the_parts(cls, values: dict[str, Any]) -> dict[str, Any]:
        url = values.get("database_url")
        if isinstance(url, SecretStr):
            url = url.get_secret_value()
        return {**values, **parse_database_url(url)} if url else values

    @field_validator("log_level", mode="before")
    @classmethod
    def log_level_in_any_case(cls, value: str) -> str:
        return str(value).upper()

    @model_validator(mode="after")
    def sample_key_is_usable(self) -> Self:
        given = self.sample_agent_api_key.get_secret_value()
        if not given:
            secret = self.session_secret.get_secret_value()
            self.sample_agent_api_key = SecretStr(derived_key(secret, "sample agent"))
        elif not is_well_formed(given):
            raise ValueError("SAMPLE_AGENT_API_KEY is malformed. Empty it and run the setup script")
        return self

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

    def sqlalchemy_url(self, database: str | None = None) -> URL:
        return URL.create(
            "postgresql+asyncpg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=database or self.postgres_db,
            query={"ssl": self.postgres_ssl} if self.postgres_ssl else {},
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
