# Architectural Decisions

Five key design choices made in `query-doctor-agent` and their trade-offs.

---

## 1. Plain Python Tool-Calling Loop (Max 8 Steps) Instead of an Agent Framework

- **Choice**: Implemented the agent loop directly in [backend/app/agent/runner.py](backend/app/agent/runner.py) using a simple `for turn in range(1, MAX_STEPS + 1)` loop (`MAX_STEPS = 8`).
- **Why**: Every step, token count, DB save, OpenTelemetry span, and error path is explicit in ~100 lines of Python with zero magic callbacks or framework upgrades breaking behavior.
- **Trade-off**: We write our own message formatting and step persistence instead of getting prebuilt graph visualization or memory abstractions from LangGraph/LlamaIndex. For a bounded 5-tool workflow, simplicity wins.

---

## 2. Structured Proposals + Server-Built DDL Instead of LLM-Generated SQL

- **Choice**: `propose_index` accepts only `{table_name, columns, sort_orders, reason, evidence, cited_notes}`, and [backend/app/guardrails/ddl_builder.py](backend/app/guardrails/ddl_builder.py) validates every identifier against `information_schema` before generating quoted `CREATE INDEX` DDL.
- **Why**: Eliminates SQL injection or unintended DDL clauses (for example `DROP`, `TABLESPACE`, or invalid syntax) coming from LLM output.
- **Trade-off**: Currently supports standard composite B-tree indexes (`ASC`/`DESC`) and cannot express specialized partial (`WHERE ...`), expression (`LOWER(col)`), or `INCLUDE (...)` covering indexes without extending the structured schema.

---

## 3. Separate `app` and `sandbox` Databases + Least-Privilege PostgreSQL Roles

- **Choice**: `app` (runs, proposals, approvals, audit log) and `sandbox` (seeded test workload) run in separate PostgreSQL instances, and `sandbox` enforces two distinct roles: `sandbox_ro` (`default_transaction_read_only = on`, 5s `statement_timeout`) for the agent and MCP server, and `sandbox_ddl` (table owner, `NOSUPERUSER`) solely for human-approved `CREATE INDEX`.
- **Why**: Defense in depth—even if `sqlglot` had a parser bypass, PostgreSQL refuses writes/DDL from the agent role, and `sandbox` never holds audit/approval records.
- **Trade-off**: Slightly more setup (two Alembic configurations and two Compose services) compared to sharing one Postgres instance.

---

## 4. `LLMProvider` Interface with `FakeLLMProvider` and `OpenLLMProvider`

- **Choice**: Defined a minimal `LLMProvider` ABC with `FakeLLMProvider` (AST + `EXPLAIN` heuristic planner) and `OpenLLMProvider` (any OpenAI-compatible API, default Nemotron 3 Ultra on a keyless free tier, with ordered fallback models).
- **Why**: Lets CI, security tests, Playwright axe tests, and offline demos run deterministically with zero API keys or rate-limit flakes, while anyone can run a real open-weight model without signing up.
- **Trade-off**: `FakeLLMProvider` is a deterministic baseline and cannot reason about complex nested SQL the way a real frontier LLM can, so real-model evaluation still matters. Free models get overloaded, so `open_llm.py` paces calls, retries, then switches model. A run can therefore mix models; evaluations turn fallback off so that a score belongs to one model.

---

## 5. Read-Only MCP Server Surface (4 Tools Only)

- **Choice**: Exposed only `list_tables`, `describe_table`, `explain_query`, and `search_notes` via the official Python MCP SDK (`MCPServer`), intentionally excluding `propose_index`, `approve_proposal`, and `reject_proposal`.
- **Why**: Any external IDE/assistant MCP client can safely explore schema and `EXPLAIN` plans without being able to spam pending proposals or trigger DDL.
- **Trade-off**: MCP users must open the web UI (or authenticated REST endpoint) to submit a tracked agent run and approve proposals.
