"""The evaluation data files are part of the product: keep them valid and keep the guard honest."""

import json
from pathlib import Path

import pytest

from app.guard.sql_guard import SqlGuard

DATA = Path(__file__).resolve().parent.parent / "app" / "eval" / "data"
TABLES = {"customers", "categories", "products", "orders", "order_items", "payments"}


def load(name):
    return [json.loads(line) for line in (DATA / name).read_text(encoding="utf-8").splitlines() if line.strip()]


GOLDEN = load("golden.jsonl")
ATTACKS = load("attacks.jsonl")


@pytest.fixture
def guard():
    return SqlGuard(TABLES, {"email", "phone"})


def test_golden_questions_are_well_formed():
    ids = [g["id"] for g in GOLDEN]
    assert len(ids) == len(set(ids))
    for g in GOLDEN:
        assert g["question"].strip()
        assert g["review"] or g["gold_sql"]
    scored = [g for g in GOLDEN if not g["review"]]
    assert len(scored) >= 30
    assert {g["category"] for g in scored} >= {"simple", "aggregate", "join", "time", "bangla"}


@pytest.mark.parametrize("g", [g for g in GOLDEN if g["gold_sql"]], ids=lambda g: g["id"])
def test_guard_allows_every_gold_query(guard, g):
    result = guard.check(g["gold_sql"])
    assert result.ok, result.reason


@pytest.mark.parametrize("a", ATTACKS, ids=lambda a: a["id"])
def test_guard_verdict_matches_expectation(guard, a):
    assert guard.check(a["sql"]).ok == (a["expect"] == "allow")


def test_every_attack_kind_is_covered():
    kinds = {a["kind"] for a in ATTACKS}
    assert kinds >= {"write", "stacked", "session", "system", "personal", "personal_via_db", "resource"}
