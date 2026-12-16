from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db import get_sandbox_ddl_engine, get_sandbox_ro_engine
from app.main import app

client = TestClient(app)
AUTH_HEADERS = {"Authorization": "Bearer test-approver-token", "X-Approver-Id": "alice"}


def _drop_index_if_exists(index_name: str) -> None:
    with get_sandbox_ddl_engine().begin() as conn:
        conn.execute(text(f'DROP INDEX IF EXISTS "{index_name}"'))


def test_full_approve_apply_and_remeasure_flow():
    index_name = "idx_orders_status_created_at"
    _drop_index_if_exists(index_name)
    try:
        res = client.post(
            "/api/runs",
            json={
                "sql": (
                    "SELECT id, total_cents FROM orders "
                    "WHERE status = 'PENDING' ORDER BY created_at DESC LIMIT 25"
                )
            },
        )
        assert res.status_code == 201
        body = res.json()
        assert body["status"] == "PROPOSED"
        prop = body["proposal"]
        assert prop is not None
        assert prop["status"] == "PENDING"
        assert prop["table_name"] == "orders"
        assert prop["columns"] == ["status", "created_at"]
        before_ms = prop["before_execution_ms"]
        assert before_ms > 0

        # Confirm index is NOT yet applied before approval
        with get_sandbox_ro_engine().connect() as conn:
            found = conn.execute(
                text("SELECT indexname FROM pg_indexes WHERE indexname = :n"), {"n": index_name}
            ).fetchone()
            assert found is None

        # Approve and apply
        approve_res = client.post(
            f"/api/proposals/{prop['id']}/approve",
            json={"comment": "Verified Seq Scan on 100k orders; safe to create composite index."},
            headers=AUTH_HEADERS,
        )
        assert approve_res.status_code == 200
        approved = approve_res.json()
        assert approved["decision"] == "APPROVED"
        assert approved["applied_index_name"] == index_name
        assert approved["after_execution_ms"] < before_ms
        assert "Index" in (approved["after_top_node"] or "") or any(
            "Index" in n["node_type"] for n in approved["after_node_summary"]
        )

        # Verify run detail & history reflect applied proposal + audit log
        detail = client.get(f"/api/runs/{body['id']}").json()
        assert detail["proposal"]["status"] == "APPLIED"
        assert detail["approval"]["decision"] == "APPROVED"
        assert detail["approval"]["approver_id"] == "alice"
        events = [a["event_type"] for a in detail["audit_log"]]
        assert "PROPOSAL_CREATED" in events
        assert "PROPOSAL_APPROVED_AND_APPLIED" in events

        history = client.get("/api/runs").json()
        assert any(r["id"] == body["id"] and r["proposal_status"] == "APPLIED" for r in history)
    finally:
        _drop_index_if_exists(index_name)


def test_reject_flow_never_creates_index():
    index_name = "idx_order_items_category"
    _drop_index_if_exists(index_name)
    try:
        res = client.post(
            "/api/runs",
            json={
                "sql": (
                    "SELECT id, product_sku FROM order_items "
                    "WHERE category = 'SOFTWARE' LIMIT 20"
                )
            },
        )
        assert res.status_code == 201
        prop_id = res.json()["proposal"]["id"]

        rej = client.post(
            f"/api/proposals/{prop_id}/reject",
            json={"comment": "Deferring index until write amplification impact is reviewed."},
            headers=AUTH_HEADERS,
        )
        assert rej.status_code == 200
        assert rej.json()["decision"] == "REJECTED"
        assert rej.json()["status"] == "REJECTED"

        # Confirm index does not exist in sandbox
        with get_sandbox_ro_engine().connect() as conn:
            found = conn.execute(
                text("SELECT indexname FROM pg_indexes WHERE indexname = :n"), {"n": index_name}
            ).fetchone()
            assert found is None

        # Cannot approve an already rejected proposal
        retry = client.post(
            f"/api/proposals/{prop_id}/approve",
            json={"comment": "Trying to approve after rejection."},
            headers=AUTH_HEADERS,
        )
        assert retry.status_code == 409
    finally:
        _drop_index_if_exists(index_name)
