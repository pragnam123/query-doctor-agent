# query-doctor-agent

Paste a slow PostgreSQL query and this tool works out why it is slow. It reads the execution plan, checks the table structure, and suggests an index if one would help. Nothing is changed until a person approves it. After approval it creates the index in a sandbox database and measures the query again.

In one live run, a query on a 100,000-row table went from 7.37 ms to 0.09 ms.

![Before and after](docs/screenshots/03_before_after.png)

## Why

Slow queries often get "fixed" by guessing at indexes. A wrong index slows down writes and helps nobody. Letting a language model run its own SQL against a database is worse.

So the two jobs are kept apart:

- **Investigating** uses a read-only database role with a 5-second timeout.
- **Changing** needs a person, a token and a written comment. The model only fills in a table name, columns and a reason. The server builds the `CREATE INDEX` statement itself.

## How it works

```mermaid
flowchart LR
    U[React + Vite UI<br/>WCAG 2.2 AA] -->|POST /api/runs| API[FastAPI Backend]
    U -->|POST /api/proposals/id/approve| API
    MCP[MCP Client] -->|stdio 4 read-only tools| MCPSRV[Read-Only MCP Server]

    API --> VAL[sqlglot SELECT Validator]
    VAL --> AGENT[Plain Python Agent Loop<br/>Max 8 Steps]
    AGENT <--> LLM[LLMProvider<br/>Free open model / FakeLLM]
    AGENT --> TOOLS[Read-Only Tools + propose_index]

    TOOLS -->|SELECT / EXPLAIN only<br/>5s timeout| SB_RO[(postgres-sandbox<br/>sandbox_ro)]
    MCPSRV -->|4 read-only tools| SB_RO
    TOOLS -->|runs, steps, proposals, audit_log| APPDB[(postgres-app<br/>app_db)]

    API -->|Human Token + Single-Use 30m Gate| APPDB
    API -->|CREATE INDEX + ANALYZE| SB_DDL[(postgres-sandbox<br/>sandbox_ddl)]

    API -->|OTLP gRPC| JAEGER[Jaeger Traces]
    API -->|/metrics| PROM[Prometheus]
```

1. The query is checked to be a single `SELECT`. Anything else is rejected.
2. The agent loop (plain Python, at most 8 model calls) lists tables, runs `EXPLAIN (ANALYZE, BUFFERS)` and searches a few notes on indexing.
3. It either proposes an index or says that none is needed.
4. A reviewer approves or rejects. A proposal works once and expires after 30 minutes.

More detail: [DECISIONS.md](DECISIONS.md) for design choices, [THREAT_MODEL.md](THREAT_MODEL.md) for security.

## Run it

You need Docker. No API key is needed.

```bash
cp .env.example .env
docker compose up --build
```

Open `http://localhost:3000`, pick a sample query and run it. It takes about a minute. To approve a proposal, use the `APPROVER_TOKEN` from `.env`.

| Service | Address |
|---|---|
| App | `http://localhost:3000` |
| API and `/metrics` | `http://localhost:8000` |
| Jaeger traces | `http://localhost:16686` |
| Prometheus | `http://localhost:9090` |

The first start seeds 310,000 rows of made-up data.

**About the model.** The default is Nemotron 3 Ultra, a free open model, through [Kilo Gateway](https://kilo.ai/docs/gateway/authentication) (200 requests an hour without an account). If it is busy, the app tries GLM-5.3 and then any free model available. Any OpenAI-compatible endpoint works too; see `.env.example`. Queries and plans are sent to the provider, and NVIDIA logs requests to its free endpoint, so stick to the sandbox data. `LLM_PROVIDER=fake` runs offline.

## Results

20 test queries against the live free model on 2026-12-16. A query with no answer counts as wrong.

| Suite | Score | Correct index | Correctly said no index | No answer |
|---|---|---|---|---|
| Holdout, 5 cases | 5/5 | 4/4 | 1/1 | 0 |
| Main, 15 cases | 10/15 | 10/12 | 0/3 | 4 |
| **Total** | **15/20** | **14/16** | **1/4** | **4** |

- Four queries (cases 12 to 15) got no answer because the free endpoint hit its limit. Cases 13 to 15 were answered correctly in a separate 7-query run that day.
- The other miss is case 3. The test expects an index on `payment_method`, and the model said none was needed. The model looks right: a quarter of the rows match, so `LIMIT 20` stops after 61 rows. The test and score are left unchanged.
- It is one run on 20 hand-written queries, so treat it as a smoke test.

Raw output: [main](evals/results/eval_2026-12-16_nvidia_nemotron-3-ultra-550b-a55b_free_live.json), [holdout](evals/results/eval_2026-12-16_nvidia_nemotron-3-ultra-550b-a55b_free_live_holdout.json), [7-query run](evals/results/eval_2026-12-16_nvidia_nemotron-3-ultra-550b-a55b_free_live_subset.json). Repeat it with the **Live model test** workflow in the Actions tab. The other saved results use the offline `fake` provider, which only tests the plumbing.

## Problems hit along the way

- **The index role could not create indexes.** PostgreSQL 15+ no longer lets every role create objects in `public`, so owning the table was not enough. Migration `002` grants it.
- **Sandbox queries were missing from traces.** Calling the SQLAlchemy instrumentor once per engine only registered the first one. Passing all the engines in one call fixed it.
- **The first free endpoint allowed one request a year.** Its docs said 2 a minute, but the headers said `x-ratelimit-limit-year: 1`, and the app kept retrying for 5 minutes. The provider was changed, and the client now gives up at once when the reset is too far away.
- **One free model was not enough.** GLM-5.3 worked in one run and refused the first call of the next. That led to the fallback list.

## Tests

With the two databases running:

```bash
cd backend
pip install -e ".[dev]"
export APP_DB_URL=postgresql+psycopg://app_user:app_pass@localhost:5434/app_db
export SANDBOX_ADMIN_DB_URL=postgresql+psycopg://sandbox_admin:sandbox_admin_pass@localhost:5433/sandbox_db
export SANDBOX_RO_DB_URL=postgresql+psycopg://sandbox_ro:sandbox_ro_pass@localhost:5433/sandbox_db
export SANDBOX_DDL_DB_URL=postgresql+psycopg://sandbox_ddl:sandbox_ddl_pass@localhost:5433/sandbox_db
pytest
```

```bash
cd frontend
npm install
npx playwright test
```

CI also runs ruff, mypy, pip-audit, npm audit and an axe accessibility check.

## MCP server

The four read-only tools are also available over MCP. Proposing and approving are not exposed.

```json
{
  "mcpServers": {
    "query-doctor-readonly": {
      "command": "docker",
      "args": ["exec", "-i", "qda-backend", "python", "-m", "app.mcp_server.server"]
    }
  }
}
```

## Limitations

- Free models can be slow or unavailable, and the page waits until the run ends.
- Approval uses one shared token. A real deployment would need proper logins.
- It uses plain `CREATE INDEX`, which blocks writes. Production would need `CREATE INDEX CONCURRENTLY`.
- It only suggests B-tree indexes. It does not rewrite queries.

## More screenshots

[Submit a query](docs/screenshots/01_submit_query.png) · [Review the proposal](docs/screenshots/02_proposal_review.png) · [Run history](docs/screenshots/04_run_history.png)

---

AI-assisted project.
