"""The same agent built with LangGraph, for comparison with the hand-written loop in loop.py.

EXPERIMENTAL. Written from the LangGraph docs and not run in the author's environment, so expect
to adjust imports if your installed versions differ. Install first:

    pip install -r requirements-langgraph.txt

It uses the same guard, executor and audit log (through AgentTools), so safety is identical.
Differences from loop.py: it uses only the first configured provider (no fallback), and the step
limit is LangGraph's recursion limit instead of our own counters.

Try it:  python -m app.eval.run --accuracy --engine langgraph --limit 10
"""

from __future__ import annotations

import json
import time
from datetime import date

from app.agent.loop import build_system_prompt
from app.agent.models import AgentResult, Step
from app.agent.runtime import Runtime
from app.ai.llm import configured_providers
from app.ai.types import LLMError, LLMNotConfigured
from app.core.config import get_settings


def ask_langgraph(rt: Runtime, question: str) -> AgentResult:
    from langchain_core.tools import tool
    from langchain_openai import ChatOpenAI
    from langgraph.prebuilt import create_react_agent

    started = time.perf_counter()
    s = get_settings()
    providers = configured_providers()
    if not providers:
        return AgentResult("error", str(LLMNotConfigured("No LLM provider is configured.")))
    p = providers[0]

    result = AgentResult(status="failed", answer="", provider=p.name)

    @tool
    def run_sql(sql: str) -> str:
        """Run one read-only PostgreSQL SELECT query and get the rows back. Only SELECT is allowed."""
        out = rt.tools.run_sql(sql, question)
        result.steps.append(Step("run_sql", sql, out.ok, out.error, len(out.rows) if out.ok else None, out.elapsed_ms or None))
        if not out.ok:
            return "ERROR: " + out.error
        result.sql, result.columns, result.rows, result.truncated = out.sql, out.columns, out.rows, out.truncated
        shown = {"columns": out.columns, "rows": out.rows[: s.model_preview_rows], "row_count": len(out.rows)}
        return json.dumps(shown, ensure_ascii=False, default=str)[:8000]

    @tool
    def describe_table(table: str) -> str:
        """Show the columns of one table and 3 sample rows."""
        out = rt.tools.describe_table(table, question)
        result.steps.append(Step("describe_table", table, out.ok, out.error))
        return out.text if out.ok else "ERROR: " + out.error

    model = ChatOpenAI(model=p.model, api_key=p.api_key, base_url=p.base_url, temperature=0)
    agent = create_react_agent(model, [run_sql, describe_table], prompt=build_system_prompt(rt.schema_text, date.today().isoformat()))
    try:
        state = agent.invoke(
            {"messages": [{"role": "user", "content": question}]},
            config={"recursion_limit": 2 * s.agent_max_steps + 2},
        )
        result.status = "ok"
        result.answer = str(state["messages"][-1].content)
        result.llm_calls = sum(1 for m in state["messages"] if getattr(m, "type", "") == "ai")
    except LLMError as exc:
        result.status, result.answer = "error", str(exc)
    except Exception as exc:  # recursion limit, provider error, ...
        name = type(exc).__name__
        result.status = "failed" if "Recursion" in name else "error"
        result.answer = "I could not finish within the step limit." if result.status == "failed" else f"{name}: {exc}"
    result.elapsed_ms = int((time.perf_counter() - started) * 1000)
    return result
