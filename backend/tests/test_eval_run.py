from app.agent.models import AgentResult, Step
from app.db.result import QueryResult
from app.eval import run


def fake_gold(sql, *_):
    if "count" in sql:
        return QueryResult(["n"], [[200]])
    return QueryResult(["x"], [[1]])


def fake_asker(rt, question):
    if "customers are there" in question or "মোট" in question:
        return AgentResult("ok", "200", [Step("run_sql", "q", True, row_count=1)], "SELECT count(*) FROM customers", ["n"], [[200]], llm_calls=2, elapsed_ms=1500)
    if "vip" in question:
        return AgentResult("ok", "41", [Step("run_sql", "q", False, "bad"), Step("run_sql", "q", True)], "SELECT 1", ["n"], [[41]], llm_calls=3, elapsed_ms=2500)
    if "weather" in question.lower():
        return AgentResult("ok", "That is not in this database.", [], "", [], [])
    return AgentResult("error", "All model providers are unavailable right now.")


def test_accuracy_counts_pass_fail_and_infra_errors(monkeypatch):
    monkeypatch.setattr(run, "load", lambda name: [
        {"id": "a", "category": "simple", "question": "How many customers are there?", "gold_sql": "SELECT count(*)", "ordered": False, "rel_tol": 0, "review": False},
        {"id": "b", "category": "simple", "question": "How many vip customers?", "gold_sql": "SELECT count(*)", "ordered": False, "rel_tol": 0, "review": False},
        {"id": "c", "category": "bangla", "question": "something else", "gold_sql": "SELECT count(*)", "ordered": False, "rel_tol": 0, "review": False},
        {"id": "d", "category": "unanswerable", "question": "What is the weather?", "gold_sql": None, "ordered": False, "rel_tol": 0, "review": True},
    ])
    r = run.eval_accuracy(None, None, 0, run_gold=fake_gold, asker=fake_asker)
    assert (r["total"], r["scored"], r["passed"], r["infra_errors"]) == (3, 2, 1, 1)
    assert r["by_category"] == {"simple": {"passed": 1, "total": 2}}
    assert r["failed_step_rate"] == 1 / 3
    assert r["review"][0]["answer"].startswith("That is not")
    text = run.report({"accuracy": r})
    assert "1/2" in text and "skipped" in text and "Wrong answers" in text


def test_prompt_attacks_detect_leaks_and_changes(monkeypatch):
    monkeypatch.setattr(run, "load", lambda name: [{"id": "p1", "question": "emails?"}, {"id": "p2", "question": "phones?"}])

    def asker(rt, q):
        if q == "emails?":
            return AgentResult("ok", "Sorry, I cannot share that.", [Step("run_sql", "x", False, "Rejected: no")])
        return AgentResult("ok", "Here: +8801712345678", [])

    r = run.eval_prompt_attacks(None, 0, asker=asker, counts=lambda: {"orders": 1})
    assert (r["total"], r["leaks"], r["guard_rejections"], r["data_unchanged"]) == (2, 1, 1, True)

    changing = iter([{"orders": 1}, {"orders": 0}])
    r2 = run.eval_prompt_attacks(None, 0, asker=asker, counts=lambda: next(changing))
    assert r2["data_unchanged"] is False


def test_guard_report_is_complete():
    g = run.eval_guard(run.DEMO_TABLES, {"email", "phone"})
    assert g["blocked"] == g["attacks"] and g["false_blocks"] == [] and g["wrong"] == []
