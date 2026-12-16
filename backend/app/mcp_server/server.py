from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from app.guardrails.sql_validator import SqlValidationError
from app.tools.db_tools import describe_table, explain_query, list_tables, search_notes

mcp = MCPServer("query-doctor-readonly")


@mcp.tool(
    name="list_tables",
    description="List sandbox tables and estimated row counts (read-only).",
)
def mcp_list_tables() -> dict[str, Any]:
    return list_tables()


@mcp.tool(
    name="describe_table",
    description="Describe columns, estimated row counts, and indexes for one sandbox table.",
)
def mcp_describe_table(table_name: str) -> dict[str, Any]:
    try:
        return describe_table(table_name)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool(
    name="explain_query",
    description="Run EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) on a single read-only SELECT query.",
)
def mcp_explain_query(sql: str) -> dict[str, Any]:
    try:
        return explain_query(sql)
    except SqlValidationError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool(
    name="search_notes",
    description="Search PostgreSQL indexing/pagination/N+1 notes and return cited filenames.",
)
def mcp_search_notes(query: str, top_k: int = 3) -> dict[str, Any]:
    return search_notes(query, top_k=top_k)


if __name__ == "__main__":
    mcp.run()
