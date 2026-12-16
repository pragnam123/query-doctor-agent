"""Grant USAGE and CREATE on schema public to sandbox_ddl

Revision ID: 002_grant_schema_ddl
Revises: 001_sandbox_schema
Create Date: 2026-12-16
"""
from alembic import op

revision = "002_grant_schema_ddl"
down_revision = "001_sandbox_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("GRANT USAGE, CREATE ON SCHEMA public TO sandbox_ddl;")


def downgrade() -> None:
    op.execute("REVOKE CREATE ON SCHEMA public FROM sandbox_ddl;")
