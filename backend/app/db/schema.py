"""Reads the database structure and turns it into compact text for the model.

The reader connects as `app_reader`. information_schema only lists columns that
role may see, so hidden columns (customers.email, customers.phone) never reach
the model, and the model can never guess a query against them successfully.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import psycopg

TEXT_TYPES = {"text", "character varying", "character"}

COLUMNS_SQL = """
SELECT table_name, column_name, data_type, is_nullable = 'YES'
FROM information_schema.columns
WHERE table_schema = 'public'
ORDER BY table_name, ordinal_position
"""

# Primary and foreign keys. confkey is NULL for primary keys.
KEYS_SQL = """
SELECT cl.relname, c.contype, a.attname, fcl.relname, fa.attname
FROM pg_constraint c
JOIN pg_class cl ON cl.oid = c.conrelid
JOIN pg_namespace n ON n.oid = cl.relnamespace AND n.nspname = 'public'
CROSS JOIN LATERAL generate_subscripts(c.conkey, 1) AS i
JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[i]
LEFT JOIN pg_class fcl ON fcl.oid = c.confrelid
LEFT JOIN pg_attribute fa ON fa.attrelid = c.confrelid AND fa.attnum = c.confkey[i]
WHERE c.contype IN ('p', 'f')
"""


@dataclass
class Column:
    name: str
    type: str
    nullable: bool
    primary_key: bool = False
    references: str | None = None  # "customers.id"
    values: list[str] | None = None  # allowed values for small text columns


@dataclass
class Table:
    name: str
    columns: list[Column] = field(default_factory=list)
    row_count: int = 0


def fetch_schema(conn: psycopg.Connection, enum_max_distinct: int = 10) -> list[Table]:
    from psycopg import sql

    tables: dict[str, Table] = {}
    for table, column, data_type, nullable in conn.execute(COLUMNS_SQL):
        tables.setdefault(table, Table(table)).columns.append(
            Column(column, data_type, bool(nullable))
        )

    for table, kind, column, ref_table, ref_column in conn.execute(KEYS_SQL):
        t = tables.get(table)
        if t is None:
            continue
        col = next((c for c in t.columns if c.name == column), None)
        if col is None:  # a key column the reader may not see
            continue
        if kind == "p":
            col.primary_key = True
        elif ref_table in tables:
            col.references = f"{ref_table}.{ref_column}"

    for t in tables.values():
        ident = sql.Identifier(t.name)
        row = conn.execute(sql.SQL("SELECT count(*) FROM {}").format(ident)).fetchone()
        t.row_count = row[0] if row else 0

        for col in t.columns:
            if col.type not in TEXT_TYPES or col.primary_key or col.references:
                continue
            query = sql.SQL("SELECT DISTINCT {} FROM {} WHERE {} IS NOT NULL ORDER BY 1 LIMIT {}").format(
                sql.Identifier(col.name), ident, sql.Identifier(col.name), sql.Literal(enum_max_distinct + 1)
            )
            found = [r[0] for r in conn.execute(query)]
            if 0 < len(found) <= enum_max_distinct:
                col.values = found

    return sorted(tables.values(), key=lambda t: t.name)


def render_schema(tables: list[Table]) -> str:
    """Compact text the model reads. One line per column."""
    blocks = []
    for t in tables:
        lines = [f"Table {t.name} ({t.row_count} rows)"]
        for c in t.columns:
            parts = [f"  {c.name} {c.type}"]
            if c.primary_key:
                parts.append("PK")
            if c.references:
                parts.append(f"-> {c.references}")
            if c.nullable:
                parts.append("nullable")
            if c.values:
                parts.append("{" + ", ".join(c.values) + "}")
            lines.append(" ".join(parts))
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def schema_to_dict(tables: list[Table]) -> list[dict]:
    return [
        {
            "name": t.name,
            "row_count": t.row_count,
            "columns": [
                {
                    "name": c.name,
                    "type": c.type,
                    "nullable": c.nullable,
                    "primary_key": c.primary_key,
                    "references": c.references,
                    "values": c.values,
                }
                for c in t.columns
            ],
        }
        for t in tables
    ]
