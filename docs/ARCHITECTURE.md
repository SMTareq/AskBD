# Architecture

## One question, end to end

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as FastAPI
    participant L as Agent loop
    participant M as LLM
    participant G as SQL guard
    participant D as PostgreSQL (app_reader)
    B->>A: POST /api/ask/stream {question}
    A->>L: run_agent(question)
    loop until the model answers, at most 6 steps
        L->>M: messages + tool specs
        M-->>L: tool call run_sql(sql)
        L->>G: check(sql)
        alt rejected
            G-->>L: reason (fed back to the model)
        else allowed
            G->>D: rebuilt SQL, read-only, 5 s, 1000 rows
            D-->>L: rows or error
        end
        L-->>A: step event
        A-->>B: {"type":"step", ...}
    end
    M-->>L: final text
    L-->>A: AgentResult
    A-->>B: {"type":"done", answer, columns, rows, steps}
```

## Components

| Part | File | Job |
| --- | --- | --- |
| Roles and data | `db/init/` | Creates `app_reader`, grants SELECT on five tables and six columns of `customers`, seeds deterministic fake data |
| Schema reader | `app/db/schema.py` | Reads tables, keys and small sets of allowed text values, as the reader role, so hidden columns never appear |
| SQL guard | `app/guard/sql_guard.py` | Lexer plus token checks. Returns the query to run, or a reason the model can act on |
| Executor | `app/db/executor.py` | READ ONLY transaction, `statement_timeout`, server-side cursor with a row cap, readable errors |
| Tools | `app/agent/tools.py` | `run_sql` and `describe_table`, wired to guard, executor and audit log |
| Agent loop | `app/agent/loop.py` | Model call, tool execution, error feedback, stop conditions. No framework |
| LLM client | `app/ai/llm.py` | OpenAI-compatible tool calling over Groq, Gemini and OpenRouter with fallback |
| Audit log | `app/audit.py` | SQLite file. Question, SQL, verdict, row count, time. No result rows |
| HTTP | `app/main.py` | `/api/ask/stream` (NDJSON), `/api/ask`, `/api/query`, `/api/schema`, `/api/audit`, static page |
| Evaluation | `app/eval/` | Golden questions, execution-accuracy comparison, attack payloads, report |

## Decisions

| Decision | Why | Cost |
| --- | --- | --- |
| Security lives in the database role first, code second | Application code can have bugs. A role without write privileges cannot write | Needs a database user per environment |
| Hide personal columns with `GRANT SELECT (cols)` | The model cannot leak what the role cannot read, and information_schema stops listing them | `SELECT *` on `customers` fails; the model learns to name columns |
| Hand-written lexer in the guard | Testable without extra packages, and every rule is visible | A real SQL parser would be more complete |
| Rebuild the SQL from checked tokens | What was checked is what runs | Comments are dropped from the query |
| Stream steps as NDJSON | Free models take seconds; showing steps makes waiting readable | One thread per question |
| Compare results, not SQL, in evaluation | Many different queries are correct | A wrong query that happens to return the same data passes |
| Schema in the system prompt | Small schema, fewer round trips | Does not scale to hundreds of tables |
| Audit log in SQLite | The agent's role must not be able to write anywhere | Single container only |

## Failure behavior

- Model provider down or rate-limited: next provider is tried. If all fail, the user sees "All model providers are unavailable right now."
- Query rejected or failing: the reason goes back to the model. After 3 failures the user sees the last error.
- Query too slow: stopped at 5 seconds, and the model is told to make it cheaper.
- Server error in the agent: the stream sends a generic error event. Details stay in the server log.
