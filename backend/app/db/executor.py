"""Runs one guarded query as the read-only role.

Three more limits are applied here, whatever the guard said:
- the transaction is READ ONLY
- statement_timeout is set for this transaction
- rows are streamed through a server-side cursor and we stop after max_rows (+1 to know
  whether more existed), so a huge result cannot fill memory
"""

import datetime as dt
import time
from decimal import Decimal

import psycopg

from app.db.connection import connect
from app.db.result import QueryFailed, QueryResult


def to_json_value(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        return value.isoformat()
    return str(value)


def run_query(sql: str, max_rows: int = 1000, timeout_ms: int = 5000) -> QueryResult:
    started = time.perf_counter()
    try:
        with connect() as conn:
            with conn.transaction():
                conn.execute("SET TRANSACTION READ ONLY")
                conn.execute("SELECT set_config('statement_timeout', %s, true)", (str(timeout_ms),))
                with conn.cursor(name="agent_query") as cur:
                    cur.execute(sql)
                    fetched = cur.fetchmany(max_rows + 1)
                    columns = [d.name for d in (cur.description or [])]
    except psycopg.errors.QueryCanceled:
        raise QueryFailed(
            f"The query took longer than {timeout_ms // 1000} seconds and was stopped. "
            "Make it cheaper: filter earlier, aggregate, or select fewer rows."
        ) from None
    except psycopg.errors.InsufficientPrivilege:
        raise QueryFailed("Permission denied. That table or column is not available.") from None
    except psycopg.Error as exc:
        message = getattr(getattr(exc, "diag", None), "message_primary", None) or str(exc)
        raise QueryFailed(message) from None

    truncated = len(fetched) > max_rows
    rows = [[to_json_value(v) for v in row] for row in fetched[:max_rows]]
    return QueryResult(columns, rows, truncated, int((time.perf_counter() - started) * 1000))
