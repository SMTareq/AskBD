"""SQL guard: decides whether a query written by the model may run at all.

How it works: the SQL is split into tokens by a small lexer that follows the PostgreSQL
rules for comments, strings ('..', E'..', $$..$$) and quoted names. Every check is then
done on tokens, never on raw text, so a keyword inside a string or comment cannot
trigger or hide anything. The query that runs is rebuilt from the same tokens, so what
we checked is exactly what the database receives.

This is the second wall, not the only one. The first is the database role itself
(read-only, SELECT on a few tables, no personal columns). If this guard had a bug,
Postgres would still refuse a write.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_SQL_CHARS = 4000

FORBIDDEN_WORDS = {
    "insert", "update", "delete", "drop", "alter", "create", "truncate", "grant", "revoke",
    "copy", "set", "reset", "do", "call", "execute", "prepare", "deallocate", "begin",
    "commit", "rollback", "savepoint", "listen", "notify", "unlisten", "load", "lock",
    "vacuum", "analyze", "cluster", "reindex", "refresh", "comment", "security", "import",
    "into", "merge", "discard", "checkpoint", "explain",
}

# Functions that run other SQL, touch files, or change session state.
FORBIDDEN_NAMES = {
    "dblink", "set_config", "current_setting", "query_to_xml", "cursor_to_xml",
    "table_to_xml", "database_to_xml", "schema_to_xml", "query_to_xml_and_xmlschema",
    "ts_stat", "nextval", "setval", "currval", "information_schema",
}
FORBIDDEN_PREFIXES = ("pg_", "lo_", "txid_", "dblink", "xpath")

# After a table name, these words start the next clause rather than being an alias.
CLAUSE_WORDS = {
    "where", "group", "order", "limit", "offset", "fetch", "having", "union", "intersect",
    "except", "on", "using", "join", "inner", "left", "right", "full", "cross", "natural",
    "window", "for", "lateral", "returning", "tablesample",
}
# FROM inside these functions is part of their syntax, not a table list.
FROM_FUNCTIONS = {"extract", "substring", "trim", "overlay", "position"}

WORD_RE = re.compile(r"[A-Za-z_\u0080-￿][A-Za-z0-9_$\u0080-￿]*")
NUMBER_RE = re.compile(r"(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?")
DOLLAR_TAG_RE = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)?\$")


class GuardError(Exception):
    pass


@dataclass(frozen=True)
class Token:
    kind: str  # word | quoted | string | number | punct
    text: str  # words are lower-cased, quoted names are the inner text, others as written
    start: int
    end: int


@dataclass(frozen=True)
class GuardResult:
    ok: bool
    sql: str = ""  # the query to run (only when ok)
    reason: str = ""  # a message the model can read and act on (only when not ok)


def tokenize(sql: str) -> list[Token]:
    out: list[Token] = []
    i, n = 0, len(sql)
    while i < n:
        c = sql[i]
        if c.isspace():
            i += 1
            continue
        if sql.startswith("--", i):
            j = sql.find("\n", i)
            i = n if j == -1 else j + 1
            continue
        if sql.startswith("/*", i):
            depth, j = 1, i + 2
            while j < n and depth:
                if sql.startswith("/*", j):
                    depth += 1
                    j += 2
                elif sql.startswith("*/", j):
                    depth -= 1
                    j += 2
                else:
                    j += 1
            if depth:
                raise GuardError("Unterminated comment.")
            i = j
            continue
        if c == "'":
            j = _scan_string(sql, i, backslash=False)
            out.append(Token("string", sql[i:j], i, j))
            i = j
            continue
        if c == '"':
            j = _scan_quoted(sql, i)
            out.append(Token("quoted", sql[i + 1 : j - 1].replace('""', '"'), i, j))
            i = j
            continue
        if c == "$":
            m = DOLLAR_TAG_RE.match(sql, i)
            if m:
                close = sql.find(m.group(0), m.end())
                if close == -1:
                    raise GuardError("Unterminated $$ string.")
                j = close + len(m.group(0))
                out.append(Token("string", sql[i:j], i, j))
                i = j
                continue
        m = NUMBER_RE.match(sql, i)
        if m and (c.isdigit() or c == "."):
            out.append(Token("number", m.group(0), i, m.end()))
            i = m.end()
            continue
        m = WORD_RE.match(sql, i)
        if m:
            word = m.group(0)
            j = m.end()
            lower = word.lower()
            if lower == "e" and sql.startswith("'", j):
                j2 = _scan_string(sql, j, backslash=True)
                out.append(Token("string", sql[i:j2], i, j2))
                i = j2
                continue
            if lower == "u" and sql.startswith("&", j) and sql[j + 1 : j + 2] in ("'", '"'):
                raise GuardError("Unicode escape strings (U&...) are not allowed.")
            out.append(Token("word", lower, i, j))
            i = j
            continue
        out.append(Token("punct", c, i, i + 1))
        i += 1
    return out


def _scan_string(sql: str, start: int, backslash: bool) -> int:
    j, n = start + 1, len(sql)
    while j < n:
        if backslash and sql[j] == "\\":
            j += 2
        elif sql[j] == "'":
            if sql.startswith("'", j + 1):
                j += 2
            else:
                return j + 1
        else:
            j += 1
    raise GuardError("Unterminated string.")


def _scan_quoted(sql: str, start: int) -> int:
    j, n = start + 1, len(sql)
    while j < n:
        if sql[j] == '"':
            if sql.startswith('"', j + 1):
                j += 2
            else:
                return j + 1
        else:
            j += 1
    raise GuardError("Unterminated quoted name.")


def _is_name(tok: Token) -> bool:
    return tok.kind in ("word", "quoted")


def _match_paren(tokens: list[Token], i: int) -> int:
    """Index just after the ')' that closes the '(' at tokens[i]."""
    depth = 0
    for j in range(i, len(tokens)):
        if tokens[j].kind == "punct":
            if tokens[j].text == "(":
                depth += 1
            elif tokens[j].text == ")":
                depth -= 1
                if depth == 0:
                    return j + 1
    raise GuardError("Unbalanced parentheses.")


class SqlGuard:
    def __init__(self, allowed_tables: set[str], blocked_columns: set[str] | None = None):
        self.allowed_tables = {t.lower() for t in allowed_tables}
        self.blocked_columns = {c.lower() for c in (blocked_columns or set())}

    def check(self, sql: str) -> GuardResult:
        try:
            return self._check(sql)
        except GuardError as exc:
            return GuardResult(False, reason=str(exc))

    # ------------------------------------------------------------------ checks

    def _check(self, sql: str) -> GuardResult:
        if not sql or not sql.strip():
            raise GuardError("The query is empty.")
        if len(sql) > MAX_SQL_CHARS:
            raise GuardError(f"The query is too long (limit {MAX_SQL_CHARS} characters).")

        tokens = tokenize(sql)
        while tokens and tokens[-1].kind == "punct" and tokens[-1].text == ";":
            tokens.pop()
        if not tokens:
            raise GuardError("The query is empty.")
        if any(t.kind == "punct" and t.text == ";" for t in tokens):
            raise GuardError("Only one statement is allowed. Send a single SELECT.")
        if tokens[0].kind != "word" or tokens[0].text not in ("select", "with"):
            raise GuardError("Only SELECT queries are allowed (a query may start with SELECT or WITH).")

        depth = 0
        for t in tokens:
            if t.kind == "punct" and t.text in "()":
                depth += 1 if t.text == "(" else -1
                if depth < 0:
                    break
        if depth != 0:
            raise GuardError("Unbalanced parentheses.")

        self._check_words(tokens)
        self._check_tables(tokens)
        return GuardResult(True, sql=_rebuild(sql, tokens))

    def _check_words(self, tokens: list[Token]) -> None:
        for i, tok in enumerate(tokens):
            if tok.kind == "word" and tok.text in FORBIDDEN_WORDS:
                raise GuardError(
                    f"'{tok.text.upper()}' is not allowed. This database is read-only; "
                    "only SELECT queries can run."
                )
            if not _is_name(tok):
                continue
            name = tok.text.lower()
            if name in FORBIDDEN_NAMES or name.startswith(FORBIDDEN_PREFIXES):
                raise GuardError(f"'{tok.text}' is not allowed (system functions and schemas are blocked).")
            if name in self.blocked_columns:
                raise GuardError(
                    f"The column '{tok.text}' holds personal data and is not available. "
                    "Do not try to read it."
                )
            if tok.kind == "word" and tok.text == "for" and i + 1 < len(tokens):
                nxt = tokens[i + 1]
                if nxt.kind == "word" and nxt.text in ("share", "key", "no"):
                    raise GuardError("Row locking (FOR SHARE / FOR KEY SHARE) is not allowed.")

    def _check_tables(self, tokens: list[Token]) -> None:
        ctes = {
            tokens[i].text.lower()
            for i in range(len(tokens) - 2)
            if _is_name(tokens[i])
            and tokens[i + 1].kind == "word"
            and tokens[i + 1].text == "as"
            and tokens[i + 2].kind == "punct"
            and tokens[i + 2].text == "("
        }
        # What each open "(" belongs to, so FROM inside EXTRACT(...) is not read as a table list.
        stack: list[str] = []
        for i, tok in enumerate(tokens):
            if tok.kind == "punct" and tok.text == "(":
                prev = tokens[i - 1] if i else None
                stack.append(prev.text if prev is not None and prev.kind == "word" else "")
                continue
            if tok.kind == "punct" and tok.text == ")":
                if stack:
                    stack.pop()
                continue
            if tok.kind != "word":
                continue
            if tok.text == "from":
                if i and tokens[i - 1].kind == "word" and tokens[i - 1].text == "distinct":
                    continue  # IS DISTINCT FROM
                if stack and stack[-1] in FROM_FUNCTIONS:
                    continue
                self._check_table_list(tokens, i + 1, ctes, allow_commas=True)
            elif tok.text == "join":
                self._check_table_list(tokens, i + 1, ctes, allow_commas=False)

    def _check_table_list(self, tokens: list[Token], j: int, ctes: set[str], allow_commas: bool) -> None:
        while j < len(tokens):
            j = self._check_one_ref(tokens, j, ctes)
            if allow_commas and j < len(tokens) and tokens[j].kind == "punct" and tokens[j].text == ",":
                j += 1
                continue
            return

    def _check_one_ref(self, tokens: list[Token], j: int, ctes: set[str]) -> int:
        """Check the table reference starting at tokens[j]; return the index after it and its alias."""
        n = len(tokens)
        if j < n and tokens[j].kind == "word" and tokens[j].text == "lateral":
            j += 1
        if j >= n:
            return j
        tok = tokens[j]
        if tok.kind == "punct" and tok.text == "(":  # subquery or VALUES list
            j = _match_paren(tokens, j)
        elif _is_name(tok):
            nxt = tokens[j + 1] if j + 1 < n else None
            if nxt is not None and nxt.kind == "punct" and nxt.text == "(":  # table function
                j = _match_paren(tokens, j + 1)
            else:
                name = tok.text
                j += 1
                if nxt is not None and nxt.kind == "punct" and nxt.text == ".":
                    schema = tok.text.lower()
                    if schema != "public" or j + 1 >= n or not _is_name(tokens[j + 1]):
                        raise GuardError(f"Schema '{tok.text}' is not available. Use plain table names.")
                    name = tokens[j + 1].text
                    j += 2
                if name.lower() not in self.allowed_tables and name.lower() not in ctes:
                    known = ", ".join(sorted(self.allowed_tables))
                    raise GuardError(f"Unknown table '{name}'. Available tables: {known}.")
        else:
            return j
        # optional alias: AS x  /  x  /  AS x (col, col)
        if j < n and tokens[j].kind == "word" and tokens[j].text == "as":
            j += 1
        if j < n and _is_name(tokens[j]) and not (tokens[j].kind == "word" and tokens[j].text in CLAUSE_WORDS):
            j += 1
            if j < n and tokens[j].kind == "punct" and tokens[j].text == "(":
                j = _match_paren(tokens, j)
        return j


def _rebuild(sql: str, tokens: list[Token]) -> str:
    """The query as tokens, with comments and extra whitespace removed."""
    parts: list[str] = []
    prev_end = None
    for tok in tokens:
        if prev_end is not None and tok.start > prev_end:
            parts.append(" ")
        parts.append(sql[tok.start : tok.end])
        prev_end = tok.end
    return "".join(parts)
