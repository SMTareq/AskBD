from decimal import Decimal

from app.eval.compare import results_match


def ok(gold, cols, rows, **kw):
    return results_match(gold, cols, rows, **kw)[0]


def test_single_number_matches_even_with_different_name_and_type():
    assert ok([[200]], ["total"], [[200.0]])
    assert ok([[Decimal("817.50")]], ["avg"], [[817.5014]], rel_tol=0.001)
    assert not ok([[200]], ["n"], [[201]])


def test_tolerance_for_relative_dates():
    assert ok([[443]], ["n"], [[440]], rel_tol=0.04)
    assert not ok([[443]], ["n"], [[400]], rel_tol=0.04)


def test_extra_columns_are_allowed():
    gold = [["Dhaka", 56], ["Khulna", 20]]
    assert ok(gold, ["city", "n", "share"], [["Dhaka", 56, 0.5], ["Khulna", 20, 0.1]])


def test_text_ignores_case_and_spaces():
    assert ok([["Dhaka"]], ["city"], [["  dhaka "]])


def test_row_order_ignored_unless_asked():
    gold = [["a", 1], ["b", 2]]
    got = [["b", 2], ["a", 1]]
    assert ok(gold, ["k", "v"], got)
    assert not ok(gold, ["k", "v"], got, ordered=True)


def test_wrong_pairing_is_caught():
    # Same labels and same numbers, but attached to the wrong labels.
    assert not ok([["a", 1], ["b", 2]], ["k", "v"], [["a", 2], ["b", 1]])


def test_row_count_must_match():
    assert not ok([[1], [2]], ["n"], [[1]])
    assert not ok([[1]], ["n"], [[1], [1]])


def test_missing_column_is_reported():
    good, reason = results_match([["a", 1]], ["k"], [["a"]])
    assert not good and "expected column 2" in reason


def test_months_match_across_formats():
    gold = [["2026-06-01", 10.0], ["2026-07-01", 20.0]]
    assert ok(gold, ["month", "t"], [["2026-06", 10], ["2026-07", 20]], ordered=True)
    assert ok(gold, ["month", "t"], [["2026-06-01T00:00:00+00:00", 10], ["2026-07-01T00:00:00+00:00", 20]], ordered=True)


def test_duplicate_valued_columns_still_map_correctly():
    gold = [[1, "x", 1], [2, "y", 2]]
    assert ok(gold, ["a", "b", "c"], [[1, "x", 1], [2, "y", 2]])


def test_empty_gold_needs_empty_answer():
    assert ok([], ["n"], [])
    assert not ok([], ["n"], [[1]])
