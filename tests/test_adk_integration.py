"""Tests for Google ADK Agent integration."""

import pytest
from pathlib import Path
from httpx import ASGITransport, AsyncClient
from openflexure_agent.adk.direct_tools import OpenFlexureDirectTools, get_all_direct_tools
from openflexure_agent.adk.agent import (
    create_agent_by_role,
    create_autonomous_scanner_agent,
    create_medical_assistant_agent,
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

    # Capture (by default OPENFLEXURE_SAVE_ON_MICROSCOPE=false, so capture is taken in RAM, saved locally only, with no microscope output/path)
    cap_res = await tools.capture_image(filename="adk_capture")
    assert cap_res["status"] == "success"
    assert cap_res.get("saved_locally") is True
    assert "output" not in cap_res
    assert "path" not in cap_res
    assert "local_path" in cap_res
    assert Path(cap_res["local_path"]).exists()

    # List captures (must be empty because nothing was saved on microscope)
    captures = await tools.list_captures()
    assert len(captures) == 0

    # Tile scan saves tiles in subfolder under default_capture_dir and removes them from microscope when save_on_microscope=False
    scan_res = await tools.run_tile_scan(folder_name="sample_batch_01", grid_x=2, grid_y=2, filename="batch_scan")
    assert scan_res["status"] == "success"
    assert scan_res["folder_name"] == "sample_batch_01"
    assert scan_res["saved_locally"] is True
    assert "output" not in scan_res
    assert scan_res["saved_tiles_count"] == 4
    assert Path(scan_res["local_folder"]).exists()
    for saved_tile in scan_res["saved_files"]:
        assert Path(saved_tile).exists()
        assert Path(saved_tile).parent == Path(scan_res["local_folder"])
    assert len(await tools.list_captures()) == 0

    # Medical inspection field tool
    fov_res = await tools.inspect_microscope_field(run_autofocus_first=True)
    assert fov_res["status"] == "success"
    assert fov_res["focus_quality"] == "optimal"
    assert fov_res.get("visual_attached") is True
    assert "_inline_image_b64" not in fov_res
    assert Path(fov_res["local_path"]).exists()

    # Test vision callback injects inline_data part by loading directly from local_path on disk
    from google.genai import types
    from openflexure_agent.adk.agent import _inject_microscope_vision_callback

    class DummyLlmRequest:
        def __init__(self, contents):
            self.contents = contents

    fn_part = types.Part.from_function_response(
        name="inspect_microscope_field",
        response=dict(fov_res),
    )
    req = DummyLlmRequest(contents=[types.Content(role="user", parts=[fn_part])])
    _inject_microscope_vision_callback(None, req)
    assert len(req.contents[0].parts) == 2
    assert req.contents[0].parts[1].inline_data is not None
    assert req.contents[0].parts[1].inline_data.mime_type == "image/jpeg"


def test_adk_agent_instantiation(mock_client):
    # Root orchestrator agent with direct tools and sub_agents (Gemini 4 Hydrogen)
    agent = create_microscope_operator_agent(
        model="gemini-4-hydrogen",
        use_mcp=False,
        client=mock_client,
    )
    assert agent.name == "microscope_operator"
    assert len(agent.tools) > 0
    sub_agent_names = [sa.name for sa in agent.sub_agents]
    assert "medical_assistant" in sub_agent_names
    assert "scanner_specialist" in sub_agent_names
    assert "medical_assistant" in agent.instruction
    assert "scanner_specialist" in agent.instruction

    # Agent with McpToolset
    mcp_agent = create_microscope_operator_agent(
        model="gemini-3.8-flash",
        use_mcp=True,
    )
    assert mcp_agent.name == "microscope_operator"
    assert len(mcp_agent.tools) == 1
    assert len(mcp_agent.sub_agents) == 2

    # Scanner agent
    scanner = create_autonomous_scanner_agent(
        model="gemini-4-hydrogen",
        use_mcp=False,
        client=mock_client,
    )
    assert scanner.name == "scanner_specialist"

    # Medical assistant agent
    medical = create_medical_assistant_agent(
        model="gemini-4-hydrogen",
        use_mcp=False,
        client=mock_client,
    )
    assert medical.name == "medical_assistant"
    assert len(medical.tools) > 0
    assert "classification" in medical.instruction.lower()

    # Role factory
    role_agent = create_agent_by_role(role="medical_assistant", client=mock_client)
    assert role_agent.name == "medical_assistant"

    # Vertex AI endpoint resolution for Gemini 4 Hydrogen -> global
    from openflexure_agent.config import Settings, resolve_vertex_location
    assert resolve_vertex_location("gemini-4-hydrogen", "us-central1") == "global"
    assert resolve_vertex_location("gemini-4-hydrogen", "global") == "global"
    assert resolve_vertex_location("gemini-4-hydrogen", "us") == "us"
    assert resolve_vertex_location("gemini-4-hydrogen", "eu") == "eu"
    vertex_settings = Settings(
        GOOGLE_GENAI_USE_VERTEXAI=True,
        GOOGLE_CLOUD_PROJECT="test-proj",
        GOOGLE_CLOUD_LOCATION="us-central1",
    )
    vertex_agent = create_microscope_operator_agent(
        model="gemini-4-hydrogen",
        use_mcp=False,
        client=mock_client,
        settings=vertex_settings,
    )
    assert vertex_agent.model.model == "gemini-4-hydrogen"
    assert vertex_agent.model.client_kwargs["location"] == "global"


def test_action_status_flexible_output():
    from openflexure_agent.client.models import ActionStatus

    # Autofocus returning list of lists
    raw_af = {
        "id": "af-123",
        "action": "org.openflexure.autofocus/autofocus",
        "status": "completed",
        "output": [[8000, 8050, 8100], [2400.1, 2500.5, 2300.2]],
        "data": [1, 2, 3],
        "log": ["Started autofocus", "Finished autofocus"],
    }
    status = ActionStatus.model_validate(raw_af)
    assert status.status == "completed"
    assert isinstance(status.output, list)
    assert status.output[0] == [8000, 8050, 8100]
    assert status.log == ["Started autofocus", "Finished autofocus"]


def test_direct_tools_error_handling(mock_client):
    import httpx
    from openflexure_agent.client.api_client import OpenFlexureAPIError

    tools = OpenFlexureDirectTools(client=mock_client)

    # True connection error
    conn_err = httpx.ConnectError("Connection refused")
    offline_res = tools._handle_error("run_autofocus", conn_err)
    assert offline_res["status"] == "hardware_offline"
    assert "offline or unreachable" in offline_res["error"]

    # Wrapped connection error
    api_conn_err = OpenFlexureAPIError("Connection error on POST /api: Connection refused")
    offline_res2 = tools._handle_error("run_autofocus", api_conn_err)
    assert offline_res2["status"] == "hardware_offline"

    # Operational/Validation error
    val_err = ValueError("Invalid autofocus step parameter")
    error_res = tools._handle_error("run_autofocus", val_err)
    assert error_res["status"] == "error"
    assert "Invalid autofocus step parameter" in error_res["error"]
    assert "The microscope is online" in error_res["message"]
