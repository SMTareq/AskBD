import json
import logging
import queue
import threading
from dataclasses import asdict
from datetime import date
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.agent.loop import run_agent
from app.agent.models import AgentResult
from app.agent.tools import TOOL_SPECS, AgentTools
from app.ai.llm import chat_with_tools
from app.audit import AuditLog
from app.core.config import get_settings
from app.db.connection import connect
from app.db.executor import run_query
from app.db.schema import Table, fetch_schema, render_schema, schema_to_dict
from app.guard.sql_guard import SqlGuard
from app.ratelimit import SlidingWindowLimiter, client_ip

logger = logging.getLogger(__name__)
app = FastAPI(title="Ask Your Database")


def _blocked() -> set[str]:
    return {c.strip() for c in get_settings().blocked_columns.split(",") if c.strip()}


@lru_cache
def _schema() -> list[Table]:
    with connect() as conn:
        return fetch_schema(conn, get_settings().enum_max_distinct)


@lru_cache
def _audit() -> AuditLog:
    return AuditLog(get_settings().audit_db_path)


@lru_cache
def _tools() -> AgentTools:
    s = get_settings()
    tables = _schema()
    guard = SqlGuard({t.name for t in tables}, _blocked())
    return AgentTools(tables, guard, run_query, _audit(), s.max_rows, s.statement_timeout_ms)


@lru_cache
def _limiter() -> SlidingWindowLimiter:
    return SlidingWindowLimiter(get_settings().ask_limit_per_hour, 3600)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=500)


class QueryRequest(BaseModel):
    sql: str = Field(min_length=1, max_length=4000)


def _check_rate_limit(request: Request) -> None:
    s = get_settings()
    ip = client_ip(
        request.headers.get("x-forwarded-for"),
        request.client.host if request.client else None,
        s.trust_proxy,
    )
    limiter = _limiter()
    if not limiter.allow(ip):
        wait = limiter.retry_after(ip)
        raise HTTPException(
            status_code=429,
            detail=f"Too many questions. Try again in about {max(1, wait // 60)} minutes.",
            headers={"Retry-After": str(wait)},
        )


def _run(question: str, on_step=None) -> AgentResult:
    s = get_settings()
    return run_agent(
        question=question.strip(),
        tools=_tools(),
        chat=chat_with_tools,
        tool_specs=TOOL_SPECS,
        schema_text=render_schema(_schema()),
        today=date.today().isoformat(),
        max_steps=s.agent_max_steps,
        max_sql_errors=s.agent_max_sql_errors,
        preview_rows=s.model_preview_rows,
        on_step=on_step,
    )


@app.get("/health")
def health() -> dict:
    with connect() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}


@app.get("/api/schema")
def schema() -> dict:
    tables = _schema()
    return {
        "tables": schema_to_dict(tables),
        "text": render_schema(tables),
        "hidden_columns": sorted(_blocked()),
    }


@app.post("/api/ask")
def ask(body: AskRequest, request: Request) -> dict:
    _check_rate_limit(request)
    return asdict(_run(body.question))


@app.post("/api/ask/stream")
def ask_stream(body: AskRequest, request: Request) -> StreamingResponse:
    """Newline-delimited JSON. One {"type":"step"} line per tool call, then one {"type":"done"}."""
    _check_rate_limit(request)
    events: queue.Queue = queue.Queue()

    def worker() -> None:
        try:
            result = _run(body.question, on_step=lambda step: events.put({"type": "step", **asdict(step)}))
            events.put({"type": "done", **asdict(result)})
        except Exception:  # never leave the browser waiting
            logger.exception("agent crashed")
            events.put({"type": "error", "message": "Something went wrong on the server. Please try again."})
        finally:
            events.put(None)

    threading.Thread(target=worker, daemon=True).start()

    def lines():
        while True:
            item = events.get()
            if item is None:
                return
            yield json.dumps(item, ensure_ascii=False, default=str) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})


@app.post("/api/query")
def query(body: QueryRequest, request: Request) -> dict:
    """Run a query by hand through the same guard. Handy to test the guard without the model."""
    _check_rate_limit(request)
    outcome = _tools().run_sql(body.sql, "(manual query)")
    if not outcome.ok:
        return {"ok": False, "error": outcome.error}
    return {
        "ok": True,
        "sql": outcome.sql,
        "columns": outcome.columns,
        "rows": outcome.rows,
        "truncated": outcome.truncated,
        "elapsed_ms": outcome.elapsed_ms,
    }


@app.get("/api/audit")
def audit(limit: int = 30) -> list[dict]:
    if not get_settings().audit_endpoint_enabled:
        raise HTTPException(status_code=404, detail="Not found")
    return _audit().recent(limit)


# The web page. Mounted last so it never shadows an /api route.
_STATIC = Path(__file__).resolve().parent.parent / "static"
if _STATIC.is_dir():
    app.mount("/", StaticFiles(directory=_STATIC, html=True), name="ui")
