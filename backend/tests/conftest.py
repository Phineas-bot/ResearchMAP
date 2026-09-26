import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, text

from app.system.database import create_database_engine

BACKEND_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def postgres_engine() -> Iterator[Engine]:
    """A migrated PostgreSQL database dedicated to tests.

    Set TEST_DATABASE_URL to run PostgreSQL tests. With
    RESEARCHMAP_REQUIRE_POSTGRES_TESTS=1 a missing database fails instead of skipping.
    """
    database_url = os.getenv("TEST_DATABASE_URL")
    if not database_url:
        if os.getenv("RESEARCHMAP_REQUIRE_POSTGRES_TESTS") == "1":
            pytest.fail("TEST_DATABASE_URL is required for PostgreSQL tests")
        pytest.skip("TEST_DATABASE_URL is not set")
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    engine = create_database_engine(database_url)
    yield engine
    engine.dispose()


@pytest.fixture
def database(postgres_engine: Engine) -> Engine:
    with postgres_engine.begin() as connection:
        # Roles are reference data seeded by migration and are kept.
        connection.execute(
            text(
                "TRUNCATE background_jobs, outbox_events, stored_objects, audit_records, "
                "auth_sessions, researcher_profiles, user_roles, users, academic_periods, "
                "departments, faculties"
            )
        )
    return postgres_engine
