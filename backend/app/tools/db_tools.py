import json
import re
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import text

from app.config import get_settings
from app.db import get_app_session, get_sandbox_ro_engine
from app.guardrails.ddl_builder import ProposalValidationError, validate_and_build_create_index
from app.guardrails.sql_validator import SqlValidationError, validate_select_sql
from app.models import AuditLog, Proposal, utc_now


def _notes_directory() -> Path:
    return Path(get_settings().notes_dir)


def list_tables() -> dict[str, Any]:
    """List tables and estimated row counts in the sandbox database."""
    engine = get_sandbox_ro_engine()
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT
                    t.table_name,
                    COALESCE(c.reltuples::bigint, 0) AS estimated_rows
                FROM information_schema.tables t
                LEFT JOIN pg_class c ON c.relname = t.table_name
                LEFT JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = t.table_schema
                WHERE t.table_schema = 'public' AND t.table_type = 'BASE TABLE'
                ORDER BY t.table_name
                """
            )
        ).fetchall()
    return {
        "tables": [
            {"table_name": row[0], "estimated_rows": int(row[1])} for row in rows
        ]
    }


def describe_table(table_name: str) -> dict[str, Any]:
    """Describe columns, exact/estimated row count, and existing indexes for a sandbox table."""
    cleaned = (table_name or "").strip()
    if not re.match(r"^[a-z_][a-z0-9_]*$", cleaned):
        raise ValueError(f"Invalid table name: {table_name!r}")

    engine = get_sandbox_ro_engine()
    with engine.connect() as conn:
        exists = conn.execute(
            text(
                """
                SELECT 1 FROM information_schema.tables
                WHERE table_schema = 'public' AND table_type = 'BASE TABLE' AND table_name = :t
                """
            ),
            {"t": cleaned},
        ).fetchone()
        if exists is None:
            raise ValueError(f"Table {cleaned!r} does not exist.")

        col_rows = conn.execute(
            text(
                """
                SELECT column_name, data_type, is_nullable
                FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = :t
                ORDER BY ordinal_position
                """
            ),
            {"t": cleaned},
        ).fetchall()

        est_rows = conn.execute(
            text(
                """
                SELECT COALESCE(c.reltuples::bigint, 0)
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relname = :t
                """
            ),
            {"t": cleaned},
        ).scalar_one()

        idx_rows = conn.execute(
            text(
                """
                SELECT indexname, indexdef
                FROM pg_indexes
                WHERE schemaname = 'public' AND tablename = :t
                ORDER BY indexname
                """
            ),
            {"t": cleaned},
        ).fetchall()

    return {
        "table_name": cleaned,
        "estimated_rows": int(est_rows),
        "columns": [
            {"name": r[0], "data_type": r[1], "nullable": r[2] == "YES"} for r in col_rows
        ],
        "indexes": [{"name": r[0], "definition": r[1]} for r in idx_rows],
    }


def _summarize_plan_node(node: dict[str, Any], findings: list[dict[str, Any]]) -> None:
    node_type = node.get("Node Type", "")
    relation = node.get("Relation Name")
    actual_rows = node.get("Actual Rows")
    removed = node.get("Rows Removed by Filter")
    actual_time = node.get("Actual Total Time")
    if node_type in {"Seq Scan", "Sort", "Index Scan", "Index Only Scan", "Bitmap Heap Scan"}:
        findings.append(
            {
                "node_type": node_type,
                "relation": relation,
                "index_name": node.get("Index Name"),
                "actual_rows": actual_rows,
                "rows_removed_by_filter": removed,
                "actual_total_time_ms": actual_time,
                "shared_hit_blocks": node.get("Shared Hit Blocks"),
                "shared_read_blocks": node.get("Shared Read Blocks"),
            }
        )
    for child in node.get("Plans", []):
        _summarize_plan_node(child, findings)


def explain_query(sql: str) -> dict[str, Any]:
    """Validate SELECT SQL and execute EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) on sandbox_ro."""
    sanitized_sql = validate_select_sql(sql)
    engine = get_sandbox_ro_engine()

    with engine.connect() as conn:
        raw = conn.execute(
            text(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {sanitized_sql}")
        ).scalar_one()

    plan_doc = json.loads(raw) if isinstance(raw, str) else raw
    top = plan_doc[0] if isinstance(plan_doc, list) and plan_doc else plan_doc
    root_plan = top.get("Plan", {})
    findings: list[dict[str, Any]] = []
    _summarize_plan_node(root_plan, findings)

    return {
        "validated_sql": sanitized_sql,
        "planning_time_ms": float(top.get("Planning Time", 0.0)),
        "execution_time_ms": float(top.get("Execution Time", 0.0)),
        "top_node_type": root_plan.get("Node Type", ""),
        "node_summary": findings,
        "raw_plan": top,
    }


def search_notes(query: str, top_k: int = 3) -> dict[str, Any]:
    """Search local markdown engineering notes and return matching snippets with filenames."""
    notes_dir = _notes_directory()
    tokens = [t for t in re.findall(r"[a-z0-9_]+", (query or "").lower()) if len(t) >= 2]
    results: list[dict[str, Any]] = []

    if not notes_dir.exists():
        return {"results": []}

    for md_path in sorted(notes_dir.glob("*.md")):
        content = md_path.read_text(encoding="utf-8")
        lines = [line.strip() for line in content.splitlines() if line.strip()]
        title = lines[0].lstrip("# ").strip() if lines else md_path.name
        lower_text = content.lower()
        lower_title = title.lower()

        score = 0
        for tok in tokens:
            if tok in lower_title:
                score += 3
            score += lower_text.count(tok)

        if score > 0 or not tokens:
            snippet = " ".join(lines[1:4])[:280]
            results.append(
                {
                    "file_name": md_path.name,
                    "title": title,
                    "score": score,
                    "snippet": snippet,
                }
            )

    results.sort(key=lambda r: (-r["score"], r["file_name"]))
    k = max(1, min(int(top_k), 10))
    return {"results": results[:k]}


def propose_index(
    run_id: str,
    table_name: str,
    columns: list[str],
    sort_orders: list[str] | None,
    reason: str,
    evidence: dict[str, Any],
    cited_notes: list[str],
    before_plan: dict[str, Any] | None = None,
    before_execution_ms: float | None = None,
) -> dict[str, Any]:
    """Validate and persist a structured index proposal in app DB. Never executes DDL."""
    if not reason or not reason.strip():
        raise ProposalValidationError("Proposal reason must not be empty.")
    if not cited_notes:
        raise ProposalValidationError("Proposal must cite at least one markdown note filename.")

    notes_dir = _notes_directory()
    clean_notes: list[str] = []
    for note_name in cited_notes:
        base_name = Path(note_name).name
        if base_name != note_name or not (notes_dir / base_name).is_file():
            raise ProposalValidationError(f"Cited note does not exist: {note_name!r}")
        if base_name not in clean_notes:
            clean_notes.append(base_name)

    ro_engine = get_sandbox_ro_engine()
    with ro_engine.connect() as conn:
        plan = validate_and_build_create_index(conn, table_name, columns, sort_orders)

    proposal_id = str(uuid.uuid4())
    now = utc_now()
    expires_at = now + timedelta(minutes=30)

    session = get_app_session()
    try:
        proposal = Proposal(
            id=proposal_id,
            run_id=run_id,
            table_name=plan.table_name,
            columns_json=plan.columns,
            sort_orders_json=plan.sort_orders,
            ddl_preview=plan.ddl_sql,
            reason=reason.strip(),
            evidence_json=evidence,
            cited_notes_json=clean_notes,
            before_plan_json=before_plan or {},
            before_execution_ms=float(before_execution_ms or 0.0),
            status="PENDING",
            created_at=now,
            expires_at=expires_at,
        )
        session.add(proposal)
        session.add(
            AuditLog(
                run_id=run_id,
                event_type="PROPOSAL_CREATED",
                actor="agent",
                details_json={
                    "proposal_id": proposal_id,
                    "table_name": plan.table_name,
                    "columns": plan.columns,
                    "sort_orders": plan.sort_orders,
                    "ddl_preview": plan.ddl_sql,
                    "cited_notes": clean_notes,
                },
                created_at=now,
            )
        )
        session.commit()
    finally:
        session.close()

    return {
        "proposal_id": proposal_id,
        "status": "PENDING",
        "table_name": plan.table_name,
        "columns": plan.columns,
        "sort_orders": plan.sort_orders,
        "ddl_preview": plan.ddl_sql,
        "cited_notes": clean_notes,
        "expires_at": expires_at.isoformat(),
    }


def record_tool_audit(
    run_id: str | None,
    tool_name: str,
    tool_input: dict[str, Any],
    ok: bool,
    error: str | None = None,
) -> None:
    session = get_app_session()
    try:
        session.add(
            AuditLog(
                run_id=run_id,
                event_type="TOOL_CALL",
                actor="agent",
                details_json={
                    "tool_name": tool_name,
                    "input": tool_input,
                    "ok": ok,
                    "error": error,
                },
                created_at=utc_now(),
            )
        )
        session.commit()
    finally:
        session.close()


__all__ = [
    "ProposalValidationError",
    "SqlValidationError",
    "describe_table",
    "explain_query",
    "list_tables",
    "propose_index",
    "record_tool_audit",
    "search_notes",
]
