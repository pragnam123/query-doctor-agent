from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, Field
from sqlalchemy import desc, select, text

from app.agent.runner import run_investigation
from app.approvals.service import ApprovalError, approve_proposal, reject_proposal
from app.db import get_app_session, get_sandbox_ro_engine
from app.guardrails.auth import verify_approver_token
from app.guardrails.sql_validator import SqlValidationError
from app.llm.open_llm import LLMProviderError
from app.models import AgentRun, AgentStep, Approval, AuditLog, Proposal

router = APIRouter()


class RunSubmitRequest(BaseModel):
    sql: str = Field(..., min_length=1, max_length=10000)


class DecisionRequest(BaseModel):
    comment: str = Field(..., min_length=3, max_length=2000)


def _serialize_run_detail(run_id: str) -> dict[str, Any]:
    session = get_app_session()
    try:
        run = session.get(AgentRun, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found.")

        steps = (
            session.execute(
                select(AgentStep)
                .where(AgentStep.run_id == run_id)
                .order_by(AgentStep.step_number)
            )
            .scalars()
            .all()
        )
        proposal = (
            session.execute(select(Proposal).where(Proposal.run_id == run_id))
            .scalars()
            .first()
        )
        approval = None
        if proposal is not None:
            approval = (
                session.execute(select(Approval).where(Approval.proposal_id == proposal.id))
                .scalars()
                .first()
            )
        audits = (
            session.execute(
                select(AuditLog)
                .where(AuditLog.run_id == run_id)
                .order_by(AuditLog.id)
            )
            .scalars()
            .all()
        )

        return {
            "id": run.id,
            "sql_text": run.sql_text,
            "status": run.status,
            "diagnosis": run.diagnosis,
            "evidence_summary": run.evidence_summary,
            "model_name": run.model_name,
            "prompt_tokens": run.prompt_tokens,
            "completion_tokens": run.completion_tokens,
            "total_tokens": run.total_tokens,
            "duration_ms": run.duration_ms,
            "error_message": run.error_message,
            "created_at": run.created_at.isoformat(),
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "steps": [
                {
                    "id": s.id,
                    "step_number": s.step_number,
                    "step_type": s.step_type,
                    "tool_name": s.tool_name,
                    "tool_input": s.tool_input_json,
                    "tool_output": s.tool_output_json,
                    "duration_ms": s.duration_ms,
                    "created_at": s.created_at.isoformat(),
                }
                for s in steps
            ],
            "proposal": (
                {
                    "id": proposal.id,
                    "table_name": proposal.table_name,
                    "columns": proposal.columns_json,
                    "sort_orders": proposal.sort_orders_json,
                    "ddl_preview": proposal.ddl_preview,
                    "reason": proposal.reason,
                    "evidence": proposal.evidence_json,
                    "cited_notes": proposal.cited_notes_json,
                    "before_execution_ms": proposal.before_execution_ms,
                    "before_plan": proposal.before_plan_json,
                    "status": proposal.status,
                    "created_at": proposal.created_at.isoformat(),
                    "expires_at": proposal.expires_at.isoformat(),
                }
                if proposal
                else None
            ),
            "approval": (
                {
                    "id": approval.id,
                    "decision": approval.decision,
                    "approver_id": approval.approver_id,
                    "comment": approval.comment,
                    "applied_index_name": approval.applied_index_name,
                    "after_execution_ms": approval.after_execution_ms,
                    "after_plan": approval.after_plan_json,
                    "created_at": approval.created_at.isoformat(),
                }
                if approval
                else None
            ),
            "audit_log": [
                {
                    "id": a.id,
                    "event_type": a.event_type,
                    "actor": a.actor,
                    "details": a.details_json,
                    "created_at": a.created_at.isoformat(),
                }
                for a in audits
            ],
        }
    finally:
        session.close()


@router.get("/health")
def health() -> dict[str, str]:
    session = get_app_session()
    try:
        session.execute(text("SELECT 1"))
    finally:
        session.close()

    with get_sandbox_ro_engine().connect() as conn:
        conn.execute(text("SELECT 1"))

    return {"status": "ok"}


@router.get("/metrics")
def metrics() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@router.post("/api/runs", status_code=status.HTTP_201_CREATED)
def submit_run(req: RunSubmitRequest) -> dict[str, Any]:
    try:
        result = run_investigation(req.sql)
    except SqlValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LLMProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return _serialize_run_detail(result["run_id"])


@router.get("/api/runs")
def list_runs(limit: int = 50) -> list[dict[str, Any]]:
    safe_limit = max(1, min(limit, 200))
    session = get_app_session()
    try:
        runs = (
            session.execute(
                select(AgentRun).order_by(desc(AgentRun.created_at)).limit(safe_limit)
            )
            .scalars()
            .all()
        )
        run_ids = [r.id for r in runs]
        proposals_by_run: dict[str, Proposal] = {}
        approvals_by_prop: dict[str, Approval] = {}
        if run_ids:
            proposals = (
                session.execute(select(Proposal).where(Proposal.run_id.in_(run_ids)))
                .scalars()
                .all()
            )
            proposals_by_run = {p.run_id: p for p in proposals}
            prop_ids = [p.id for p in proposals]
            if prop_ids:
                approvals = (
                    session.execute(
                        select(Approval).where(Approval.proposal_id.in_(prop_ids))
                    )
                    .scalars()
                    .all()
                )
                approvals_by_prop = {a.proposal_id: a for a in approvals}

        out: list[dict[str, Any]] = []
        for r in runs:
            p = proposals_by_run.get(r.id)
            a = approvals_by_prop.get(p.id) if p else None
            out.append(
                {
                    "id": r.id,
                    "sql_text": r.sql_text,
                    "status": r.status,
                    "model_name": r.model_name,
                    "duration_ms": r.duration_ms,
                    "total_tokens": r.total_tokens,
                    "created_at": r.created_at.isoformat(),
                    "proposal_status": p.status if p else None,
                    "before_execution_ms": p.before_execution_ms if p else None,
                    "after_execution_ms": a.after_execution_ms if a else None,
                }
            )
        return out
    finally:
        session.close()


@router.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    return _serialize_run_detail(run_id)


@router.post("/api/proposals/{proposal_id}/approve")
def approve(
    proposal_id: str,
    req: DecisionRequest,
    approver_id: str = Depends(verify_approver_token),
) -> dict[str, Any]:
    try:
        return approve_proposal(proposal_id, approver_id, req.comment)
    except ApprovalError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post("/api/proposals/{proposal_id}/reject")
def reject(
    proposal_id: str,
    req: DecisionRequest,
    approver_id: str = Depends(verify_approver_token),
) -> dict[str, Any]:
    try:
        return reject_proposal(proposal_id, approver_id, req.comment)
    except ApprovalError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("/api/audit")
def list_audit(limit: int = 100) -> list[dict[str, Any]]:
    safe_limit = max(1, min(limit, 300))
    session = get_app_session()
    try:
        rows = (
            session.execute(
                select(AuditLog).order_by(desc(AuditLog.id)).limit(safe_limit)
            )
            .scalars()
            .all()
        )
        return [
            {
                "id": r.id,
                "run_id": r.run_id,
                "event_type": r.event_type,
                "actor": r.actor,
                "details": r.details_json,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
    finally:
        session.close()
