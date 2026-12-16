import subprocess
import sys
import time
from pathlib import Path

from sqlalchemy import text

from app.db import get_app_engine, get_sandbox_admin_engine
from app.seed import seed_sandbox_if_empty

BACKEND_DIR = Path(__file__).resolve().parent.parent


def wait_for_databases(max_attempts: int = 30) -> None:
    for attempt in range(1, max_attempts + 1):
        try:
            with get_app_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
            with get_sandbox_admin_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
            return
        except Exception as exc:
            if attempt == max_attempts:
                raise RuntimeError(
                    f"Databases not ready after {max_attempts} attempts: {exc}"
                ) from exc
            time.sleep(2)


def main() -> None:
    wait_for_databases()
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
    counts = seed_sandbox_if_empty()
    print(f"Startup migrations & seed complete: {counts}", flush=True)


if __name__ == "__main__":
    main()
