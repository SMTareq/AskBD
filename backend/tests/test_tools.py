from app.agent.tools import AgentTools
from app.audit import AuditLog
from app.db.result import QueryFailed, QueryResult
from app.db.schema import Column, Table
from app.guard.sql_guard import SqlGuard

TABLES = [
    Table("orders", [Column("id", "integer", False, primary_key=True), Column("total", "numeric", False)], 3),
    Table("customers", [Column("id", "integer", False, primary_key=True), Column("name", "text", False)], 2),
]


def make(executor):
    audit = AuditLog(":memory:")
    guard = SqlGuard({t.name for t in TABLES}, {"email"})
    return AgentTools(TABLES, guard, executor, audit, 1000, 5000), audit


def test_rejected_query_never_reaches_database():
    calls = []
    tools, audit = make(lambda *a: calls.append(a))
    out = tools.run_sql("DROP TABLE orders", "q")
    assert not out.ok and out.error.startswith("Rejected:")
    assert calls == []
    assert audit.recent()[0]["verdict"] == "rejected"


def test_executor_gets_the_cleaned_query_and_limits():
    seen = {}

    def executor(sql, max_rows, timeout_ms):
        seen.update(sql=sql, max_rows=max_rows, timeout_ms=timeout_ms)
        return QueryResult(["n"], [[3]], False, 4)

    tools, audit = make(executor)
    out = tools.run_sql("SELECT count(*) AS n FROM orders; -- done", "how many")
    assert out.ok and out.rows == [[3]]
    assert seen == {"sql": "SELECT count(*) AS n FROM orders", "max_rows": 1000, "timeout_ms": 5000}
    row = audit.recent()[0]
    assert row["verdict"] == "ok" and row["row_count"] == 1 and row["question"] == "how many"


def test_database_error_is_returned_to_the_model_and_logged():
    def executor(*_):
        raise QueryFailed('column "x" does not exist')

    tools, audit = make(executor)
    out = tools.run_sql("SELECT x FROM orders", "q")
    assert not out.ok and 'column "x" does not exist' in out.error
    assert audit.recent()[0]["verdict"] == "error"


def test_describe_table_names_columns_and_shows_samples():
    seen = []

    def executor(sql, *_):
        seen.append(sql)
        return QueryResult(["id", "name"], [[1, "Rahim Khan"]], False, 1)

    tools, _ = make(executor)
    out = tools.describe_table("Customers", "q")
    assert out.ok
    assert seen == ['SELECT "id", "name" FROM "customers" LIMIT 3']
    assert "Table customers" in out.text and "Rahim Khan" in out.text


def test_describe_unknown_table():
    tools, _ = make(lambda *a: None)
    out = tools.describe_table("secrets", "q")
    assert not out.ok and "orders" in out.error
