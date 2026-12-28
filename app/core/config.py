from functools import lru_cache
from typing import Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

from app.embedding_model import DEFAULT_CACHE_DIR


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_user: str = "memory"
    postgres_password: SecretStr = Field(min_length=1)
    postgres_db: str = "memory"

    model_cache_dir: str = DEFAULT_CACHE_DIR
    log_level: str = "INFO"

    weight_meaning: float = Field(0.60, ge=0, le=1)
    weight_recency: float = Field(0.25, ge=0, le=1)
    weight_importance: float = Field(0.15, ge=0, le=1)

    @model_validator(mode="after")
    def weights_add_up_to_one(self) -> Self:
        total = self.weight_meaning + self.weight_recency + self.weight_importance
        if abs(total - 1) > 1e-6:
            raise ValueError(f"The three WEIGHT_ settings must add up to 1, but add up to {total}")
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
