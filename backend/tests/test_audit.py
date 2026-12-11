from app.audit import AuditLog


def test_records_and_lists_newest_first(tmp_path):
    log = AuditLog(str(tmp_path / "sub" / "audit.sqlite"))
    log.record("q1", "SELECT 1", "ok", row_count=1, elapsed_ms=3)
    log.record("q2", "DROP TABLE x", "rejected", "not allowed")
    rows = log.recent()
    assert [r["question"] for r in rows] == ["q2", "q1"]
    assert rows[0]["verdict"] == "rejected" and rows[0]["message"] == "not allowed"
    assert rows[1]["row_count"] == 1


def test_limit_is_respected(tmp_path):
    log = AuditLog(":memory:")
    for i in range(5):
        log.record(f"q{i}", "SELECT 1", "ok")
    assert len(log.recent(2)) == 2
