import json

from app.agent.loop import run_agent
from app.agent.models import ToolOutcome
from app.ai.types import AssistantMessage, LLMError, ToolCall

SPECS = [{"type": "function", "function": {"name": "run_sql"}}]


def sql_call(sql, i=0):
    return ToolCall(f"c{i}", "run_sql", {"sql": sql}, json.dumps({"sql": sql}))


class FakeChat:
    """Plays back scripted model replies and records what the model was shown."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.seen = []

    def __call__(self, messages, tools):
        self.seen.append([dict(m) for m in messages])
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class FakeTools:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.sql_seen = []

    def run_sql(self, sql, question):
        self.sql_seen.append(sql)
        return self.outcomes.pop(0)

    def describe_table(self, table, question):
        return ToolOutcome(True, text=f"Table {table}")


def agent(chat, tools, **kw):
    return run_agent("how many orders?", tools, chat, SPECS, "Table orders", "2026-12-06", **kw)


OK_COUNT = ToolOutcome(True, columns=["n"], rows=[[2000]], elapsed_ms=4, sql="SELECT count(*) AS n FROM orders")


def test_runs_query_then_answers():
    chat = FakeChat([AssistantMessage("", [sql_call("SELECT count(*) AS n FROM orders")], "groq"),
                     AssistantMessage("There are 2000 orders.", [], "groq")])
    tools = FakeTools([OK_COUNT])
    result = agent(chat, tools)
    assert result.status == "ok" and result.answer == "There are 2000 orders."
    assert result.sql == "SELECT count(*) AS n FROM orders" and result.rows == [[2000]]
    assert result.llm_calls == 2 and result.provider == "groq"
    assert [s.tool for s in result.steps] == ["run_sql"] and result.steps[0].row_count == 1


def test_model_sees_system_prompt_with_schema_and_date_and_tool_result():
    chat = FakeChat([AssistantMessage("", [sql_call("SELECT 1")]), AssistantMessage("done", [])])
    agent(chat, FakeTools([OK_COUNT]))
    first = chat.seen[0]
    assert first[0]["role"] == "system" and "Table orders" in first[0]["content"] and "2026-12-06" in first[0]["content"]
    second = chat.seen[1]
    assert second[-1]["role"] == "tool" and second[-1]["tool_call_id"] == "c0"
    assert json.loads(second[-1]["content"])["rows"] == [[2000]]
    assert second[-2]["role"] == "assistant" and second[-2]["tool_calls"][0]["function"]["name"] == "run_sql"


def test_error_is_fed_back_and_model_corrects_itself():
    bad = ToolOutcome(False, error='Database error: column "x" does not exist')
    chat = FakeChat([AssistantMessage("", [sql_call("SELECT x FROM orders")]),
                     AssistantMessage("", [sql_call("SELECT count(*) AS n FROM orders")]),
                     AssistantMessage("2000", [])])
    result = agent(chat, FakeTools([bad, OK_COUNT]))
    assert result.status == "ok" and [s.ok for s in result.steps] == [False, True]
    assert chat.seen[1][-1]["content"].startswith("ERROR: Database error")


def test_gives_up_after_too_many_sql_errors():
    bad = ToolOutcome(False, error="Rejected: Only SELECT queries are allowed.")
    chat = FakeChat([AssistantMessage("", [sql_call("DROP TABLE orders", i)]) for i in range(5)])
    result = agent(chat, FakeTools([bad] * 5), max_sql_errors=3)
    assert result.status == "failed" and "3 tries" in result.answer and "Only SELECT" in result.answer
    assert result.llm_calls == 3


def test_stops_at_step_limit():
    chat = FakeChat([AssistantMessage("", [ToolCall("c", "describe_table", {"table": "orders"}, "{}")]) for _ in range(10)])
    result = agent(chat, FakeTools([]), max_steps=3)
    assert result.status == "failed" and "step limit" in result.answer and result.llm_calls == 3


def test_answer_without_any_query_is_ok():
    chat = FakeChat([AssistantMessage("I can only read data, not change it.", [])])
    result = agent(chat, FakeTools([]))
    assert result.status == "ok" and result.steps == [] and result.sql == ""


def test_invalid_tool_arguments_and_unknown_tool_do_not_crash():
    chat = FakeChat([AssistantMessage("", [ToolCall("a", "run_sql", None, "{oops"), ToolCall("b", "hack", {}, "{}")]),
                     AssistantMessage("sorry", [])])
    result = agent(chat, FakeTools([]))
    assert result.status == "ok" and [s.ok for s in result.steps] == [False, False]
    tool_msgs = [m for m in chat.seen[1] if m["role"] == "tool"]
    assert len(tool_msgs) == 2


def test_llm_failure_becomes_error_status():
    result = agent(FakeChat([LLMError("All model providers are unavailable right now.")]), FakeTools([]))
    assert result.status == "error" and "unavailable" in result.answer


def test_long_results_are_cut_for_the_model_but_kept_for_the_user():
    rows = [[i, "x" * 10] for i in range(100)]
    big = ToolOutcome(True, columns=["i", "s"], rows=rows, sql="SELECT i, s FROM t")
    chat = FakeChat([AssistantMessage("", [sql_call("SELECT i, s FROM t")]), AssistantMessage("ok", [])])
    result = agent(chat, FakeTools([big]), preview_rows=10)
    shown = json.loads(chat.seen[1][-1]["content"])
    assert len(shown["rows"]) == 10 and shown["row_count"] == 100 and "first 10 of 100" in shown["note"]
    assert len(result.rows) == 100


def test_on_step_is_called_for_each_step_as_it_happens():
    chat = FakeChat([AssistantMessage("", [sql_call("SELECT 1")]), AssistantMessage("done", [])])
    seen = []
    run_agent("q", FakeTools([OK_COUNT]), chat, SPECS, "Table orders", "2026-12-06", on_step=lambda s: seen.append((s.tool, s.ok)))
    assert seen == [("run_sql", True)]
