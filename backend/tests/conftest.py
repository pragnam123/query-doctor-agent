import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import text

from app.db import (
    get_app_engine,
    get_sandbox_admin_engine,
    get_sandbox_ddl_engine,
    get_sandbox_ro_engine,
    reset_engines,
)
from app.seed import seed_sandbox_if_empty

BACKEND_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session", autouse=True)
def migrate_and_seed_databases():
    os.environ.setdefault(
        "APP_DB_URL", "postgresql+psycopg://app_user:app_pass@postgres-app:5432/app_db"
    )
    os.environ.setdefault(
        "SANDBOX_ADMIN_DB_URL",
        "postgresql+psycopg://sandbox_admin:sandbox_admin_pass@postgres-sandbox:5432/sandbox_db",
    )
    os.environ.setdefault(
        "SANDBOX_RO_DB_URL",
        "postgresql+psycopg://sandbox_ro:sandbox_ro_pass@postgres-sandbox:5432/sandbox_db",
    )
    os.environ.setdefault(
        "SANDBOX_DDL_DB_URL",
        "postgresql+psycopg://sandbox_ddl:sandbox_ddl_pass@postgres-sandbox:5432/sandbox_db",
    )
    os.environ["LLM_PROVIDER"] = "fake"  # tests must never call a real model endpoint
    os.environ["APPROVER_TOKEN"] = "test-approver-token"  # the tests send exactly this token

    reset_engines()

    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", "head"],
        cwd=BACKEND_DIR,
        check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic_sandbox.ini", "upgrade", "head"],
        cwd=BACKEND_DIR,
        check=True,
    )

    seed_sandbox_if_empty()

    # Clean up any leftover non-primary indexes on sandbox before test session
    ddl_engine = get_sandbox_ddl_engine()
    with ddl_engine.begin() as conn:
        rows = conn.execute(
            text(
                """
                SELECT indexname FROM pg_indexes
                WHERE schemaname = 'public'
                  AND tablename IN ('customers', 'orders', 'order_items')
                  AND indexname NOT LIKE '%_pkey'
                """
            )
        ).fetchall()
        for (idx_name,) in rows:
            conn.execute(text(f'DROP INDEX IF EXISTS "{idx_name}"'))

    yield

    reset_engines()
    get_app_engine().dispose()
    get_sandbox_admin_engine().dispose()
    get_sandbox_ro_engine().dispose()
    get_sandbox_ddl_engine().dispose()
