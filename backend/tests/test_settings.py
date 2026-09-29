import pytest

from app.main import create_app
from app.system.settings import ConfigurationError, RuntimeSettings


def production_environment(**overrides: str) -> dict[str, str]:
    environment = {
        "RESEARCHMAP_ENV": "production",
        "DATABASE_URL": "postgresql://researchmap:replace-me@postgres:5432/researchmap",
        "NEO4J_URI": "bolt://neo4j:7687",
        "NEO4J_USER": "neo4j",
        "NEO4J_PASSWORD": "replace-me",
        "DOCUMENT_STORAGE_PATH": "/var/lib/researchmap/documents",
        "DEPENDENCY_TIMEOUT_SECONDS": "2",
    }
    environment.update(overrides)
    return environment


def test_invalid_numeric_configuration_fails_with_variable_name() -> None:
    with pytest.raises(ConfigurationError, match="DEPENDENCY_TIMEOUT_SECONDS"):
        RuntimeSettings.from_environment({"DEPENDENCY_TIMEOUT_SECONDS": "not-a-number"})


def test_production_rejects_development_credentials() -> None:
    with pytest.raises(ConfigurationError) as error:
        RuntimeSettings.from_environment(
            production_environment(
                DATABASE_URL=(
                    "postgresql://researchmap:researchmap-local-only@postgres:5432/researchmap"
                ),
                NEO4J_PASSWORD="researchmap-local-only",
            )
        )

    message = str(error.value)
    assert "DATABASE_URL" in message
    assert "NEO4J_PASSWORD" in message
    assert "development-only credential" in message


def test_valid_production_configuration_is_normalized() -> None:
    settings = RuntimeSettings.from_environment(production_environment())

    assert settings.environment == "production"
    assert settings.dependency_timeout_seconds == 2.0
    assert settings.neo4j_password == "replace-me"


def test_github_token_is_optional_and_hidden_from_settings_repr() -> None:
    without_token = RuntimeSettings.from_environment({})
    with_token = RuntimeSettings.from_environment({"GITHUB_TOKEN": "ghp_server_secret"})

    assert without_token.github_token is None
    assert with_token.github_token == "ghp_server_secret"
    assert "ghp_server_secret" not in repr(with_token)


def test_worker_paths_are_validated_by_the_shared_startup_contract() -> None:
    with pytest.raises(ConfigurationError, match="WORKER_HEARTBEAT_PATH"):
        RuntimeSettings.from_environment({"WORKER_HEARTBEAT_PATH": "relative/heartbeat"})


def test_application_creation_validates_environment_before_startup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEPENDENCY_TIMEOUT_SECONDS", "0")

    with pytest.raises(ConfigurationError, match="DEPENDENCY_TIMEOUT_SECONDS"):
        create_app()
