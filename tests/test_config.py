import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.keys import is_well_formed, new_key


def build(**overrides) -> Settings:
    values = {
        "postgres_password": "example",
        "fingerprint_key": "k" * 32,
        "admin_username": "admin",
        "admin_password": "p" * 12,
        "session_secret": "s" * 32,
        "sample_agent_api_key": new_key(),
        **overrides,
    }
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


@pytest.mark.parametrize(
    ("name", "bad"),
    [
        ("admin_username", ""),
        ("admin_password", "too-short"),
        ("session_secret", "too-short"),
    ],
)
def test_sign_in_settings_have_no_defaults(
    monkeypatch: pytest.MonkeyPatch, name: str, bad: str
) -> None:
    for variable in ("ADMIN_USERNAME", "ADMIN_PASSWORD", "SESSION_SECRET"):
        monkeypatch.delenv(variable, raising=False)
    with pytest.raises(ValidationError, match=name):
        Settings(_env_file=None)
    with pytest.raises(ValidationError, match=name) as error:
        build(**{name: bad})
    # The start-up error is logged, so it must not show a rejected password.
    assert not bad or bad not in str(error.value)


def test_the_sample_key_is_checked_or_derived() -> None:
    with pytest.raises(ValidationError, match="SAMPLE_AGENT_API_KEY") as error:
        build(sample_agent_api_key="not-a-key")
    assert "not-a-key" not in str(error.value)
    first, again = (build(sample_agent_api_key="").sample_agent_api_key for _ in range(2))
    other = build(sample_agent_api_key="", session_secret="t" * 32).sample_agent_api_key
    assert is_well_formed(first.get_secret_value())
    assert first == again != other


@pytest.mark.parametrize("scheme", ["postgres", "postgresql", "postgresql+asyncpg"])
def test_database_url_replaces_the_single_values(scheme: str) -> None:
    settings = build(
        database_url=f"{scheme}://me:p%40ss%2Fw@db.example:6000/store?sslmode=require",
        postgres_host="ignored",
    )
    url = settings.sqlalchemy_url()
    assert url.drivername == "postgresql+asyncpg"
    assert (url.username, url.password, url.host) == ("me", "p@ss/w", "db.example")
    assert (url.port, url.database, dict(url.query)) == (6000, "store", {"ssl": "require"})
    assert settings.sqlalchemy_url("other").database == "other"
    assert "p@ss" not in repr(settings) and "p%40ss" not in repr(settings)


def test_database_url_defaults_and_absence() -> None:
    url = build(database_url="postgres://me:pw@db/store").sqlalchemy_url()
    assert (url.port, dict(url.query)) == (5432, {})
    assert build(database_url="", postgres_host="db").postgres_host == "db"


@pytest.mark.parametrize(
    "url",
    [
        "hidden-value",
        "mysql://me:hidden-value@db/store",
        "postgres://me@db/hidden-value",
        "postgres://me:hidden-value@db",
        "postgres://me:hidden-value@db:port/store",
        "postgres://me:hidden-value@db/store?sslmode=hidden-value",
    ],
)
def test_a_bad_database_url_is_refused_without_repeating_it(url: str) -> None:
    with pytest.raises(ValidationError, match="DATABASE_URL") as error:
        build(database_url=url)
    assert "hidden-value" not in str(error.value)
