import json

import anyio
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from app.mcp_server.server import mcp


def test_mcp_exposes_only_four_read_only_tools():
    async def _check():
        tools = await mcp.list_tools()
        return {t.name for t in tools}

    tool_names = anyio.run(_check)
    assert tool_names == {"list_tables", "describe_table", "explain_query", "search_notes"}
    assert "propose_index" not in tool_names
    assert "approve_proposal" not in tool_names
    assert "reject_proposal" not in tool_names


def test_mcp_tools_execute_read_only_and_reject_unsafe_sql():
    async def _run():
        tables_res = await mcp.call_tool("list_tables", {})
        desc_res = await mcp.call_tool("describe_table", {"table_name": "orders"})
        notes_res = await mcp.call_tool("search_notes", {"query": "composite index", "top_k": 2})
        explain_res = await mcp.call_tool(
            "explain_query",
            {"sql": "SELECT id, status FROM orders WHERE status = 'PENDING' LIMIT 10"},
        )
        return tables_res, desc_res, notes_res, explain_res

    tables_res, desc_res, notes_res, explain_res = anyio.run(_run)

    tables_text = "".join(
        getattr(c, "text", "") for c in tables_res.content
    )
    assert "orders" in tables_text

    desc_text = "".join(getattr(c, "text", "") for c in desc_res.content)
    assert "orders_pkey" in desc_text

    notes_text = "".join(getattr(c, "text", "") for c in notes_res.content)
    assert ".md" in notes_text

    explain_text = "".join(getattr(c, "text", "") for c in explain_res.content)
    parsed_explain = json.loads(explain_text)
    assert parsed_explain["execution_time_ms"] > 0

    async def _bad_explain():
        return await mcp.call_tool("explain_query", {"sql": "DROP TABLE orders"})

    with pytest.raises(ToolError):
        anyio.run(_bad_explain)
