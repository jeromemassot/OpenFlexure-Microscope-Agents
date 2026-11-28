"""Tests for OpenFlexure Web UI API."""

import pytest
from pathlib import Path
from httpx import ASGITransport, AsyncClient
from openflexure_agent.ui.app import app
from openflexure_agent.mock.mock_server import create_mock_app


@pytest.fixture(autouse=True)
def preserve_env_file():
    env_path = Path(".env")
    original = env_path.read_text(encoding="utf-8") if env_path.exists() else None
    yield
    if original is not None:
        env_path.write_text(original, encoding="utf-8")
    elif env_path.exists():
        env_path.unlink()


@pytest.fixture
async def ui_client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.mark.asyncio
async def test_ui_index(ui_client):
    resp = await ui_client.get("/")
    assert resp.status_code == 200
    assert "OpenFlexure Microscope AI Console" in resp.text
    assert "Run Tests" in resp.text
    assert "btn-run-tests-top" in resp.text
    assert "Reset Chat" in resp.text
    assert "readiness self-test" in resp.text
    assert "self-test-fold-btn" in resp.text
    assert "self-test-body" in resp.text
    assert "/static/favicon.svg" in resp.text

    fav_resp = await ui_client.get("/static/favicon.svg")
    assert fav_resp.status_code == 200
    assert "image/svg+xml" in fav_resp.headers["content-type"]

    ico_resp = await ui_client.get("/favicon.ico")
    assert ico_resp.status_code == 200


@pytest.mark.asyncio
async def test_env_endpoints(ui_client, tmp_path, monkeypatch):
    # Test GET /api/env
    resp = await ui_client.get("/api/env")
    assert resp.status_code == 200
    data = resp.json()
    assert "base_url" in data
    assert "google_genai_use_vertexai" in data
    assert "default_gemini_model" in data
    assert "default_capture_dir" in data
    assert "save_on_microscope" in data
    assert data["save_on_microscope"] is False

    custom_dir = str(tmp_path / "custom_captures")

    # Test POST /api/env with Vertex AI parameters and default_capture_dir
    update_payload = {
        "base_url": "http://127.0.0.1:5000",
        "timeout_seconds": 12.0,
        "action_timeout_seconds": 90.0,
        "mock_mode": True,
        "default_capture_dir": custom_dir,
        "google_api_key": "test-key-12345",
        "google_genai_use_vertexai": True,
        "google_cloud_project": "my-test-project",
        "google_cloud_location": "global",
        "google_application_credentials": "/tmp/key.json",
        "default_gemini_model": "gemini-4-hydrogen",
    }
    post_resp = await ui_client.post("/api/env", json=update_payload)
    assert post_resp.status_code == 200
    assert post_resp.json()["status"] == "saved"

    # Verify updated settings (plaintext google_api_key must NEVER be returned)
    verify_resp = await ui_client.get("/api/env")
    v_data = verify_resp.json()
    assert "google_api_key" not in v_data
    assert v_data["has_api_key"] is True
    assert v_data["google_api_key_masked"] == "test...2345"
    assert v_data["google_cloud_project"] == "my-test-project"
    assert v_data["google_cloud_location"] == "global"
    assert v_data["google_genai_use_vertexai"] is True
    assert v_data["default_gemini_model"] == "gemini-4-hydrogen"
    assert v_data["default_capture_dir"] == custom_dir

    # Leaving google_api_key empty on subsequent POST /api/env preserves existing key
    preserve_payload = dict(update_payload)
    preserve_payload["google_api_key"] = None
    await ui_client.post("/api/env", json=preserve_payload)
    preserved_data = (await ui_client.get("/api/env")).json()
    assert "google_api_key" not in preserved_data
    assert preserved_data["has_api_key"] is True
    assert preserved_data["google_api_key_masked"] == "test...2345"

    # Explicitly setting clear_google_api_key=True removes the saved key
    clear_payload = dict(preserve_payload)
    clear_payload["clear_google_api_key"] = True
    await ui_client.post("/api/env", json=clear_payload)
    cleared_data = (await ui_client.get("/api/env")).json()
    assert cleared_data["has_api_key"] is False
    assert cleared_data["google_api_key_masked"] == ""

    # Verify strict localhost CORS policy blocks untrusted external origins
    evil_cors = await ui_client.get("/api/env", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in evil_cors.headers

    local_cors = await ui_client.get("/api/env", headers={"Origin": "http://127.0.0.1:8080"})
    assert local_cors.headers.get("access-control-allow-origin") == "http://127.0.0.1:8080"


@pytest.mark.asyncio
async def test_microscope_capture_action_saves_file(ui_client, tmp_path):
    custom_dir = tmp_path / "saved_captures"

    # Update env to use custom_dir and mock_mode
    update_payload = {
        "base_url": "http://127.0.0.1:5000",
        "timeout_seconds": 10.0,
        "action_timeout_seconds": 60.0,
        "mock_mode": True,
        "default_capture_dir": str(custom_dir),
        "default_gemini_model": "gemini-4-hydrogen",
    }
    await ui_client.post("/api/env", json=update_payload)

    # Trigger capture action
    cap_resp = await ui_client.post(
        "/api/microscope/action",
        json={"action": "capture", "params": {"filename": "test_specimen_01"}},
    )
    assert cap_resp.status_code == 200
    res_data = cap_resp.json()
    assert res_data["status"] == "success"
    assert res_data.get("saved_locally") is True
    assert res_data.get("saved_on_microscope") is False
    assert "path" not in res_data["output"]
    assert "links" not in res_data["output"]

    # Check file exists and has content
    expected_file = custom_dir / "test_specimen_01.jpeg"
    assert expected_file.exists()
    assert expected_file.stat().st_size > 0


@pytest.mark.asyncio
async def test_mcp_endpoints(ui_client):
    # Status
    status_resp = await ui_client.get("/api/mcp/status")
    assert status_resp.status_code == 200
    assert "running" in status_resp.json()

    # Tools
    tools_resp = await ui_client.get("/api/mcp/tools")
    assert tools_resp.status_code == 200
    tool_list = tools_resp.json()
    tool_names = [t["name"] for t in tool_list]
    assert "move_stage" in tool_names
    assert "run_autofocus" in tool_names


@pytest.mark.asyncio
async def test_microscope_quick_actions(ui_client):
    # State
    state_resp = await ui_client.get("/api/microscope/state")
    assert state_resp.status_code == 200
    assert "position" in state_resp.json()

    # Snapshot
    snap_resp = await ui_client.get("/api/microscope/snapshot")
    assert snap_resp.status_code == 200
    assert snap_resp.headers["content-type"] == "image/jpeg"

    # Live Stream
    stream_resp = await ui_client.get("/api/microscope/stream")
    assert stream_resp.status_code == 200
    assert "multipart/x-mixed-replace" in stream_resp.headers["content-type"]


@pytest.mark.asyncio
async def test_agent_chat_endpoint(ui_client):
    # Test chat with Gemini 4 Hydrogen
    chat_resp = await ui_client.post(
        "/api/agent/chat",
        json={
            "message": "Hello operator, what is your name?",
            "model": "gemini-4-hydrogen",
        },
    )
    assert chat_resp.status_code == 200
    data = chat_resp.json()
    assert "response" in data
    assert data["model_used"] == "gemini-4-hydrogen"

    # Test with gemini-3.8-flash
    chat_resp_38 = await ui_client.post(
        "/api/agent/chat",
        json={
            "message": "Inspect the field and classify the tissue",
            "model": "gemini-3.8-flash",
        },
    )
    assert chat_resp_38.status_code == 200
    assert chat_resp_38.json()["model_used"] == "gemini-3.8-flash"
    assert "agent_author" in chat_resp_38.json()


@pytest.mark.asyncio
async def test_verify_credentials_endpoint(ui_client):
    # Test verify with explicitly invalid key
    resp = await ui_client.post(
        "/api/env/verify-credentials",
        json={"google_api_key": "invalid_fake_key_12345", "model": "gemini-4-hydrogen"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "valid" in data
    assert data["valid"] is False
    assert "error" in data or "message" in data


@pytest.mark.asyncio
async def test_self_test_endpoints(ui_client):
    # GET self-test status
    get_resp = await ui_client.get("/api/microscope/self-test")
    assert get_resp.status_code == 200
    assert "has_run" in get_resp.json()

    # POST self-test execution
    post_resp = await ui_client.post("/api/microscope/self-test")
    assert post_resp.status_code == 200
    data = post_resp.json()
    assert "ready" in data
    assert "score" in data
    assert "checks" in data
    assert len(data["checks"]) >= 5


@pytest.mark.asyncio
async def test_local_llm_settings_and_detection(ui_client, monkeypatch):
    # Verify index page contains Local LLM Settings UI controls
    idx = await ui_client.get("/")
    assert idx.status_code == 200
    assert "cfg-local-llm-url" in idx.text
    assert "cfg-local-llm-model" in idx.text
    assert "detect-local-llm-btn" in idx.text

    # Save local LLM endpoint and default local model
    save_resp = await ui_client.post(
        "/api/env",
        json={
            "base_url": "http://127.0.0.1:5000",
            "mock_mode": True,
            "local_llm_base_url": "http://127.0.0.1:1234",
            "local_llm_model": "medgemma-1.5-4b-it",
            "default_gemini_model": "local/medgemma-1.5-4b-it",
        },
    )
    assert save_resp.status_code == 200

    env_resp = await ui_client.get("/api/env")
    env_data = env_resp.json()
    assert env_data["local_llm_base_url"] == "http://127.0.0.1:1234"
    assert env_data["local_llm_model"] == "medgemma-1.5-4b-it"
    assert env_data["default_gemini_model"] == "local/medgemma-1.5-4b-it"

    # Mock detect_local_endpoint_models for deterministic unit testing
    async def fake_detect(base_url: str = "http://127.0.0.1:1234", timeout: float = 5.0):
        return {
            "online": True,
            "base_url": base_url,
            "v1_url": f"{base_url}/v1",
            "active_model": {
                "id": "medgemma-1.5-4b-it",
                "select_value": "local/medgemma-1.5-4b-it",
                "display_name": "Medgemma 1.5 4B Instruct",
                "loaded": True,
                "vision": True,
                "tool_use": False,
            },
            "models": [
                {
                    "id": "medgemma-1.5-4b-it",
                    "select_value": "local/medgemma-1.5-4b-it",
                    "display_name": "Medgemma 1.5 4B Instruct",
                    "loaded": True,
                    "vision": True,
                    "tool_use": False,
                }
            ],
            "message": "Connected",
        }

    import sys
    monkeypatch.setattr(sys.modules["openflexure_agent.ui.app"], "detect_local_endpoint_models", fake_detect)

    det_resp = await ui_client.post(
        "/api/llm/detect-local",
        json={"base_url": "http://127.0.0.1:1234"},
    )
    assert det_resp.status_code == 200
    det_data = det_resp.json()
    assert det_data["online"] is True
    assert det_data["active_model"]["id"] == "medgemma-1.5-4b-it"
    assert det_data["active_model"]["select_value"] == "local/medgemma-1.5-4b-it"

    list_resp = await ui_client.get("/api/llm/local-models")
    assert list_resp.status_code == 200
    assert list_resp.json()["online"] is True


@pytest.mark.asyncio
async def test_captured_images_gallery_and_popup_file_endpoint(ui_client, tmp_path):
    # Verify Captured Images browser sits right below Readiness Check in right sidebar + Lightbox modal exists
    idx_resp = await ui_client.get("/")
    assert idx_resp.status_code == 200
    html = idx_resp.text
    assert "captured-images-card" in html
    assert "capture-lightbox-modal" in html
    assert html.index("self-test-card") < html.index("captured-images-card")

    gallery_dir = tmp_path / "gallery_captures"
    await ui_client.post(
        "/api/env",
        json={
            "base_url": "http://127.0.0.1:5000",
            "mock_mode": True,
            "default_capture_dir": str(gallery_dir),
            "save_on_microscope": False,
            "default_gemini_model": "gemini-4-hydrogen",
        },
    )

    # Capture an image with multiple tags attached
    cap_resp = await ui_client.post(
        "/api/microscope/action",
        json={
            "action": "capture",
            "params": {
                "filename": "tagged_blood_smear",
                "tags": ["blood-smear", "giemsa", "40x"],
            },
        },
    )
    assert cap_resp.status_code == 200
    assert cap_resp.json()["status"] == "success"

    # Capture a second image without tags
    cap_resp_2 = await ui_client.post(
        "/api/microscope/action",
        json={
            "action": "capture",
            "params": {"filename": "untagged_overview"},
        },
    )
    assert cap_resp_2.status_code == 200

    # List local captures for thumbnail gallery
    list_resp = await ui_client.get("/api/captures/local")
    assert list_resp.status_code == 200
    gallery = list_resp.json()
    assert gallery["count"] == 2
    assert set(gallery["all_tags"]) == {"blood-smear", "giemsa", "40x"}

    items_by_name = {item["name"]: item for item in gallery["captures"]}
    assert items_by_name["tagged_blood_smear.jpeg"]["tags"] == ["blood-smear", "giemsa", "40x"]
    assert items_by_name["untagged_overview.jpeg"]["tags"] == []

    # Fetch full-resolution image via popup endpoint
    file_resp = await ui_client.get("/api/captures/file", params={"path": "tagged_blood_smear.jpeg"})
    assert file_resp.status_code == 200
    assert file_resp.headers["content-type"].startswith("image/jpeg")
    assert len(file_resp.content) > 0

    # Ensure path traversal is rejected
    traversal_resp = await ui_client.get("/api/captures/file", params={"path": "../../.env"})
    assert traversal_resp.status_code in (403, 404)


