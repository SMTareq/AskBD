"""Builds everything the agent needs from the settings. Used by the CLI and the evaluation."""

from dataclasses import dataclass
from datetime import date

from app.agent.loop import ChatFn, run_agent
from app.agent.models import AgentResult
from app.agent.tools import TOOL_SPECS, AgentTools
from app.ai.llm import chat_with_tools
from app.audit import AuditLog
from app.core.config import get_settings
from app.db.connection import connect
from app.db.executor import run_query
from app.db.schema import Table, fetch_schema, render_schema
from app.guard.sql_guard import SqlGuard


@dataclass
class Runtime:
    tables: list[Table]
    tools: AgentTools
    schema_text: str


def build_runtime(audit_path: str | None = None) -> Runtime:
    s = get_settings()
    with connect() as conn:
        tables = fetch_schema(conn, s.enum_max_distinct)
    blocked = {c.strip() for c in s.blocked_columns.split(",") if c.strip()}
    guard = SqlGuard({t.name for t in tables}, blocked)
    tools = AgentTools(tables, guard, run_query, AuditLog(audit_path or s.audit_db_path), s.max_rows, s.statement_timeout_ms)
    return Runtime(tables, tools, render_schema(tables))


def ask(rt: Runtime, question: str, chat: ChatFn = chat_with_tools, on_step=None) -> AgentResult:
    s = get_settings()
    return run_agent(
        question, rt.tools, chat, TOOL_SPECS, rt.schema_text, date.today().isoformat(),
        s.agent_max_steps, s.agent_max_sql_errors, s.model_preview_rows, on_step,
    )
