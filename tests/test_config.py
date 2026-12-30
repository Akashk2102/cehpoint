import pytest
from pydantic import ValidationError

from app.core.config import Settings


def build(**overrides) -> Settings:
    values = {"postgres_password": "example", "fingerprint_key": "k" * 32, **overrides}
    return Settings(_env_file=None, **values)


def test_weights_must_add_up_to_one() -> None:
    with pytest.raises(ValidationError, match="must add up to 1"):
        build(weight_meaning=0.9, weight_recency=0.9, weight_importance=0.1)


@pytest.mark.parametrize("weight", [-0.1, 1.1, "heavy"])
def test_each_weight_must_be_a_number_between_zero_and_one(weight: object) -> None:
    with pytest.raises(ValidationError, match="weight_meaning"):
        build(weight_meaning=weight)


def test_password_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    with pytest.raises(ValidationError, match="postgres_password"):
        Settings(_env_file=None)
    with pytest.raises(ValidationError, match="postgres_password"):
        build(postgres_password="")


def test_password_is_hidden_when_settings_are_printed() -> None:
    assert "s3cret-value" not in repr(build(postgres_password="s3cret-value"))


def test_ollama_needs_a_model_name() -> None:
    with pytest.raises(ValidationError, match="OLLAMA_MODEL"):
        build(summarizer="ollama")
    assert build(summarizer="ollama", ollama_model="any").ollama_model == "any"


def test_fingerprint_key_must_be_long_and_stays_hidden() -> None:
    with pytest.raises(ValidationError, match="fingerprint_key"):
        build(fingerprint_key="short")
    assert "k" * 32 not in repr(build())


def test_agent_replies_by_ollama_need_a_model_name() -> None:
    with pytest.raises(ValidationError, match="OLLAMA_MODEL"):
        build(agent_replies="ollama")
