"""SQL Generator: PostgreSQL DDL for schema differences."""

from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKeyConstraint,
    Index,
    MetaData,
    Table,
    UniqueConstraint,
)
from sqlalchemy.engine import Dialect
from sqlalchemy.sql.elements import ClauseElement

from migrations.schema_comparator import (
    CheckDifference,
    ColumnDifference,
    IndexDifference,
    SchemaDiff,
)

INTEGER_TYPES = {"INTEGER", "BIGINT", "SMALLINT"}


class SQLGenerator:
    def __init__(self, dialect: Dialect) -> None:
        self.dialect = dialect
        self.preparer = dialect.identifier_preparer

    def q(self, name: str) -> str:
        """Quote an identifier only when PostgreSQL needs it."""
        return self.preparer.quote(str(name))

    def generate_migration_sql(self, diff: SchemaDiff, metadata: MetaData) -> list[str]:
        """Order: CREATE TABLE (+ its indexes), ADD COLUMN, ALTER COLUMN, CREATE INDEX, CHECK."""
        statements: list[str] = []

        for table_diff in diff.tables_to_add:
            table = metadata.tables[table_diff.table_name]
            statements.append(self.create_table(table))
            statements.extend(self.create_index(i) for i in table.indexes)

        for col_diff in diff.columns_to_add:
            col = metadata.tables[col_diff.table_name].columns[col_diff.column_name]
            statements.append(self.add_column(col_diff.table_name, col))

        for col_diff in diff.columns_to_modify:
            col = metadata.tables[col_diff.table_name].columns[col_diff.column_name]
            statements.extend(self.modify_column(col_diff, col))

        for idx_diff in diff.indexes_to_add:
            statements.append(self.create_index_from_diff(idx_diff))

        for check_diff in diff.checks_to_change:
            statements.extend(self.replace_check(check_diff, metadata))

        return statements

    def replace_check(self, check: CheckDifference, metadata: MetaData) -> list[str]:
        """Drop and add again in one migration (applied in one transaction)."""
        table = metadata.tables[check.table_name]
        [constraint] = [
            c for c in table.constraints
            if isinstance(c, CheckConstraint) and str(c.name) == check.constraint_name
        ]  # fmt: skip
        name, table_sql = self.q(check.constraint_name), self.q(check.table_name)
        return [
            f"ALTER TABLE {table_sql} DROP CONSTRAINT IF EXISTS {name};",
            f"ALTER TABLE {table_sql} ADD {self.constraint_definition(constraint)};",
        ]

    # ── tables ──

    def create_table(self, table: Table) -> str:
        parts = [self.column_definition(col) for col in table.columns]

        pk_cols = [self.q(c.name) for c in table.primary_key.columns]
        if pk_cols:
            name = table.primary_key.name
            prefix = f"CONSTRAINT {self.q(name)} " if name else ""
            parts.append(f"{prefix}PRIMARY KEY ({', '.join(pk_cols)})")

        for constraint in sorted(table.constraints, key=lambda c: str(c.name or "")):
            sql = self.constraint_definition(constraint)
            if sql:
                parts.append(sql)

        body = ",\n  ".join(parts)
        return f"CREATE TABLE IF NOT EXISTS {self.q(table.name)} (\n  {body}\n);"

    def constraint_definition(self, constraint: Any) -> str | None:
        name = f"CONSTRAINT {self.q(constraint.name)} " if constraint.name else ""
        if isinstance(constraint, UniqueConstraint):
            cols = ", ".join(self.q(c.name) for c in constraint.columns)
            return f"{name}UNIQUE ({cols})"
        if isinstance(constraint, CheckConstraint):
            return f"{name}CHECK ({self.sql_text(constraint.sqltext)})"
        if isinstance(constraint, ForeignKeyConstraint):
            local = ", ".join(self.q(c.name) for c in constraint.columns)
            remote_table = constraint.elements[0].column.table.name
            remote = ", ".join(self.q(e.column.name) for e in constraint.elements)
            sql = f"{name}FOREIGN KEY ({local}) REFERENCES {self.q(remote_table)} ({remote})"
            if constraint.ondelete:
                sql += f" ON DELETE {constraint.ondelete}"
            return sql
        return None

    # ── columns ──

    def add_column(self, table_name: str, col: Column[Any]) -> str:
        definition = self.column_definition(col)
        return f"ALTER TABLE {self.q(table_name)} ADD COLUMN IF NOT EXISTS {definition};"

    def modify_column(self, col_diff: ColumnDifference, col: Column[Any]) -> list[str]:
        table, name = self.q(col_diff.table_name), self.q(col.name)
        statements = []
        if col_diff.type_changed:
            new_type = self.type_sql(col)
            statements.append(
                f"ALTER TABLE {table} ALTER COLUMN {name} TYPE {new_type} USING {name}::{new_type};"
            )
        if col_diff.nullable_changed:
            action = "DROP NOT NULL" if col.nullable else "SET NOT NULL"
            statements.append(f"ALTER TABLE {table} ALTER COLUMN {name} {action};")
        return statements

    def column_definition(self, col: Column[Any]) -> str:
        parts = [self.q(col.name), self.type_sql(col)]
        if self.is_identity(col):
            parts.append("GENERATED BY DEFAULT AS IDENTITY")
        parts.append("NULL" if col.nullable else "NOT NULL")
        if col.server_default is not None:
            parts.append(f"DEFAULT {self.default_sql(col.server_default.arg)}")  # type: ignore[attr-defined]
        return " ".join(parts)

    def type_sql(self, col: Column[Any]) -> str:
        return col.type.compile(dialect=self.dialect)

    def is_identity(self, col: Column[Any]) -> bool:
        """Single integer primary key without a foreign key gets an identity."""
        table_pk = col.table.primary_key.columns
        return (
            col.primary_key
            and len(table_pk) == 1
            and not col.foreign_keys
            and col.autoincrement in (True, "auto")
            and self.type_sql(col).upper() in INTEGER_TYPES
        )

    def default_sql(self, arg: Any) -> str:
        if isinstance(arg, str):
            return "'" + arg.replace("'", "''") + "'"
        return self.sql_text(arg)

    def sql_text(self, clause: Any) -> str:
        if isinstance(clause, ClauseElement):
            return str(clause.compile(dialect=self.dialect, compile_kwargs={"literal_binds": True}))
        return str(clause)

    # ── indexes ──

    def create_index(self, index: Index) -> str:
        cols = [c.name for c in index.columns]
        return self._index_sql(str(index.name), index.table.name, cols, bool(index.unique))  # type: ignore[union-attr]

    def create_index_from_diff(self, idx: IndexDifference) -> str:
        return self._index_sql(idx.index_name, idx.table_name, idx.columns, idx.unique)

    def _index_sql(self, name: str, table: str, columns: list[str], unique: bool) -> str:
        kind = "UNIQUE INDEX" if unique else "INDEX"
        cols = ", ".join(self.q(c) for c in columns)
        return f"CREATE {kind} IF NOT EXISTS {self.q(name)} ON {self.q(table)} ({cols});"
