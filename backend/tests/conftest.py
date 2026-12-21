"""Shared fixtures.

Database tests run inside a throwaway schema (jobradar_test) in the DATABASE_URL
database, so they never touch real tables. Normal tests make no network calls.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

import app.models  # noqa: F401
from app.config import get_settings
from app.db import Base, make_engine
from migrations.migration_manager import MigrationManager

TEST_SCHEMA = "jobradar_test"
MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations" / "auto_generated"


def _reset_schema(admin: Engine) -> None:
    with admin.begin() as conn:
        conn.execute(text(f"DROP SCHEMA IF EXISTS {TEST_SCHEMA} CASCADE"))
        conn.execute(text(f"CREATE SCHEMA {TEST_SCHEMA}"))


@pytest.fixture(scope="session")
def admin_engine() -> Iterator[Engine]:
    engine = make_engine(get_settings().database_url)
    yield engine
    with engine.begin() as conn:
        conn.execute(text(f"DROP SCHEMA IF EXISTS {TEST_SCHEMA} CASCADE"))
    engine.dispose()


@pytest.fixture
def empty_engine(admin_engine: Engine) -> Iterator[Engine]:
    """Engine bound to a fresh, empty test schema."""
    _reset_schema(admin_engine)
    engine = make_engine(get_settings().database_url, search_path=TEST_SCHEMA)
    yield engine
    engine.dispose()


@pytest.fixture
def migrated_engine(empty_engine: Engine) -> Engine:
    """Test schema with every migration file applied."""
    MigrationManager(empty_engine, Base.metadata, MIGRATIONS_DIR).apply_migrations()
    return empty_engine


@pytest.fixture
def session(migrated_engine: Engine) -> Iterator[Session]:
    with Session(migrated_engine) as s:
        yield s
        s.rollback()
