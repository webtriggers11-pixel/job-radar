"""Schema Comparator: compares SQLAlchemy models with the live PostgreSQL schema.

Never reports drops as changes, so a migration never deletes data by itself.
"""

import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import CheckConstraint, MetaData, inspect
from sqlalchemy.engine import Engine
from sqlalchemy.types import TypeEngine


@dataclass
class ColumnDifference:
    table_name: str
    column_name: str
    change_type: str  # 'add', 'modify'
    model_type: Any = None
    db_type: Any = None
    type_changed: bool = False
    nullable_changed: bool = False


@dataclass
class TableDifference:
    table_name: str
    change_type: str  # 'add', 'drop'


@dataclass
class IndexDifference:
    table_name: str
    index_name: str
    change_type: str  # 'add'
    columns: list[str] = field(default_factory=list)
    unique: bool = False


@dataclass
class CheckDifference:
    table_name: str
    constraint_name: str
    change_type: str  # 'add' or 'replace'


# 'applied', 'it''s': the quoted values in a check such as status IN (...).
LITERAL = re.compile(r"'((?:[^']|'')*)'")


def check_values(sql: str) -> set[str]:
    return set(LITERAL.findall(sql))


@dataclass
class SchemaDiff:
    tables_to_add: list[TableDifference] = field(default_factory=list)
    tables_to_drop: list[TableDifference] = field(default_factory=list)
    columns_to_add: list[ColumnDifference] = field(default_factory=list)
    columns_to_modify: list[ColumnDifference] = field(default_factory=list)
    columns_to_drop: list[ColumnDifference] = field(default_factory=list)
    indexes_to_add: list[IndexDifference] = field(default_factory=list)
    checks_to_change: list[CheckDifference] = field(default_factory=list)

    def has_changes(self) -> bool:
        # Drops are reported for information only; they are never generated.
        return bool(
            self.tables_to_add
            or self.columns_to_add
            or self.columns_to_modify
            or self.indexes_to_add
            or self.checks_to_change
        )


IGNORED_TABLES = {"schema_migrations"}


class SchemaComparator:
    def __init__(self, engine: Engine, metadata: MetaData) -> None:
        self.engine = engine
        self.metadata = metadata

    def _type_str(self, col_type: TypeEngine[Any]) -> str:
        return col_type.compile(dialect=self.engine.dialect).upper().replace(" ", "")

    def compare_schemas(self) -> SchemaDiff:
        inspector = inspect(self.engine)
        db_tables = set(inspector.get_table_names()) - IGNORED_TABLES
        model_tables = set(self.metadata.tables.keys())
        diff = SchemaDiff()

        # Keep FK-dependency order so referenced tables are created first.
        for table in self.metadata.sorted_tables:
            if table.name not in db_tables:
                diff.tables_to_add.append(TableDifference(table.name, "add"))

        for name in sorted(db_tables - model_tables):
            diff.tables_to_drop.append(TableDifference(name, "drop"))

        for table_name in sorted(model_tables & db_tables):
            self._compare_table(inspector, table_name, diff)

        return diff

    def _compare_table(self, inspector: Any, table_name: str, diff: SchemaDiff) -> None:
        model_table = self.metadata.tables[table_name]
        db_columns = {c["name"]: c for c in inspector.get_columns(table_name)}

        for col in model_table.columns:
            db_col = db_columns.get(col.name)
            if db_col is None:
                diff.columns_to_add.append(
                    ColumnDifference(table_name, col.name, "add", model_type=col.type)
                )
                continue
            type_changed = self._type_str(col.type) != self._type_str(db_col["type"])
            nullable_changed = bool(col.nullable) != bool(db_col["nullable"])
            if type_changed or nullable_changed:
                diff.columns_to_modify.append(
                    ColumnDifference(
                        table_name,
                        col.name,
                        "modify",
                        model_type=col.type,
                        db_type=db_col["type"],
                        type_changed=type_changed,
                        nullable_changed=nullable_changed,
                    )
                )

        for col_name in sorted(set(db_columns) - {c.name for c in model_table.columns}):
            diff.columns_to_drop.append(ColumnDifference(table_name, col_name, "drop"))

        self._compare_checks(inspector, table_name, diff)

        db_indexes = {i["name"] for i in inspector.get_indexes(table_name)}
        for idx in model_table.indexes:
            if idx.name and idx.name not in db_indexes:
                diff.indexes_to_add.append(
                    IndexDifference(
                        table_name,
                        str(idx.name),
                        "add",
                        columns=[c.name for c in idx.columns],
                        unique=bool(idx.unique),
                    )
                )

    def _compare_checks(self, inspector: Any, table_name: str, diff: SchemaDiff) -> None:
        """Named checks that list allowed values (status IN (...)): new or changed values.

        PostgreSQL rewrites the check text, so only the quoted values are compared.
        Checks without quoted values are compared by name only.
        """
        db_checks = {c["name"]: c["sqltext"] for c in inspector.get_check_constraints(table_name)}
        for constraint in self.metadata.tables[table_name].constraints:
            if not isinstance(constraint, CheckConstraint) or not constraint.name:
                continue
            name = str(constraint.name)
            if name not in db_checks:
                diff.checks_to_change.append(CheckDifference(table_name, name, "add"))
                continue
            model_values = check_values(str(constraint.sqltext))
            if model_values and model_values != check_values(db_checks[name]):
                diff.checks_to_change.append(CheckDifference(table_name, name, "replace"))
