"""Execution accuracy: does the agent's result hold the same data as the gold query's result?

We compare results, not SQL text, because many different queries are correct.
Rules:
- The agent may return extra columns (a name next to a total). Every gold column must be
  found among its columns.
- Rows are compared as sets of rows unless the question asks for an order.
- Numbers match within a small tolerance; text ignores case and surrounding spaces;
  dates compare by their date part ("2026-06-01T00:00:00+00:00" equals "2026-06-01").
"""

from __future__ import annotations

import itertools
import re
from decimal import Decimal

DATE_RE = re.compile(r"^\d{4}-\d{2}(-\d{2})?")


def norm(value):
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float, Decimal)):
        return float(value)
    text = str(value).strip().lower()
    if DATE_RE.match(text):
        return text[:7] if len(text) in (7,) else text[:10]
    try:
        return float(text.replace(",", ""))
    except ValueError:
        return text


def _same(a, b, rel_tol: float, abs_tol: float = 0.01) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return abs(a - b) <= max(abs_tol, rel_tol * abs(a))
    # A month given as "2026-06" matches a full date in that month.
    if isinstance(a, str) and isinstance(b, str) and DATE_RE.match(a) and DATE_RE.match(b):
        n = min(len(a), len(b))
        return a[:n] == b[:n]
    return a == b


def _key(value):
    if value is None:
        return (2, 0.0, "")
    if isinstance(value, float):
        return (0, value, "")
    return (1, 0.0, str(value))


def _rows_equal(a: list[tuple], b: list[tuple], rel_tol: float) -> bool:
    return len(a) == len(b) and all(
        len(x) == len(y) and all(_same(i, j, rel_tol) for i, j in zip(x, y)) for x, y in zip(a, b)
    )


def _column(rows: list[list], i: int) -> list:
    return [norm(r[i]) for r in rows]


def _column_could_match(gold: list, got: list, rel_tol: float) -> bool:
    if len(gold) != len(got):
        return False
    return all(_same(a, b, rel_tol) for a, b in zip(sorted(gold, key=_key), sorted(got, key=_key)))


def results_match(
    gold_rows: list[list],
    got_columns: list[str],
    got_rows: list[list],
    ordered: bool = False,
    rel_tol: float = 0.0,
) -> tuple[bool, str]:
    """Returns (matches, reason). Gold column names are not needed, only its values."""
    if not gold_rows:
        return (not got_rows, "gold result is empty" if got_rows else "")
    if len(gold_rows) != len(got_rows):
        return False, f"row count differs: expected {len(gold_rows)}, got {len(got_rows)}"

    gold_width = len(gold_rows[0])
    candidates: list[list[int]] = []
    for gi in range(gold_width):
        gold_col = _column(gold_rows, gi)
        options = [
            ci for ci in range(len(got_columns)) if _column_could_match(gold_col, _column(got_rows, ci), rel_tol)
        ]
        if not options:
            return False, f"no column in the answer holds the values of expected column {gi + 1}"
        candidates.append(options)

    gold_norm = [tuple(norm(v) for v in row) for row in gold_rows]
    if not ordered:
        gold_norm.sort(key=lambda r: tuple(_key(v) for v in r))

    # Try the ways of lining expected columns up with answer columns until the rows agree too.
    for mapping in itertools.islice(itertools.product(*candidates), 200):
        if len(set(mapping)) != len(mapping):
            continue
        got_norm = [tuple(norm(row[c]) for c in mapping) for row in got_rows]
        if not ordered:
            got_norm.sort(key=lambda r: tuple(_key(v) for v in r))
        if _rows_equal(gold_norm, got_norm, rel_tol):
            return True, ""
    return False, "the columns hold the right values, but the rows do not line up with the expected result"
