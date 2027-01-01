import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints

from app.core.keys import NAME_PATTERN

KeyState = Literal["active", "expired", "revoked"]

AgentName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=60, pattern=NAME_PATTERN),
]


class SignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(max_length=200)
    password: SecretStr = Field(max_length=1000)


class SessionInfo(BaseModel):
    username: str
    expires_at: datetime


class ApiKeyCreate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{"agent_name": "billing-bot", "expires_in_days": 90}]},
    )

    agent_name: AgentName = Field(
        description="Which agent uses the key. Shown in the audit log, so do not use a person's "
        "name. Letters, digits, spaces, dots, dashes and underscores."
    )
    expires_in_days: int | None = Field(
        None, ge=1, le=3650, description="Leave it out for a key that does not expire."
    )


class ApiKeyInfo(BaseModel):
    id: uuid.UUID
    agent_name: str
    key_prefix: str = Field(description="The readable start of the key. It is not secret.")
    state: KeyState
    created_at: datetime
    last_used_at: datetime | None = Field(description="Accurate to about a minute.")
    expires_at: datetime | None
    revoked_at: datetime | None


class ApiKeyCreated(ApiKeyInfo):
    api_key: str = Field(description="The full key. It is shown only once and cannot be recovered.")


class ApiKeyTest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    api_key: SecretStr = Field(max_length=200)


class ApiKeyTestResult(BaseModel):
    works: bool
    message: str
    key: ApiKeyInfo | None
