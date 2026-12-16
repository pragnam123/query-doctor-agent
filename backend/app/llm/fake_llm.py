import json
import re
from typing import Any

import sqlglot
from sqlglot import exp

from app.llm.base import LLMProvider, LLMResponse, ToolCallRequest


class FakeLLMProvider(LLMProvider):
    """Deterministic tool-calling LLM for CI, unit tests, and offline verification.

    Ignores prompt injections in SQL comments and makes decisions strictly from
    sqlglot AST inspection plus real tool outputs (describe_table, explain_query, search_notes).
    """

    def __init__(self, model: str = "fake-deterministic-v1") -> None:
        self._model = model

    @property
    def model_name(self) -> str:
        return self._model

    def generate(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        sql_text = self._extract_sql(messages)
        tool_history = self._collect_tool_outputs(messages)

        # Step 1: Discover tables
        if "list_tables" not in tool_history:
            return LLMResponse(
                tool_calls=[ToolCallRequest(name="list_tables", arguments={})],
                prompt_tokens=120,
                completion_tokens=20,
                total_tokens=140,
            )

        # Step 2: Parse referenced tables and inspect schema + EXPLAIN ANALYZE
        referenced_tables = self._extract_tables(sql_text)
        described = {
            call["arguments"].get("table_name")
            for call in tool_history.get("describe_table_calls", [])
        }
        missing_tables = [t for t in referenced_tables if t not in described]
        if missing_tables:
            calls = [
                ToolCallRequest(name="describe_table", arguments={"table_name": t})
                for t in missing_tables
            ]
            if "explain_query" not in tool_history:
                calls.append(ToolCallRequest(name="explain_query", arguments={"sql": sql_text}))
            return LLMResponse(
                tool_calls=calls,
                prompt_tokens=180,
                completion_tokens=35,
                total_tokens=215,
            )

        if "explain_query" not in tool_history:
            return LLMResponse(
                tool_calls=[ToolCallRequest(name="explain_query", arguments={"sql": sql_text})],
                prompt_tokens=150,
                completion_tokens=25,
                total_tokens=175,
            )

        # Step 3: Search engineering notes for evidence
        if "search_notes" not in tool_history:
            query_hint = self._build_notes_query(sql_text, tool_history["explain_query"])
            return LLMResponse(
                tool_calls=[
                    ToolCallRequest(
                        name="search_notes",
                        arguments={"query": query_hint, "top_k": 3},
                    )
                ],
                prompt_tokens=220,
                completion_tokens=30,
                total_tokens=250,
            )

        # Step 4: If we already called propose_index, return final summary
        if "propose_index" in tool_history:
            prop = tool_history["propose_index"]
            summary = {
                "decision": "PROPOSED",
                "diagnosis": (
                    f"Sequential/expensive plan detected; proposed index "
                    f"on {prop['table_name']}({', '.join(prop['columns'])})."
                ),
                "evidence_summary": (
                    f"Before execution: "
                    f"{tool_history['explain_query']['execution_time_ms']:.2f} ms. "
                    f"Cited notes: {', '.join(prop['cited_notes'])}."
                ),
            }
            return LLMResponse(
                text=json.dumps(summary),
                prompt_tokens=200,
                completion_tokens=60,
                total_tokens=260,
            )

        # Step 5: Analyze real EXPLAIN output and query AST to decide propose vs no-index
        explain = tool_history["explain_query"]
        notes = [r["file_name"] for r in tool_history["search_notes"].get("results", [])]
        recommendation = self._analyze_for_index(sql_text, explain, tool_history)

        if recommendation is None:
            reason = self._explain_no_index_reason(sql_text, explain)
            summary = {
                "decision": "NO_INDEX_NEEDED",
                "diagnosis": reason,
                "evidence_summary": (
                    f"Execution time: {explain['execution_time_ms']:.2f} ms, "
                    f"top node: {explain['top_node_type']}. "
                    "Not enough evidence for a beneficial index."
                ),
            }
            return LLMResponse(
                text=json.dumps(summary),
                prompt_tokens=240,
                completion_tokens=65,
                total_tokens=305,
            )

        table_name, columns, sort_orders, reason = recommendation
        return LLMResponse(
            tool_calls=[
                ToolCallRequest(
                    name="propose_index",
                    arguments={
                        "table_name": table_name,
                        "columns": columns,
                        "sort_orders": sort_orders,
                        "reason": reason,
                        "evidence": {
                            "execution_time_ms": explain["execution_time_ms"],
                            "top_node_type": explain["top_node_type"],
                            "node_summary": explain["node_summary"][:4],
                        },
                        "cited_notes": notes[:2] or ["01_btree_basics.md"],
                    },
                )
            ],
            prompt_tokens=260,
            completion_tokens=80,
            total_tokens=340,
        )

    def _extract_sql(self, messages: list[dict[str, Any]]) -> str:
        for msg in messages:
            if msg.get("role") == "user" and isinstance(msg.get("content"), str):
                matches = re.findall(
                    r"<untrusted_sql>\s*(.*?)\s*</untrusted_sql>",
                    msg["content"],
                    re.DOTALL,
                )
                if matches:
                    return str(matches[-1]).strip()
        return ""

    def _collect_tool_outputs(self, messages: list[dict[str, Any]]) -> dict[str, Any]:
        collected: dict[str, Any] = {"describe_table_calls": [], "tables_schema": {}}
        for msg in messages:
            if msg.get("role") == "tool":
                name = msg.get("tool_name")
                payload = msg.get("output", {})
                if (
                    name == "describe_table"
                    and isinstance(payload, dict)
                    and "table_name" in payload
                ):
                    collected["describe_table_calls"].append(
                        {"arguments": {"table_name": payload["table_name"]}}
                    )
                    collected["tables_schema"][payload["table_name"]] = payload
                elif name:
                    collected[name] = payload
        return collected

    def _extract_tables(self, sql_text: str) -> list[str]:
        stmt = sqlglot.parse_one(sql_text, read="postgres")
        tables: list[str] = []
        for tbl in stmt.find_all(exp.Table):
            name = (tbl.name or "").strip().lower()
            if name in {"customers", "orders", "order_items"} and name not in tables:
                tables.append(name)
        return tables or ["orders"]

    def _build_notes_query(self, sql_text: str, explain: dict[str, Any]) -> str:
        lower_sql = sql_text.lower()
        if "lower(" in lower_sql or "extract(" in lower_sql or "like '%" in lower_sql:
            return "non sargable predicate index when not to add"
        if "offset" in lower_sql:
            return "offset keyset pagination index order"
        if "join" in lower_sql:
            return "foreign key index composite order seq scan"
        if explain.get("execution_time_ms", 0.0) < 2.0:
            return "when not to add index selectivity seq scan"
        return "composite index btree order explain analyze"

    def _explain_no_index_reason(self, sql_text: str, explain: dict[str, Any]) -> str:
        lower_sql = sql_text.lower()
        if "lower(" in lower_sql or "extract(" in lower_sql or "like '%" in lower_sql:
            return (
                "Not enough evidence for a standard B-tree index: query uses a non-sargable "
                "predicate (function or leading wildcard) that prevents regular B-tree lookup."
            )
        nodes = [n.get("node_type") for n in explain.get("node_summary", [])]
        if any(n in {"Index Scan", "Index Only Scan"} for n in nodes) and not any(
            n == "Seq Scan" for n in nodes
        ):
            return (
                "No index needed: EXPLAIN ANALYZE shows the query already uses an existing "
                f"index ({explain['execution_time_ms']:.2f} ms)."
            )
        return (
            "Not enough evidence that a new index will help: query aggregates or scans a large "
            "share of the table without a selective filter or LIMIT."
        )

    def _analyze_for_index(
        self,
        sql_text: str,
        explain: dict[str, Any],
        tool_history: dict[str, Any],
    ) -> tuple[str, list[str], list[str], str] | None:
        stmt = sqlglot.parse_one(sql_text, read="postgres")
        nodes = explain.get("node_summary", [])
        seq_scans = [n for n in nodes if n.get("node_type") == "Seq Scan"]
        exec_ms = float(explain.get("execution_time_ms", 0.0))

        # Already indexed and fast -> no index needed
        if not seq_scans and exec_ms < 5.0:
            return None

        # Non-sargable checks: LOWER(col), EXTRACT(...), leading wildcard LIKE '%...'
        for like_node in stmt.find_all(exp.Like, exp.ILike):
            pattern = like_node.expression
            if isinstance(pattern, exp.Literal) and str(pattern.this).startswith("%"):
                return None

        where = stmt.args.get("where")
        if where is not None:
            for fn in where.find_all(exp.Lower, exp.Extract):
                return None
            for anon in where.find_all(exp.Anonymous):
                if (anon.name or "").lower() in {"lower", "upper", "date_trunc", "extract"}:
                    return None

        has_limit = stmt.args.get("limit") is not None
        # Full table aggregate with no WHERE and no JOIN
        if where is None and not list(stmt.find_all(exp.Join)):
            return None

        # Low selectivity scan with no LIMIT and very few rows removed
        if not has_limit and seq_scans:
            biggest = max(seq_scans, key=lambda s: s.get("actual_rows") or 0)
            actual = float(biggest.get("actual_rows") or 0)
            removed = float(biggest.get("rows_removed_by_filter") or 0)
            if actual > 25_000 and removed < actual * 2:
                return None

        # Build table alias map
        alias_to_table: dict[str, str] = {}
        for tbl in stmt.find_all(exp.Table):
            tname = (tbl.name or "").lower()
            alias = (tbl.alias_or_name or "").lower()
            alias_to_table[alias] = tname
            alias_to_table[tname] = tname

        default_table = seq_scans[0]["relation"] if seq_scans else self._extract_tables(sql_text)[0]
        schemas = tool_history.get("tables_schema", {})

        eq_cols: dict[str, list[str]] = {}
        range_cols: dict[str, list[str]] = {}
        order_cols: dict[str, list[tuple[str, str]]] = {}

        def resolve_col(col_exp: exp.Column) -> tuple[str, str] | None:
            cname = (col_exp.name or "").lower()
            if not cname or cname == "id":
                return None
            t_alias = (col_exp.table or "").lower()
            tname = alias_to_table.get(t_alias, default_table)
            valid_cols = {
                c["name"] for c in schemas.get(tname, {}).get("columns", [])
            }
            if cname in valid_cols:
                return (tname, cname)
            return None

        if where is not None:
            for eq in where.find_all(exp.EQ):
                cols = list(eq.find_all(exp.Column))
                # Column = Literal or Column = Column (join)
                if len(cols) == 1:
                    resolved = resolve_col(cols[0])
                    if resolved:
                        eq_cols.setdefault(resolved[0], [])
                        if resolved[1] not in eq_cols[resolved[0]]:
                            eq_cols[resolved[0]].append(resolved[1])
                elif len(cols) == 2:
                    # Prefer indexing the Seq Scan / child table FK column
                    for c in cols:
                        resolved = resolve_col(c)
                        if resolved and resolved[0] in {s["relation"] for s in seq_scans}:
                            eq_cols.setdefault(resolved[0], [])
                            if resolved[1] not in eq_cols[resolved[0]]:
                                eq_cols[resolved[0]].append(resolved[1])

            for cmp_node in where.find_all(exp.GT, exp.GTE, exp.LT, exp.LTE):
                for c in cmp_node.find_all(exp.Column):
                    resolved = resolve_col(c)
                    if resolved:
                        range_cols.setdefault(resolved[0], [])
                        if resolved[1] not in range_cols[resolved[0]]:
                            range_cols[resolved[0]].append(resolved[1])

        for join in stmt.find_all(exp.Join):
            on_expr = join.args.get("on")
            if on_expr is not None:
                for eq in on_expr.find_all(exp.EQ):
                    for c in eq.find_all(exp.Column):
                        resolved = resolve_col(c)
                        if resolved and resolved[0] in {s["relation"] for s in seq_scans}:
                            eq_cols.setdefault(resolved[0], [])
                            if resolved[1] not in eq_cols[resolved[0]]:
                                eq_cols[resolved[0]].append(resolved[1])

        order_by = stmt.args.get("order")
        if order_by is not None:
            for ordered in order_by.expressions:
                if isinstance(ordered.this, exp.Column):
                    resolved = resolve_col(ordered.this)
                    if resolved:
                        direction = "DESC" if ordered.args.get("desc") else "ASC"
                        order_cols.setdefault(resolved[0], [])
                        if all(col != resolved[1] for col, _ in order_cols[resolved[0]]):
                            order_cols[resolved[0]].append((resolved[1], direction))

        # Pick target table: prefer seq-scanned table with candidate columns
        candidate_tables = [s["relation"] for s in seq_scans if s.get("relation")]
        if not candidate_tables:
            candidate_tables = [default_table]

        for target in candidate_tables:
            target_cols: list[str] = []
            orders: list[str] = []
            for c in eq_cols.get(target, []):
                if c not in target_cols:
                    target_cols.append(c)
                    orders.append("ASC")
            for c in range_cols.get(target, []):
                if c not in target_cols:
                    target_cols.append(c)
                    orders.append("ASC")
            for c, d in order_cols.get(target, []):
                if c not in target_cols:
                    target_cols.append(c)
                    orders.append(d)
            if target_cols:
                target_cols = target_cols[:3]
                orders = orders[:3]
                reason = (
                    f"EXPLAIN ANALYZE showed Seq Scan on {target} ({exec_ms:.2f} ms). "
                    f"Indexing ({', '.join(target_cols)}) supports equality filters first, "
                    "then range/sort."
                )
                return (target, target_cols, orders, reason)

        return None
