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


@pytest.mark.asyncio
async def test_mcp_move_and_zero_tool(mcp_server_instance):
    # Move
    res = await mcp_server_instance.call_tool("move_stage", {"x": 200, "y": 300, "z": 40})
    assert not res.is_error
    assert "x=200, y=300, z=40" in res.content[0].text

    # Position
    pos_res = await mcp_server_instance.call_tool("get_stage_position", {})
    assert not pos_res.is_error

    # Zero
    zero_res = await mcp_server_instance.call_tool("zero_stage", {})
    assert not zero_res.is_error
    assert "zeroed to (0, 0, 0)" in zero_res.content[0].text


@pytest.mark.asyncio
async def test_mcp_capture_and_autofocus(mcp_server_instance):
    # Autofocus
    af_res = await mcp_server_instance.call_tool("run_autofocus", {"dz": 50})
    assert not af_res.is_error

    # Capture
    cap_res = await mcp_server_instance.call_tool("capture_image", {"filename": "mcp_test"})
    assert not cap_res.is_error

    # List
    list_res = await mcp_server_instance.call_tool("list_captures", {})
    assert not list_res.is_error


@pytest.mark.asyncio
async def test_mcp_resources_and_prompts(mcp_server_instance):
    # Resources
    resources = await mcp_server_instance.list_resources()
    resource_uris = [str(r.uri) for r in resources]
    assert "microscope://state" in resource_uris
    assert "microscope://settings" in resource_uris

    # Prompts
    prompts = await mcp_server_instance.list_prompts()
    prompt_names = [p.name for p in prompts]
    assert "find_and_capture_sample" in prompt_names
    assert "grid_scan_area" in prompt_names
    assert "classify_sample_tissue" in prompt_names
