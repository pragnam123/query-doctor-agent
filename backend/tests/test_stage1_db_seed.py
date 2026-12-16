import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db import get_app_engine, get_sandbox_ddl_engine, get_sandbox_ro_engine
from app.seed import seed_sandbox_if_empty


def test_app_tables_exist():
    engine = get_app_engine()
    with engine.connect() as conn:
        tables = {
            row[0]
            for row in conn.execute(
                text(
                    "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
                )
            ).fetchall()
        }
    assert {"agent_runs", "agent_steps", "proposals", "approvals", "audit_log"}.issubset(tables)


def test_sandbox_seeded_over_300k_rows_deterministically():
    ro_engine = get_sandbox_ro_engine()
    with ro_engine.connect() as conn:
        customers = conn.execute(text("SELECT COUNT(*) FROM customers")).scalar_one()
        orders = conn.execute(text("SELECT COUNT(*) FROM orders")).scalar_one()
        order_items = conn.execute(text("SELECT COUNT(*) FROM order_items")).scalar_one()
        first_customer = conn.execute(
            text("SELECT email, tier, country FROM customers WHERE id = 1")
        ).fetchone()

    assert customers == 10_000
    assert orders == 100_000
    assert order_items == 200_000
    assert customers + orders + order_items == 310_000
    assert first_customer is not None
    assert first_customer[0] == "customer.1@example.com"

    # Second call must be idempotent
    second_counts = seed_sandbox_if_empty()
    assert second_counts == {
        "customers": 10_000,
        "orders": 100_000,
        "order_items": 200_000,
    }


def test_sandbox_has_no_secondary_indexes_initially():
    ro_engine = get_sandbox_ro_engine()
    with ro_engine.connect() as conn:
        secondary_indexes = conn.execute(
            text(
                """
                SELECT indexname FROM pg_indexes
                WHERE schemaname = 'public'
                  AND tablename IN ('customers', 'orders', 'order_items')
                  AND indexname NOT LIKE '%_pkey'
                """
            )
        ).fetchall()
    assert secondary_indexes == []


def test_sandbox_ro_role_blocks_writes_and_ddl():
    ro_engine = get_sandbox_ro_engine()
    with pytest.raises(DBAPIError):
        with ro_engine.begin() as conn:
            conn.execute(text("CREATE INDEX idx_forbidden ON orders (status)"))

    with pytest.raises(DBAPIError):
        with ro_engine.begin() as conn:
            conn.execute(text("DELETE FROM orders WHERE id = 1"))


def test_sandbox_ddl_role_can_create_and_drop_index():
    ddl_engine = get_sandbox_ddl_engine()
    with ddl_engine.begin() as conn:
        conn.execute(text("CREATE INDEX idx_stage1_smoke ON orders (status)"))
        conn.execute(text("DROP INDEX idx_stage1_smoke"))
