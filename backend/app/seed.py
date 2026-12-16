import random
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Engine, text

from app.config import get_settings
from app.db import get_sandbox_admin_engine

BASE_TIME = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
TIERS = ("FREE", "FREE", "STANDARD", "PRO", "ENTERPRISE")
COUNTRIES = ("US", "GB", "DE", "IN", "CA", "SG", "AU", "FR")
STATUSES = ("COMPLETED", "COMPLETED", "COMPLETED", "PENDING", "CANCELLED", "REFUNDED")
CURRENCIES = ("USD", "EUR", "GBP", "INR")
METHODS = ("CARD", "BANK_TRANSFER", "UPI", "WALLET")
CATEGORIES = ("ELECTRONICS", "BOOKS", "CLOTHING", "HOME", "SOFTWARE", "GROCERY")


def seed_sandbox_if_empty(
    engine: Engine | None = None,
    customers_count: int | None = None,
    orders_count: int | None = None,
    order_items_count: int | None = None,
    random_seed: int | None = None,
) -> dict[str, int]:
    settings = get_settings()
    target_engine = engine or get_sandbox_admin_engine()
    n_customers = customers_count if customers_count is not None else settings.seed_customers
    n_orders = orders_count if orders_count is not None else settings.seed_orders
    n_items = order_items_count if order_items_count is not None else settings.seed_order_items
    seed_val = random_seed if random_seed is not None else settings.seed_random_seed

    with target_engine.begin() as conn:
        existing = conn.execute(text("SELECT COUNT(*) FROM customers")).scalar_one()
        if existing and existing > 0:
            orders_existing = conn.execute(text("SELECT COUNT(*) FROM orders")).scalar_one()
            items_existing = conn.execute(text("SELECT COUNT(*) FROM order_items")).scalar_one()
            return {
                "customers": int(existing),
                "orders": int(orders_existing),
                "order_items": int(items_existing),
            }

    rng = random.Random(seed_val)
    raw_conn = target_engine.raw_connection()
    try:
        cur: Any = raw_conn.cursor()
        try:
            with cur.copy(
                "COPY customers (id, full_name, email, tier, country, created_at) FROM STDIN"
            ) as copy:
                for cid in range(1, n_customers + 1):
                    ts = BASE_TIME + timedelta(seconds=rng.randint(0, 365 * 24 * 3600))
                    copy.write_row(
                        (
                            cid,
                            f"Customer {cid}",
                            f"customer.{cid}@example.com",
                            rng.choice(TIERS),
                            rng.choice(COUNTRIES),
                            ts,
                        )
                    )

            with cur.copy(
                "COPY orders (id, customer_id, status, total_cents, currency, "
                "payment_method, created_at) FROM STDIN"
            ) as copy:
                for oid in range(1, n_orders + 1):
                    ts = BASE_TIME + timedelta(seconds=rng.randint(0, 365 * 24 * 3600))
                    copy.write_row(
                        (
                            oid,
                            rng.randint(1, n_customers),
                            rng.choice(STATUSES),
                            rng.randint(500, 250_000),
                            rng.choice(CURRENCIES),
                            rng.choice(METHODS),
                            ts,
                        )
                    )

            with cur.copy(
                "COPY order_items (id, order_id, product_sku, category, quantity, "
                "unit_price_cents, created_at) FROM STDIN"
            ) as copy:
                for iid in range(1, n_items + 1):
                    ts = BASE_TIME + timedelta(seconds=rng.randint(0, 365 * 24 * 3600))
                    sku = f"SKU-{rng.randint(1, 5000):05d}"
                    copy.write_row(
                        (
                            iid,
                            rng.randint(1, n_orders),
                            sku,
                            rng.choice(CATEGORIES),
                            rng.randint(1, 5),
                            rng.randint(100, 50_000),
                            ts,
                        )
                    )
        finally:
            cur.close()
        raw_conn.commit()
    finally:
        raw_conn.close()

    with target_engine.begin() as conn:
        conn.execute(
            text(
                "SELECT setval(pg_get_serial_sequence('customers', 'id'), "
                "COALESCE((SELECT MAX(id) FROM customers), 1))"
            )
        )
        conn.execute(
            text(
                "SELECT setval(pg_get_serial_sequence('orders', 'id'), "
                "COALESCE((SELECT MAX(id) FROM orders), 1))"
            )
        )
        conn.execute(
            text(
                "SELECT setval(pg_get_serial_sequence('order_items', 'id'), "
                "COALESCE((SELECT MAX(id) FROM order_items), 1))"
            )
        )

    # ANALYZE outside transaction or via autocommit so PostgreSQL planner stats are up to date
    with target_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text("ANALYZE customers"))
        conn.execute(text("ANALYZE orders"))
        conn.execute(text("ANALYZE order_items"))

    return {
        "customers": n_customers,
        "orders": n_orders,
        "order_items": n_items,
    }


if __name__ == "__main__":
    counts = seed_sandbox_if_empty()
    print(f"Seeded sandbox: {counts}")
