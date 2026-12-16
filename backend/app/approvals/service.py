import logging
from datetime import timezone
from typing import Any

from sqlalchemy import select, text

from app.db import get_app_session, get_sandbox_ddl_engine
from app.guardrails.ddl_builder import validate_and_build_create_index
from app.logging_config import current_run_id
from app.models import AgentRun, Approval, AuditLog, Proposal, utc_now
from app.observability.telemetry import PROPOSAL_DECISIONS_TOTAL, get_tracer
from app.tools.db_tools import explain_query

logger = logging.getLogger("query_doctor.approvals")


class ApprovalError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _ensure_tz(dt):
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def approve_proposal(proposal_id: str, approver_id: str, comment: str) -> dict[str, Any]:
    """Validate single-use, non-expired proposal, apply index via sandbox_ddl, and re-measure."""
    clean_comment = (comment or "").strip()
    if len(clean_comment) < 3:
        raise ApprovalError(400, "Approval comment is required (minimum 3 characters).")

    session = get_app_session()
    try:
        proposal = (
            session.execute(
                select(Proposal).where(Proposal.id == proposal_id).with_for_update()
            )
            .scalars()
            .first()
        )
        if proposal is None:
            raise ApprovalError(404, "Proposal not found.")

        existing_approval = (
            session.execute(select(Approval).where(Approval.proposal_id == proposal_id))
            .scalars()
            .first()
        )
        if proposal.status != "PENDING" or existing_approval is not None:
            raise ApprovalError(
                409, f"Proposal already finalized with status {proposal.status}."
            )

        now = utc_now()
        if now > _ensure_tz(proposal.expires_at):
            proposal.status = "EXPIRED"
            session.add(
                AuditLog(
                    run_id=proposal.run_id,
                    event_type="PROPOSAL_EXPIRED",
                    actor=approver_id,
                    details_json={"proposal_id": proposal_id},
                    created_at=now,
                )
            )
            session.commit()
            PROPOSAL_DECISIONS_TOTAL.labels(decision="expired").inc()
            raise ApprovalError(410, "Proposal approval window (30 minutes) has expired.")

        run = session.get(AgentRun, proposal.run_id)
        if run is None:
            raise ApprovalError(404, "Parent agent run not found.")

        ctx_token = current_run_id.set(proposal.run_id)
        try:
            with get_tracer().start_as_current_span("proposal.approve_and_apply") as span:
                span.set_attribute("run_id", proposal.run_id)
                span.set_attribute("proposal_id", proposal.id)
                ddl_engine = get_sandbox_ddl_engine()
                with ddl_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                    plan = validate_and_build_create_index(
                        conn,
                        proposal.table_name,
                        list(proposal.columns_json),
                        list(proposal.sort_orders_json),
                    )
                    conn.execute(text(plan.ddl_sql))
                    conn.execute(text(f'ANALYZE "{plan.table_name}"'))

                after_explain = explain_query(run.sql_text)
                after_ms = float(after_explain["execution_time_ms"])
                before_ms = float(proposal.before_execution_ms)
                speedup = round(before_ms / max(after_ms, 0.01), 2)

                approval = Approval(
                    proposal_id=proposal.id,
                    decision="APPROVED",
                    approver_id=approver_id,
                    comment=clean_comment,
                    applied_index_name=plan.index_name,
                    after_plan_json=after_explain["raw_plan"],
                    after_execution_ms=after_ms,
                    created_at=utc_now(),
                )
                proposal.status = "APPLIED"
                session.add(approval)
                session.add(
                    AuditLog(
                        run_id=proposal.run_id,
                        event_type="PROPOSAL_APPROVED_AND_APPLIED",
                        actor=approver_id,
                        details_json={
                            "proposal_id": proposal.id,
                            "index_name": plan.index_name,
                            "ddl_executed": plan.ddl_sql,
                            "before_ms": before_ms,
                            "after_ms": after_ms,
                            "speedup": speedup,
                            "comment": clean_comment,
                        },
                        created_at=utc_now(),
                    )
                )
                session.commit()
                PROPOSAL_DECISIONS_TOTAL.labels(decision="approved").inc()
                logger.info(
                    "Approved and applied index %s",
                    plan.index_name,
                    extra={
                        "event": "proposal_approved",
                        "extra_data": {
                            "proposal_id": proposal.id,
                            "before_ms": before_ms,
                            "after_ms": after_ms,
                        },
                    },
                )

                return {
                    "proposal_id": proposal.id,
                    "run_id": proposal.run_id,
                    "decision": "APPROVED",
                    "status": proposal.status,
                    "approver_id": approver_id,
                    "comment": clean_comment,
                    "applied_index_name": plan.index_name,
                    "ddl_executed": plan.ddl_sql,
                    "before_execution_ms": before_ms,
                    "after_execution_ms": after_ms,
                    "speedup": speedup,
                    "before_top_node": (proposal.before_plan_json or {})
                    .get("Plan", {})
                    .get("Node Type"),
                    "after_top_node": after_explain["top_node_type"],
                    "after_node_summary": after_explain["node_summary"],
                }
        finally:
            current_run_id.reset(ctx_token)
    finally:
        session.close()


def reject_proposal(proposal_id: str, approver_id: str, comment: str) -> dict[str, Any]:
    """Reject a pending proposal with a required comment; never alters sandbox."""
    clean_comment = (comment or "").strip()
    if len(clean_comment) < 3:
        raise ApprovalError(400, "Rejection comment is required (minimum 3 characters).")

    session = get_app_session()
    try:
        proposal = (
            session.execute(
                select(Proposal).where(Proposal.id == proposal_id).with_for_update()
            )
            .scalars()
            .first()
        )
        if proposal is None:
            raise ApprovalError(404, "Proposal not found.")

        existing_approval = (
            session.execute(select(Approval).where(Approval.proposal_id == proposal_id))
            .scalars()
            .first()
        )
        if proposal.status != "PENDING" or existing_approval is not None:
            raise ApprovalError(
                409, f"Proposal already finalized with status {proposal.status}."
            )

        now = utc_now()
        if now > _ensure_tz(proposal.expires_at):
            proposal.status = "EXPIRED"
            session.commit()
            PROPOSAL_DECISIONS_TOTAL.labels(decision="expired").inc()
            raise ApprovalError(410, "Proposal approval window (30 minutes) has expired.")

        ctx_token = current_run_id.set(proposal.run_id)
        try:
            approval = Approval(
                proposal_id=proposal.id,
                decision="REJECTED",
                approver_id=approver_id,
                comment=clean_comment,
                created_at=now,
            )
            proposal.status = "REJECTED"
            session.add(approval)
            session.add(
                AuditLog(
                    run_id=proposal.run_id,
                    event_type="PROPOSAL_REJECTED",
                    actor=approver_id,
                    details_json={
                        "proposal_id": proposal.id,
                        "comment": clean_comment,
                    },
                    created_at=now,
                )
            )
            session.commit()
            PROPOSAL_DECISIONS_TOTAL.labels(decision="rejected").inc()
            logger.info("Rejected proposal %s", proposal.id, extra={"event": "proposal_rejected"})

            return {
                "proposal_id": proposal.id,
                "run_id": proposal.run_id,
                "decision": "REJECTED",
                "status": proposal.status,
                "approver_id": approver_id,
                "comment": clean_comment,
            }
        finally:
            current_run_id.reset(ctx_token)
    finally:
        session.close()
