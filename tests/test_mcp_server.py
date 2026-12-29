import asyncio
import json
import sys
import uuid
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.mcp import server
from app.services.auth import User


def test_w06_mcp_server_advertises_only_workflow_tools():
    async def inspect_tools():
        params = StdioServerParameters(command=sys.executable, args=["-m", "app.mcp.server"])
        async with stdio_client(params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                response = await session.list_tools()
                return {tool.name for tool in response.tools}

    tools = asyncio.run(inspect_tools())
    assert tools == {
        "retrieve_project_documents", "retrieve_jira_project", "retrieve_jira_sprint",
        "retrieve_jira_issue_details",
        "create_evidence_report", "resolve_oversized_report", "get_report_status", "send_approved_report",
    }


def test_mcp_report_tool_rejects_invalid_model_selected_title():
    with patch("app.mcp.server._authorized_user", return_value=(User(4, "ALPHA", "ALPHA", False), uuid.uuid4())), patch(
        "app.mcp.server.generate_report"
    ) as generate:
        result = asyncio.run(server.create_evidence_report(
            user_id=4, project_id="ALPHA", session_id=str(uuid.uuid4()), request="Create report",
            title="wrong-title",
        ))

    assert json.loads(result)["status"] == "invalid_title"
    generate.assert_not_called()