import hashlib
import re
from dataclasses import dataclass

from sqlalchemy import Connection, text

IDENTIFIER_RE = re.compile(r"^[a-z_][a-z0-9_]*$")


class ProposalValidationError(ValueError):
    """Raised when a structured index proposal fails schema or format validation."""


@dataclass(frozen=True)
class ValidatedIndexPlan:
    table_name: str
    columns: list[str]
    sort_orders: list[str]
    index_name: str
    ddl_sql: str


def _validate_identifier(name: str, kind: str) -> str:
    cleaned = (name or "").strip()
    if not IDENTIFIER_RE.match(cleaned):
        raise ProposalValidationError(f"Invalid {kind} identifier: {name!r}")
    return cleaned


def _build_index_name(table_name: str, columns: list[str]) -> str:
    raw = f"idx_{table_name}_{'_'.join(columns)}"
    if len(raw) <= 63:
        return raw
    suffix = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]
    return f"{raw[:54]}_{suffix}"


def validate_and_build_create_index(
    conn: Connection,
    table_name: str,
    columns: list[str],
    sort_orders: list[str] | None = None,
) -> ValidatedIndexPlan:
    """Validate table/column names against PostgreSQL schema and build safe CREATE INDEX DDL."""
    safe_table = _validate_identifier(table_name, "table")

    if not columns or len(columns) > 4:
        raise ProposalValidationError("Proposal must specify between 1 and 4 index columns.")

    safe_cols: list[str] = []
    seen_cols: set[str] = set()
    for col in columns:
        safe_col = _validate_identifier(col, "column")
        if safe_col in seen_cols:
            raise ProposalValidationError(f"Duplicate column in index proposal: {safe_col}")
        seen_cols.add(safe_col)
        safe_cols.append(safe_col)

    if not sort_orders:
        safe_orders = ["ASC"] * len(safe_cols)
    else:
        if len(sort_orders) != len(safe_cols):
            raise ProposalValidationError(
                "sort_orders length must match columns length."
            )
        safe_orders = []
        for order in sort_orders:
            norm = (order or "").strip().upper()
            if norm not in {"ASC", "DESC"}:
                raise ProposalValidationError(
                    f"Invalid sort order {order!r}; expected ASC or DESC."
                )
            safe_orders.append(norm)

    table_exists = conn.execute(
        text(
            """
            SELECT 1 FROM information_schema.tables
            WHERE table_schema = 'public' AND table_type = 'BASE TABLE' AND table_name = :t
            """
        ),
        {"t": safe_table},
    ).fetchone()
    if table_exists is None:
        raise ProposalValidationError(f"Table {safe_table!r} does not exist in sandbox schema.")

    col_rows = conn.execute(
        text(
            """
            SELECT column_name FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = :t
            """
        ),
        {"t": safe_table},
    ).fetchall()
    real_columns = {row[0] for row in col_rows}

    missing = [c for c in safe_cols if c not in real_columns]
    if missing:
        raise ProposalValidationError(
            f"Columns {missing} do not exist on table {safe_table!r}."
        )

    index_name = _build_index_name(safe_table, safe_cols)
    col_defs = ", ".join(f'"{col}" {order}' for col, order in zip(safe_cols, safe_orders))
    ddl_sql = f'CREATE INDEX IF NOT EXISTS "{index_name}" ON "{safe_table}" ({col_defs})'

    return ValidatedIndexPlan(
        table_name=safe_table,
        columns=safe_cols,
        sort_orders=safe_orders,
        index_name=index_name,
        ddl_sql=ddl_sql,
    )
