"""Create sandbox schema (customers, orders, order_items) and least-privilege roles

Revision ID: 001_sandbox_schema
Revises:
Create Date: 2026-12-16
"""
from alembic import op

revision = "001_sandbox_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sandbox_ro') THEN
                CREATE ROLE sandbox_ro LOGIN PASSWORD 'sandbox_ro_pass'
                    NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sandbox_ddl') THEN
                CREATE ROLE sandbox_ddl LOGIN PASSWORD 'sandbox_ddl_pass'
                    NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
            END IF;
        END $$;

        ALTER ROLE sandbox_ro SET default_transaction_read_only = on;
        ALTER ROLE sandbox_ro SET statement_timeout = '5000';
        ALTER ROLE sandbox_ddl SET statement_timeout = '60000';

        CREATE TABLE customers (
            id         BIGSERIAL PRIMARY KEY,
            full_name  VARCHAR(120) NOT NULL,
            email      VARCHAR(160) NOT NULL,
            tier       VARCHAR(24)  NOT NULL,
            country    VARCHAR(2)   NOT NULL,
            created_at TIMESTAMPTZ  NOT NULL
        );

        CREATE TABLE orders (
            id             BIGSERIAL PRIMARY KEY,
            customer_id    BIGINT      NOT NULL REFERENCES customers (id),
            status         VARCHAR(24) NOT NULL,
            total_cents    BIGINT      NOT NULL,
            currency       VARCHAR(3)  NOT NULL,
            payment_method VARCHAR(24) NOT NULL,
            created_at     TIMESTAMPTZ NOT NULL
        );

        CREATE TABLE order_items (
            id               BIGSERIAL PRIMARY KEY,
            order_id         BIGINT      NOT NULL REFERENCES orders (id),
            product_sku      VARCHAR(40) NOT NULL,
            category         VARCHAR(40) NOT NULL,
            quantity         INTEGER     NOT NULL,
            unit_price_cents BIGINT      NOT NULL,
            created_at       TIMESTAMPTZ NOT NULL
        );

        -- sandbox_ddl owns sandbox tables so it can create indexes without superuser privileges
        ALTER TABLE customers OWNER TO sandbox_ddl;
        ALTER TABLE orders OWNER TO sandbox_ddl;
        ALTER TABLE order_items OWNER TO sandbox_ddl;

        GRANT USAGE ON SCHEMA public TO sandbox_ro;
        GRANT SELECT ON customers, orders, order_items TO sandbox_ro;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS order_items;
        DROP TABLE IF EXISTS orders;
        DROP TABLE IF EXISTS customers;
        """
    )
