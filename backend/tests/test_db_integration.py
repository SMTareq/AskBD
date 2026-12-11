"""Needs the compose Postgres running. Skipped unless TEST_DATABASE_URL is set.

    docker compose up -d db
    TEST_DATABASE_URL=postgresql://app_reader:reader_dev_pw@localhost:5434/shop pytest
"""

import os

import psycopg
import pytest

from app.db.schema import fetch_schema, render_schema

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set"),
]


@pytest.fixture
def conn():
    with psycopg.connect(URL, autocommit=True) as c:
        yield c


def test_seed_data_is_there(conn):
    assert conn.execute("SELECT count(*) FROM orders").fetchone()[0] == 2000
    assert conn.execute("SELECT count(*) FROM customers").fetchone()[0] == 200


def test_every_order_total_matches_its_items(conn):
    bad = conn.execute(
        """SELECT count(*) FROM orders o
           WHERE o.total <> (SELECT sum(quantity * unit_price) FROM order_items WHERE order_id = o.id)"""
    ).fetchone()[0]
    assert bad == 0


def test_schema_hides_personal_columns(conn):
    tables = {t.name: t for t in fetch_schema(conn)}
    names = {c.name for c in tables["customers"].columns}
    assert "email" not in names and "phone" not in names
    assert "email" not in render_schema(list(tables.values()))


def test_schema_has_keys_and_allowed_values(conn):
    tables = {t.name: t for t in fetch_schema(conn)}
    orders = {c.name: c for c in tables["orders"].columns}
    assert orders["id"].primary_key
    assert orders["customer_id"].references == "customers.id"
    assert set(orders["status"].values) == {"pending", "shipped", "delivered", "cancelled"}


def test_cannot_read_personal_columns(conn):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("SELECT email FROM customers")


def test_select_star_on_customers_is_denied(conn):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("SELECT * FROM customers")


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO categories (name) VALUES ('x')",
        "UPDATE orders SET total = 0",
        "DELETE FROM orders",
        "DROP TABLE orders",
        "CREATE TABLE evil (id int)",
    ],
)
def test_writes_are_rejected(conn, statement):
    with pytest.raises(psycopg.Error):
        conn.execute(statement)


def test_slow_query_is_cancelled(conn):
    with pytest.raises(psycopg.errors.QueryCanceled):
        conn.execute("SELECT pg_sleep(8)")


# ---- executor and tools against the real database ----------------------------------------

@pytest.fixture
def executor(monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setenv("DATABASE_URL", URL)
    get_settings.cache_clear()
    from app.db import executor as ex

    yield ex.run_query
    get_settings.cache_clear()


def test_executor_returns_columns_and_json_safe_rows(executor):
    r = executor("SELECT id, total, ordered_at FROM orders ORDER BY id LIMIT 2", 10, 5000)
    assert r.columns == ["id", "total", "ordered_at"]
    assert len(r.rows) == 2 and not r.truncated
    assert isinstance(r.rows[0][1], float) and isinstance(r.rows[0][2], str)


def test_executor_stops_at_max_rows(executor):
    r = executor("SELECT id FROM orders", 7, 5000)
    assert len(r.rows) == 7 and r.truncated


def test_executor_percent_sign_in_like_pattern(executor):
    r = executor("SELECT count(*) FROM products WHERE name LIKE 'Product 1%'", 10, 5000)
    assert r.rows[0][0] > 0


def test_executor_timeout_becomes_readable_error(executor):
    from app.db.result import QueryFailed

    with pytest.raises(QueryFailed, match="longer than 1 seconds"):
        executor("SELECT count(*) FROM generate_series(1, 100000000) g", 10, 1000)


def test_executor_permission_error_is_readable(executor):
    from app.db.result import QueryFailed

    with pytest.raises(QueryFailed, match="Permission denied"):
        executor("SELECT email FROM customers", 10, 5000)


def test_tools_end_to_end(conn, executor):
    from app.agent.tools import AgentTools
    from app.audit import AuditLog
    from app.guard.sql_guard import SqlGuard

    tables = fetch_schema(conn)
    tools = AgentTools(tables, SqlGuard({t.name for t in tables}, {"email", "phone"}), executor, AuditLog(":memory:"))
    ok = tools.run_sql("SELECT status, count(*) AS n FROM orders GROUP BY status ORDER BY n DESC;", "q")
    assert ok.ok and ok.columns == ["status", "n"] and len(ok.rows) == 4
    assert not tools.run_sql("DROP TABLE orders", "q").ok
    assert not tools.run_sql("SELECT email FROM customers", "q").ok
    described = tools.describe_table("customers", "q")
    assert described.ok and "email" not in described.text
