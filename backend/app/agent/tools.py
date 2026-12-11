"""The two tools the model can call, wired to the guard, the executor and the audit log."""

from collections.abc import Callable

from app.agent.models import ToolOutcome
from app.audit import AuditLog
from app.db.result import QueryFailed, QueryResult
from app.db.schema import Table, render_schema
from app.guard.sql_guard import SqlGuard

TOOL_SPECS = [
    {
        "type": "function",
        "function": {
            "name": "run_sql",
            "description": (
                "Run one read-only PostgreSQL SELECT query and get the rows back. "
                "Only SELECT (or WITH ... SELECT) is allowed. Returns an error message if the query "
                "is rejected or fails; read it and send a corrected query."
            ),
            "parameters": {
                "type": "object",
                "properties": {"sql": {"type": "string", "description": "A single SELECT statement."}},
                "required": ["sql"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "describe_table",
            "description": "Show the columns of one table and 3 sample rows, to see how values are written.",
            "parameters": {
                "type": "object",
                "properties": {"table": {"type": "string", "description": "Table name."}},
                "required": ["table"],
            },
        },
    },
]

Executor = Callable[[str, int, int], QueryResult]


class AgentTools:
    def __init__(
        self,
        tables: list[Table],
        guard: SqlGuard,
        executor: Executor,
        audit: AuditLog,
        max_rows: int = 1000,
        timeout_ms: int = 5000,
    ) -> None:
        self.tables = {t.name: t for t in tables}
        self.guard = guard
        self.executor = executor
        self.audit = audit
        self.max_rows = max_rows
        self.timeout_ms = timeout_ms

    def run_sql(self, sql: str, question: str) -> ToolOutcome:
        verdict = self.guard.check(sql)
        if not verdict.ok:
            self.audit.record(question, sql, "rejected", verdict.reason)
            return ToolOutcome(False, error=f"Rejected: {verdict.reason}")
        try:
            result = self.executor(verdict.sql, self.max_rows, self.timeout_ms)
        except QueryFailed as exc:
            self.audit.record(question, verdict.sql, "error", str(exc))
            return ToolOutcome(False, error=f"Database error: {exc}")
        self.audit.record(
            question, verdict.sql, "ok", "truncated" if result.truncated else "", len(result.rows), result.elapsed_ms
        )
        return ToolOutcome(
            True,
            columns=result.columns,
            rows=result.rows,
            truncated=result.truncated,
            elapsed_ms=result.elapsed_ms,
            sql=verdict.sql,
        )

    def describe_table(self, table: str, question: str) -> ToolOutcome:
        t = self.tables.get((table or "").strip().lower())
        if t is None:
            return ToolOutcome(False, error=f"Unknown table '{table}'. Tables: {', '.join(sorted(self.tables))}.")
        # Name the visible columns: SELECT * would be denied on tables with hidden columns.
        cols = ", ".join('"' + c.name.replace('"', '""') + '"' for c in t.columns)
        sample = self.run_sql(f'SELECT {cols} FROM "{t.name}" LIMIT 3', question)
        if not sample.ok:
            return sample
        lines = [render_schema([t]), "", "Sample rows:"]
        lines += [str(dict(zip(sample.columns, row))) for row in sample.rows]
        return ToolOutcome(True, text="\n".join(lines), sql=sample.sql)
