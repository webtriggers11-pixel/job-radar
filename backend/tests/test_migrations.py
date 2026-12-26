import pytest
from sqlalchemy import inspect, text

from app.db import Base
from migrations.migration_manager import (
    MigrationManager,
    PendingMigrationsError,
    split_statements,
)
from tests.conftest import MIGRATIONS_DIR

EXPECTED_TABLES = {
    "jobs",
    "job_sources",
    "scores",
    "events",
    "deliveries",
    "runs",
    "processed_emails",
    "settings",
    "schema_migrations",
}


def test_migrations_create_all_tables(migrated_engine):
    assert set(inspect(migrated_engine).get_table_names()) == EXPECTED_TABLES


def test_models_match_migrations(migrated_engine):
    """Fails if a model changed without a new migration file."""
    diff = MigrationManager(migrated_engine, Base.metadata, MIGRATIONS_DIR).comparator
    assert not diff.compare_schemas().has_changes()


def test_apply_twice_is_a_no_op(migrated_engine):
    manager = MigrationManager(migrated_engine, Base.metadata, MIGRATIONS_DIR)
    assert manager.apply_migrations() == 0
    assert manager.get_migration_status()["pending_count"] == 0


def test_generate_refuses_when_migrations_pending(empty_engine, tmp_path):
    for src in MIGRATIONS_DIR.glob("*.sql"):
        (tmp_path / src.name).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    manager = MigrationManager(empty_engine, Base.metadata, tmp_path)
    with pytest.raises(PendingMigrationsError):
        manager.generate_migration("next")


def test_generate_on_empty_schema_then_apply(empty_engine, tmp_path):
    manager = MigrationManager(empty_engine, Base.metadata, tmp_path)
    path = manager.generate_migration("initial")
    assert path is not None and path.exists()
    assert manager.apply_migrations() == 1
    assert manager.generate_migration("again") is None


def test_generate_rejects_bad_name(empty_engine, tmp_path):
    manager = MigrationManager(empty_engine, Base.metadata, tmp_path)
    with pytest.raises(ValueError):
        manager.generate_migration("Bad Name;")


def test_failed_migration_is_rolled_back(empty_engine, tmp_path):
    (tmp_path / "0001_bad.sql").write_text(
        "CREATE TABLE half_done (id INTEGER);\nSELECT * FROM no_such_table;\n", encoding="utf-8"
    )
    manager = MigrationManager(empty_engine, Base.metadata, tmp_path)
    with pytest.raises(Exception):  # noqa: B017
        manager.apply_migrations()
    assert "half_done" not in inspect(empty_engine).get_table_names()
    assert manager.get_migration_status()["pending_count"] == 1


def test_new_column_is_detected(migrated_engine):
    with migrated_engine.begin() as conn:
        conn.execute(text("ALTER TABLE jobs DROP COLUMN salary_text"))
    diff = MigrationManager(migrated_engine, Base.metadata, MIGRATIONS_DIR).comparator
    result = diff.compare_schemas()
    assert [(c.table_name, c.column_name) for c in result.columns_to_add] == [
        ("jobs", "salary_text")
    ]


def test_changed_check_values_are_detected(migrated_engine):
    """A status added to the model needs a migration that replaces the check."""
    with migrated_engine.begin() as conn:
        conn.execute(text("ALTER TABLE jobs DROP CONSTRAINT ck_jobs_status"))
        conn.execute(
            text("ALTER TABLE jobs ADD CONSTRAINT ck_jobs_status CHECK (status IN ('new'))")
        )
    manager = MigrationManager(migrated_engine, Base.metadata, MIGRATIONS_DIR)
    diff = manager.comparator.compare_schemas()
    assert [(c.table_name, c.constraint_name, c.change_type) for c in diff.checks_to_change] == [
        ("jobs", "ck_jobs_status", "replace")
    ]
    sql = manager.sql_generator.generate_migration_sql(diff, Base.metadata)
    assert sql[0] == "ALTER TABLE jobs DROP CONSTRAINT IF EXISTS ck_jobs_status;"
    assert sql[1].startswith("ALTER TABLE jobs ADD CONSTRAINT ck_jobs_status CHECK (")
    assert "'no_response'" in sql[1]


def test_split_statements_drops_comments():
    sql = "-- header\nCREATE TABLE a (id INT);\n\n-- note\nCREATE INDEX i ON a (id);\n"
    assert split_statements(sql) == ["CREATE TABLE a (id INT)", "CREATE INDEX i ON a (id)"]
