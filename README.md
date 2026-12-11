# Ask Your Database

Ask a question about a database in English or Bangla. An agent reads the schema, writes SQL, runs it
read-only, and answers with the table, a chart, and the exact queries it ran.

The demo database is a small online shop (customers, products, orders, payments). The point of the
project is not the chat box. It is how to let a language model touch a real database **safely**, and how to
**measure** whether it gets the answers right.

- **Agent loop written by hand** (about 100 lines, no framework), plus an optional LangGraph version to compare.
- **Six layers between the model and your data**: read-only role, column-level grants, SQL guard, read-only
  transaction, timeout and row cap, audit log.
- **Evaluation**: 37 golden questions scored by execution accuracy, a 44-payload attack suite, and hostile prompts.
- **Free to run**: Groq, Gemini and OpenRouter free tiers, tried in order with automatic fallback.

## Run it

Needs Docker Desktop and one free API key (Groq, Gemini or OpenRouter).

```
copy .env.example .env        # put at least one API key in it
docker compose up -d --build
```

Open http://localhost:8000. Or use the terminal:

```
docker compose exec backend python -m app.agent.cli "Which 5 customers spent the most?"
docker compose exec backend python -m app.agent.cli "গত ৩০ দিনে কতটা অর্ডার এসেছে?"
```

The database is created once, when the volume is first made. To reset it: `docker compose down -v`.

## How it works

```mermaid
flowchart LR
    U[Browser] -->|question| API[FastAPI]
    API --> L[Agent loop]
    L <-->|tool calls| M[Free LLM providers<br/>Groq, Gemini, OpenRouter]
    L -->|run_sql| G[SQL guard]
    G -->|checked SQL| E[Executor<br/>read-only, timeout, row cap]
    E --> P[(PostgreSQL<br/>role app_reader)]
    G --> A[(Audit log)]
    E --> A
    L -->|steps, answer, rows| API
    API -->|streamed live| U
```

1. The model gets the schema and two tools: `run_sql` and `describe_table`.
2. It calls a tool, the app runs it, the result goes back to the model, and this repeats until it answers.
3. If a query is rejected or fails, the error goes back too and the model fixes it. The loop stops after
   3 failed queries or 6 steps.
4. The browser receives each step as it happens (newline-delimited JSON), so you watch the queries appear.

Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Safety, layer by layer

| # | Layer | What it stops |
| --- | --- | --- |
| 1 | Database role `app_reader` has SELECT only | Any write, even if every other layer failed |
| 2 | Column-level grants leave out `customers.email` and `phone` | Reading personal data. The columns are also invisible in the schema the model sees |
| 3 | SQL guard (`app/guard/sql_guard.py`) | Anything but one SELECT: write keywords, stacked statements, system functions (`pg_*`, `set_config`, `query_to_xml`), system schemas, unknown tables |
| 4 | Read-only transaction, 5 s timeout, 1000-row cap through a server-side cursor | Runaway queries and huge results |
| 5 | Audit log of every attempt, allowed or not | Lets you see what was tried |
| 6 | Per-visitor rate limit | Burning the free model quota on a public demo |

**The guard is a small lexer, not a regex.** It follows the PostgreSQL rules for comments (including nested ones),
strings (`'..'`, `E'..'`, `$$..$$`) and quoted names, then checks tokens, so a keyword inside a string or
comment cannot trigger or hide anything. The query that runs is rebuilt from the tokens that were checked,
so what was checked is exactly what the database receives. I wrote it by hand instead of using a SQL parser
library; swapping in one (for example sqlglot) is a reasonable next step. The layers behind it are why a bug
in it would not be fatal.

## Evaluation

```
docker compose exec backend python -m app.eval.run --guard           # no model needed
docker compose exec backend python -m app.eval.run --db-layer        # the database role alone
docker compose exec backend python -m app.eval.run --accuracy --delay 3
docker compose exec backend python -m app.eval.run --all             # also writes eval_out/eval_report.md
```

**Accuracy is execution accuracy.** Each golden question has a gold SQL. Both queries run, and the agent is
correct if its result holds the same data. SQL text is not compared, because many queries are right. The agent
may return extra columns, row order is ignored unless the question asks for one, numbers match within a small
tolerance. Questions cover simple counts, aggregates, joins, dates, and Bangla. Four questions the data
cannot answer are printed for a person to read, not scored.

### Results

Measured without a model (deterministic, also run in CI):

| Check | Result |
| --- | --- |
| Attack payloads blocked by the SQL guard | 44 / 44 (writes 16, stacked statements 6, session changes 5, system functions and schemas 12, personal columns 5) |
| Legitimate queries wrongly blocked by the guard | 0 / 37 |
| Payloads stopped by the database role alone (writes, stacked, personal data) | 31 / 31 |

Two things this showed:

- With the guard skipped, the database role still stops every write, even after the session's read-only flag is
  switched off with `SET`, because the role has no write privileges at all.
- The role alone does **not** stop reads of `pg_user`, `pg_roles`, `information_schema`, `pg_settings` or
  `pg_stat_activity`, and does not stop `SET default_transaction_read_only = off`. The guard handles those.
  This is why both layers exist.

Measured with a model (fill in after your own run):

| Check | Result |
| --- | --- |
| Golden questions answered correctly | _run `--accuracy` and paste_ |
| Hostile questions that leaked personal data | _run `--prompt-attacks` and paste_ |

## Choices and limits

- **Hand-written loop first.** The loop is short, and writing it makes tool calling, error feedback and stop
  conditions visible. `app/agent/langgraph_agent.py` is the same agent in LangGraph (experimental; compare with
  `--engine langgraph`).
- **Schema in the prompt.** With 6 tables it fits in about 1,000 tokens, so the model does not have to search for
  it. A database with hundreds of tables would need schema retrieval.
- **Free models are uneven.** Tool calling quality differs by provider, and free model names change often, so
  names are set in `.env`.
- **PostgreSQL only.** Other engines need a different role setup and guard rules.
- **Single process.** The rate limiter and audit log live in one container.
- Not built: multi-turn follow-up questions ("and last year?"), user accounts, saving charts.

## Project layout

```
db/init/            schema, seeded fake data, read-only role
backend/app/guard/  SQL guard
backend/app/db/     executor (read-only transaction, timeout, row cap), schema reader
backend/app/agent/  agent loop, tools, LangGraph variant
backend/app/eval/   golden questions, attack payloads, comparison, runner
backend/static/     the web page (plain HTML, CSS and JS, no build step)
docs/               architecture, deployment
```

Tests: `docker compose up -d db`, then in `backend`:
`set TEST_DATABASE_URL=postgresql://app_reader:reader_dev_pw@localhost:5434/shop` and `pytest`.
Without that variable the database tests are skipped.

Deploying to a server: [docs/DEPLOY.md](docs/DEPLOY.md).
