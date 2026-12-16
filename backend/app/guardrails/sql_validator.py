import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError


class SqlValidationError(ValueError):
    """Raised when submitted SQL fails read-only SELECT validation."""


FORBIDDEN_NODE_TYPES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Create,
    exp.Alter,
    exp.Command,
    exp.Merge,
    exp.Into,
    exp.Lock,
    exp.Transaction,
    exp.Commit,
    exp.Rollback,
    exp.Set,
    exp.Copy,
)

FORBIDDEN_FUNCTIONS = {
    "pg_sleep",
    "pg_terminate_backend",
    "pg_cancel_backend",
    "pg_read_file",
    "pg_read_binary_file",
    "pg_ls_dir",
    "lo_import",
    "lo_export",
    "dblink",
    "dblink_exec",
}


def validate_select_sql(sql_text: str) -> str:
    """Validate that input contains exactly one read-only PostgreSQL SELECT statement.

    Returns normalized PostgreSQL SQL with SQL comments stripped.
    """
    if not sql_text or not sql_text.strip():
        raise SqlValidationError("SQL query must not be empty.")

    try:
        parsed = sqlglot.parse(sql_text, read="postgres")
    except ParseError as exc:
        raise SqlValidationError(f"Invalid SQL syntax: {exc}") from exc

    statements = [stmt for stmt in parsed if stmt is not None]
    if len(statements) != 1:
        raise SqlValidationError(
            "Exactly one SQL statement is allowed; multiple statements rejected."
        )

    stmt = statements[0]
    if not isinstance(stmt, exp.Select):
        raise SqlValidationError(
            f"Only a single SELECT statement is allowed (got {type(stmt).__name__})."
        )

    if stmt.args.get("into") is not None:
        raise SqlValidationError("SELECT INTO is not allowed.")

    for node in stmt.walk():
        if isinstance(node, FORBIDDEN_NODE_TYPES):
            raise SqlValidationError(
                f"Forbidden SQL operation detected: {type(node).__name__}."
            )
        if isinstance(node, exp.Anonymous):
            fn_name = (node.name or "").lower()
            if fn_name in FORBIDDEN_FUNCTIONS:
                raise SqlValidationError(f"Forbidden SQL function detected: {fn_name}.")
        elif isinstance(node, exp.Func):
            fn_name = (node.sql_name() or "").lower()
            if fn_name in FORBIDDEN_FUNCTIONS:
                raise SqlValidationError(f"Forbidden SQL function detected: {fn_name}.")

    return stmt.sql(dialect="postgres", comments=False)
