"""Tests for Google ADK Agent integration."""

import pytest
from httpx import ASGITransport, AsyncClient
from openflexure_agent.adk.direct_tools import OpenFlexureDirectTools, get_all_direct_tools
from openflexure_agent.adk.agent import (
    create_autonomous_scanner_agent,
    create_microscope_operator_agent,
)
from openflexure_agent.client.api_client import OpenFlexureClient
from openflexure_agent.mock.mock_server import create_mock_app


@pytest.fixture
def mock_client():
    app = create_mock_app()
    client = OpenFlexureClient(base_url="http://test")
    client._async_client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    return client


@pytest.mark.asyncio
async def test_direct_tools_execution(mock_client):
    tools = OpenFlexureDirectTools(client=mock_client)

    # Move stage
    res = await tools.move_stage(x=300, y=400, z=50)
    assert res["status"] == "success"
    assert res["position"]["x"] == 300
    assert res["position"]["y"] == 400

    # Get position
    pos = await tools.get_stage_position()
    assert pos["x"] == 300

    # Zero
    zero_res = await tools.zero_stage()
    assert zero_res["status"] == "success"
    assert zero_res["position"]["x"] == 0

    # Autofocus
    af_res = await tools.run_autofocus(dz=50)
    assert af_res["status"] == "success"
    assert af_res["final_position"]["z"] == 1500

    # Capture
    cap_res = await tools.capture_image(filename="adk_capture")
    assert cap_res["status"] == "success"

    # List captures
    captures = await tools.list_captures()
    assert len(captures) > 0


def test_adk_agent_instantiation(mock_client):
    # Agent with direct tools
    agent = create_microscope_operator_agent(
        model="gemini-2.0-flash",
        use_mcp=False,
        client=mock_client,
    )
    assert agent.name == "microscope_operator"
    assert len(agent.tools) > 0

    # Agent with McpToolset
    mcp_agent = create_microscope_operator_agent(
        model="gemini-2.0-flash",
        use_mcp=True,
    )
    assert mcp_agent.name == "microscope_operator"
    assert len(mcp_agent.tools) == 1

    # Scanner agent
    scanner = create_autonomous_scanner_agent(
        model="gemini-2.0-flash",
        use_mcp=False,
        client=mock_client,
    )
    assert scanner.name == "scanner_specialist"
