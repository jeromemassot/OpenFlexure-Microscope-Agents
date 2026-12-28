"""Tests for OpenFlexure MCP Server."""

import pytest
from httpx import ASGITransport, AsyncClient

from openflexure_agent.client.api_client import OpenFlexureClient
from openflexure_agent.mcp.server import create_mcp_server
from openflexure_agent.mock.mock_server import create_mock_app


@pytest.fixture
def mcp_server_instance():
    app = create_mock_app()
    client = OpenFlexureClient(base_url="http://test")
    client._async_client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    server = create_mcp_server(client=client)
    return server


@pytest.mark.asyncio
async def test_mcp_tools_listing(mcp_server_instance):
    tools = await mcp_server_instance.list_tools()
    tool_names = [t.name for t in tools]
    assert "move_stage" in tool_names
    assert "zero_stage" in tool_names
    assert "get_stage_position" in tool_names
    assert "capture_image" in tool_names
    assert "run_autofocus" in tool_names
    assert "run_tile_scan" in tool_names
    assert "list_captures" in tool_names
    assert "get_microscope_state" in tool_names
    assert "inspect_microscope_field" in tool_names


def _extract_mcp_content(res):
    """Support both mcp v2 CallToolResult (.is_error, .content) and mcp v1 (content_list, structured) tuple."""
    if hasattr(res, "is_error"):
        assert not res.is_error
        return res.content
    if isinstance(res, tuple):
        return res[0]
    return res


@pytest.mark.asyncio
async def test_mcp_move_and_zero_tool(mcp_server_instance):
    # Move
    res = await mcp_server_instance.call_tool("move_stage", {"x": 200, "y": 300, "z": 40})
    content = _extract_mcp_content(res)
    assert "x=200, y=300, z=40" in content[0].text

    # Position
    pos_res = await mcp_server_instance.call_tool("get_stage_position", {})
    _extract_mcp_content(pos_res)

    # Zero
    zero_res = await mcp_server_instance.call_tool("zero_stage", {})
    zero_content = _extract_mcp_content(zero_res)
    assert "zeroed to (0, 0, 0)" in zero_content[0].text


@pytest.mark.asyncio
async def test_mcp_capture_and_autofocus(mcp_server_instance):
    # Autofocus
    af_res = await mcp_server_instance.call_tool("run_autofocus", {"dz": 50})
    _extract_mcp_content(af_res)

    # Capture
    cap_res = await mcp_server_instance.call_tool("capture_image", {"filename": "mcp_test"})
    _extract_mcp_content(cap_res)

    # List
    list_res = await mcp_server_instance.call_tool("list_captures", {})
    _extract_mcp_content(list_res)


@pytest.mark.asyncio
async def test_mcp_resources_and_prompts(mcp_server_instance):
    # Resources
    resources = await mcp_server_instance.list_resources()
    resource_uris = [str(r.uri) for r in resources]
    assert "microscope://state" in resource_uris
    assert "microscope://settings" in resource_uris

    # Prompts
    prompts = await mcp_server_instance.list_prompts()
    prompt_names = [p.name for t in [prompts] for p in t]
    assert "find_and_capture_sample" in prompt_names
    assert "grid_scan_area" in prompt_names
    assert "classify_sample_tissue" in prompt_names


def test_mcp_manager_safe_launch_command():
    from pathlib import Path

    import pytest as _pytest

    from openflexure_agent.ui.mcp_manager import MCPServerManager

    cmd_sse = MCPServerManager.build_launch_command(transport="sse", port=8123)
    assert "-c" not in cmd_sse
    assert cmd_sse[1:] == ["-m", "openflexure_agent.cli", "mcp", "--transport", "sse", "--port", "8123"]

    cmd_stdio = MCPServerManager.build_launch_command(transport="stdio", port=8000)
    assert "-c" not in cmd_stdio
    assert cmd_stdio[1:] == ["-m", "openflexure_agent.cli", "mcp", "--transport", "stdio"]

    with _pytest.raises(ValueError):
        MCPServerManager.build_launch_command(transport="sse'; import os; '", port=8000)

    with _pytest.raises(ValueError):
        MCPServerManager.build_launch_command(transport="sse", port=70000)

    # Verify openflexure_agent/mcp/server.py defines the explicit stdio __main__ entrypoint
    server_src = Path("openflexure_agent/mcp/server.py").read_text(encoding="utf-8")
    assert 'mcp_server.run(transport="stdio")' in server_src

