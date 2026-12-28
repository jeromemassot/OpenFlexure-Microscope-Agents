"""Tests for Google ADK Agent integration."""

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from openflexure_agent.adk.agent import (
    create_agent_by_role,
    create_autonomous_scanner_agent,
    create_medical_assistant_agent,
    create_microscope_operator_agent,
)
from openflexure_agent.adk.direct_tools import OpenFlexureDirectTools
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

    # Verify historical turn inline_data is stripped when a new user turn begins (prevents re-analyzing stale captures)
    turn2_user = types.Content(role="user", parts=[types.Part.from_text(text="What do you see on the new slide?")])
    req_turn2 = DummyLlmRequest(contents=[req.contents[0], turn2_user])
    _inject_microscope_vision_callback(None, req_turn2)
    assert all(getattr(p, "inline_data", None) is None for p in req_turn2.contents[0].parts)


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
    if hasattr(vertex_agent.model, "client_kwargs") and vertex_agent.model.client_kwargs is not None:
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


def test_local_llm_agent_and_parsing(mock_client):
    from openflexure_agent.adk.local_llm import (
        LocalOpenAILlm,
        _clean_thought_preamble,
        _extract_json_tool_call,
        _merge_consecutive_roles,
        is_local_model,
        normalize_local_endpoint_urls,
        to_local_model_id,
    )
    from openflexure_agent.config import Settings

    assert is_local_model("local/medgemma-1.5-4b-it") is True
    assert is_local_model("medgemma-1.5-4b-it") is True
    assert is_local_model("gemini-4-hydrogen") is False
    assert to_local_model_id("medgemma-1.5-4b-it") == "local/medgemma-1.5-4b-it"
    assert normalize_local_endpoint_urls("http://127.0.0.1:1234/") == (
        "http://127.0.0.1:1234",
        "http://127.0.0.1:1234/v1",
    )
    assert normalize_local_endpoint_urls("http://127.0.0.1:1234/v1") == (
        "http://127.0.0.1:1234",
        "http://127.0.0.1:1234/v1",
    )

    local_settings = Settings(
        LOCAL_LLM_BASE_URL="http://127.0.0.1:1234",
        LOCAL_LLM_MODEL="medgemma-1.5-4b-it",
    )
    local_agent = create_microscope_operator_agent(
        model="local/medgemma-1.5-4b-it",
        use_mcp=False,
        client=mock_client,
        settings=local_settings,
    )
    assert isinstance(local_agent.model, LocalOpenAILlm)
    assert local_agent.model.model == "medgemma-1.5-4b-it"
    assert local_agent.model.base_url == "http://127.0.0.1:1234"
    for sub in local_agent.sub_agents:
        assert isinstance(sub.model, LocalOpenAILlm)
        assert sub.model.model == "medgemma-1.5-4b-it"

    # Prompt-based JSON tool extraction (MedGemma 1.5 format)
    sample_output = (
        "thought\nUser wants stage coordinates.\n"
        '```json\n{"name": "get_stage_position", "parameters": {}}\n```'
    )
    extracted = _extract_json_tool_call(sample_output, {"get_stage_position", "move_stage"})
    assert extracted == ("get_stage_position", {})

    # Thought preamble cleaning (both raw tokens and LM Studio stripped-token seam)
    cleaned = _clean_thought_preamble("<unused94>thought\nThinking...\n<unused95>### Microscopic Findings\nClear cells.")
    assert cleaned == "### Microscopic Findings\nClear cells."
    seam_sample = (
        "thought\n1. **Check result:** Tool returned x=0.\n"
        "2. **Construct response:** State coordinates.The current stage position is:\n\n* X: 0"
    )
    assert _clean_thought_preamble(seam_sample) == "The current stage position is:\n\n* X: 0"

    # Regression test: trailing Markdown italics ending with '.*' (e.g. '*Note: ... diagnosis.*') must NOT truncate response
    medgemma_histology_sample = (
        "thought\nThe user wants me to inspect the provided image (`image/jpeg`).\n\n"
        "1. **Inspect Image:** Elongated cells.\n"
        "4. **Propose Classification:** Consistent with **spermatozoa** (e.g., semen).\n\n"
        "Confidence Score: 5/5 - Characteristic of spermatozoa in a smear preparation.### 1. Microscopic Field Description\n"
        "- **Stage Coordinates:** `X = 184970`\n\n---\n\n### 3. Proposed Tissue Classification\n"
        "- **Primary Category:** Cytological Smear\n\n"
        "*Note: This morphological assessment and classification are provided for research and educational decision-support only and do not constitute a definitive clinical diagnosis.*"
    )
    cleaned_histology = _clean_thought_preamble(medgemma_histology_sample)
    assert cleaned_histology.startswith("### 1. Microscopic Field Description")
    assert cleaned_histology.endswith("do not constitute a definitive clinical diagnosis.*")

    # Verify LocalOpenAILlm._build_openai_messages only sends image_url from the latest image turn
    from google.adk.models.llm_request import LlmRequest
    from google.genai import types as _types

    llm_req = LlmRequest(
        model="medgemma-1.5-4b-it",
        contents=[
            _types.Content(
                role="user",
                parts=[
                    _types.Part.from_text(text="Old turn"),
                    _types.Part.from_bytes(data=b"\xff\xd8old_image\xff\xd9", mime_type="image/jpeg"),
                ],
            ),
            _types.Content(role="model", parts=[_types.Part.from_text(text="Old response")]),
            _types.Content(
                role="user",
                parts=[
                    _types.Part.from_text(text="Current live stream turn"),
                    _types.Part.from_bytes(data=b"\xff\xd8new_live_image\xff\xd9", mime_type="image/jpeg"),
                ],
            ),
        ],
    )
    oai_msgs = local_agent.model._build_openai_messages(llm_req, use_prompt_tools=True, tool_prompt_suffix="")
    image_urls = [
        item["image_url"]["url"]
        for m in oai_msgs
        if isinstance(m.get("content"), list)
        for item in m["content"]
        if isinstance(item, dict) and item.get("type") == "image_url"
    ]
    assert len(image_urls) == 1
    import base64 as _b64
    assert _b64.b64encode(b"\xff\xd8new_live_image\xff\xd9").decode("ascii") in image_urls[0]
    merged = _merge_consecutive_roles([
        {"role": "system", "content": "Sys"},
        {"role": "user", "content": "Part 1"},
        {"role": "user", "content": "Part 2"},
    ])
    assert len(merged) == 2
    assert merged[1]["content"] == "Part 1\n\nPart 2"


def test_capture_catalog_tags_and_path_safety(tmp_path, monkeypatch):
    import pytest as _pytest

    from openflexure_agent.capture_catalog import (
        list_local_captures,
        record_capture_metadata,
        resolve_safe_capture_file,
    )

    img1 = tmp_path / "slide_a.jpeg"
    img1.write_bytes(b"\xff\xd8\xff\xe0test_jpeg_bytes_1\xff\xd9")
    record_capture_metadata(tmp_path, img1, tags=["specimen-1", "brightfield"])

    sub = tmp_path / "scan_batch"
    sub.mkdir()
    img2 = sub / "tile_0.jpeg"
    img2.write_bytes(b"\xff\xd8\xff\xe0test_jpeg_bytes_2\xff\xd9")
    record_capture_metadata(tmp_path, img2, tags=["tile-scan", "scan_batch"])

    # Internal scratch frame should be hidden by default
    scratch = tmp_path / "live_stream_snapshot.jpeg"
    scratch.write_bytes(b"\xff\xd8\xff\xe0scratch\xff\xd9")

    catalog = list_local_captures(base_dir=tmp_path)
    assert catalog["count"] == 2
    assert set(catalog["all_tags"]) == {"specimen-1", "brightfield", "tile-scan", "scan_batch"}
    by_path = {c["path"]: c for c in catalog["captures"]}
    assert by_path["slide_a.jpeg"]["tags"] == ["specimen-1", "brightfield"]
    assert by_path["scan_batch/tile_0.jpeg"]["tags"] == ["tile-scan", "scan_batch"]
    assert by_path["scan_batch/tile_0.jpeg"]["subfolder"] == "scan_batch"

    resolved = resolve_safe_capture_file("slide_a.jpeg", base_dir=tmp_path)
    assert resolved == img1.resolve()

    with _pytest.raises(PermissionError):
        resolve_safe_capture_file("../outside.jpeg", base_dir=tmp_path)

    # Write-side filename traversal sanitization (P1-2)
    from openflexure_agent.capture_catalog import safe_capture_dest_path, sanitize_capture_filename
    from openflexure_agent.config import Settings

    assert sanitize_capture_filename("../../etc/evil", default_stem="fallback") == ("evil", "evil.jpeg")
    assert sanitize_capture_filename("..\\..\\.env", default_stem="fallback") == ("env", "env.jpeg")
    assert sanitize_capture_filename("../..", default_stem="fallback") == ("fallback", "fallback.jpeg")

    _, safe_name, safe_dest = safe_capture_dest_path(tmp_path, "../../escape_attempt.jpg")
    assert safe_name == "escape_attempt.jpg"
    assert safe_dest.parent == tmp_path.resolve()

    # .env newline injection sanitization (P1-2)
    import os as _os
    orig_env = _os.environ.copy()
    try:
        env_out = tmp_path / ".env.test"
        injected_settings = Settings(
            OPENFLEXURE_BASE_URL="http://127.0.0.1:5000\nINJECTED_EVIL_VAR=pwned\r\n",
            GOOGLE_API_KEY="key123\nLD_PRELOAD=/tmp/evil.so",
        )
        injected_settings.save_to_env_file(filepath=str(env_out))
        env_text = env_out.read_text(encoding="utf-8")
        assert "\nINJECTED_EVIL_VAR=" not in env_text
        assert "\nLD_PRELOAD=" not in env_text
        assert "OPENFLEXURE_BASE_URL=http://127.0.0.1:5000INJECTED_EVIL_VAR=pwned" in env_text
    finally:
        _os.environ.clear()
        _os.environ.update(orig_env)

    # Verify dynamic API/tool fields in app.js are escaped via escapeHtml() (P1-4)
    app_js = Path("openflexure_agent/ui/static/app.js").read_text(encoding="utf-8")
    assert "${data.title}" not in app_js
    assert "${data.version}" not in app_js
    assert "${t.name}" not in app_js
    assert "${t.description" not in app_js
    assert "${data.model_used || currentModel}" not in app_js
    assert "${escapeHtml(data.model_used || currentModel)}" in app_js


