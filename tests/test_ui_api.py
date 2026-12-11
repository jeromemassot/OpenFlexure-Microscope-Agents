"""Tests for OpenFlexure Web UI API."""

import pytest
from httpx import ASGITransport, AsyncClient

from openflexure_agent.ui.app import app


@pytest.fixture(autouse=True)
def preserve_env_file(tmp_path, monkeypatch):
    import os

    from dotenv import load_dotenv

    import openflexure_agent.config as cfg_mod

    original_environ = os.environ.copy()
    monkeypatch.chdir(tmp_path)

    for key in list(os.environ.keys()):
        if key.startswith(("OPENFLEXURE_", "GOOGLE_", "GEMINI_", "LOCAL_LLM_")) or key == "DEFAULT_GEMINI_MODEL":
            os.environ.pop(key, None)

    env_path = tmp_path / ".env"
    test_captures_dir = tmp_path / "test_captures"
    env_path.write_text(
        "OPENFLEXURE_BASE_URL=http://127.0.0.1:5000\n"
        "OPENFLEXURE_MOCK_MODE=true\n"
        "OPENFLEXURE_SAVE_ON_MICROSCOPE=false\n"
        f"OPENFLEXURE_DEFAULT_CAPTURE_DIR={test_captures_dir}\n",
        encoding="utf-8",
    )
    load_dotenv(dotenv_path=env_path, override=True)
    cfg_mod._last_env_mtime = env_path.stat().st_mtime
    cfg_mod.get_settings.cache_clear()

    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(original_environ)
        cfg_mod._last_env_mtime = None
        cfg_mod.get_settings.cache_clear()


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

    # Live Stream (consume first multipart frame chunk without waiting for endless stream EOF)
    async with ui_client.stream("GET", "/api/microscope/stream") as stream_resp:
        assert stream_resp.status_code == 200
        assert "multipart/x-mixed-replace" in stream_resp.headers["content-type"]
        first_chunk = b""
        async for chunk in stream_resp.aiter_bytes():
            first_chunk += chunk
            if b"--frame" in first_chunk:
                break
        assert b"--frame" in first_chunk


@pytest.mark.asyncio
async def test_agent_chat_endpoint_without_credentials(ui_client, monkeypatch):
    import sys

    from openflexure_agent.config import Settings

    ui_app_mod = sys.modules["openflexure_agent.ui.app"]
    for var in ("GOOGLE_API_KEY", "GOOGLE_APPLICATION_CREDENTIALS", "GOOGLE_CLOUD_PROJECT", "GOOGLE_GENAI_USE_VERTEXAI"):
        monkeypatch.delenv(var, raising=False)

    no_cred_settings = Settings(
        _env_file=None,
        OPENFLEXURE_MOCK_MODE=True,
        GOOGLE_API_KEY=None,
        GOOGLE_GENAI_USE_VERTEXAI=False,
    )
    monkeypatch.setattr(ui_app_mod, "get_settings", lambda: no_cred_settings)

    async def fail_if_called(*args, **kwargs):
        raise AssertionError("Runner.run_async must not be invoked when cloud credentials are absent")
        yield  # pragma: no cover

    monkeypatch.setattr(ui_app_mod.Runner, "run_async", fail_if_called)

    chat_resp = await ui_client.post(
        "/api/agent/chat",
        json={
            "message": "Hello operator, what is your name?",
            "model": "gemini-4-hydrogen",
        },
    )
    assert chat_resp.status_code == 200
    data = chat_resp.json()
    assert "No Google Gemini Credentials Configured" in data["response"]
    assert data["tool_calls"] == []
    assert data["model_used"] == "gemini-4-hydrogen"
    assert data["agent_author"] == "microscope_operator"


@pytest.mark.asyncio
async def test_agent_chat_endpoint_with_mocked_runner(ui_client, monkeypatch):
    import sys
    from types import SimpleNamespace

    from openflexure_agent.config import Settings

    ui_app_mod = sys.modules["openflexure_agent.ui.app"]
    monkeypatch.setattr(ui_app_mod, "_cached_runners", {})

    mocked_settings = Settings(
        _env_file=None,
        OPENFLEXURE_MOCK_MODE=True,
        GOOGLE_API_KEY="mock-unit-test-key",
        LOCAL_LLM_BASE_URL="http://127.0.0.1:1234",
        LOCAL_LLM_MODEL="medgemma-1.5-4b-it",
    )
    monkeypatch.setattr(ui_app_mod, "get_settings", lambda: mocked_settings)

    captured_messages = []

    async def fake_run_async(self, *, user_id, session_id, new_message, **kwargs):
        captured_messages.append((session_id, new_message))
        yield SimpleNamespace(
            author="microscope_operator",
            error_message=None,
            content=SimpleNamespace(
                parts=[
                    SimpleNamespace(
                        text=None,
                        function_call=SimpleNamespace(
                            name="inspect_microscope_field",
                            args={"run_autofocus_first": True, "_inline_image_b64": "should_be_stripped"},
                        ),
                        function_response=None,
                    )
                ]
            ),
        )
        yield SimpleNamespace(
            author="medical_assistant",
            error_message=None,
            content=SimpleNamespace(
                parts=[
                    SimpleNamespace(
                        text=None,
                        function_call=None,
                        function_response=SimpleNamespace(
                            name="inspect_microscope_field",
                            response={
                                "status": "success",
                                "sharpness": 2450.0,
                                "_inline_image_b64": "raw_jpeg_base64_payload",
                            },
                        ),
                    ),
                    SimpleNamespace(
                        text="Specimen shows normocytic erythrocytes in optimal focus.",
                        function_call=None,
                        function_response=None,
                    ),
                ]
            ),
        )

    monkeypatch.setattr(ui_app_mod.Runner, "run_async", fake_run_async)

    # 1. Cloud model: gemini-4-hydrogen
    chat_resp = await ui_client.post(
        "/api/agent/chat",
        json={
            "message": "Hello operator, inspect the slide",
            "model": "gemini-4-hydrogen",
            "session_id": "test_session_h4",
        },
    )
    assert chat_resp.status_code == 200
    data = chat_resp.json()
    assert data["response"] == "Specimen shows normocytic erythrocytes in optimal focus."
    assert data["model_used"] == "gemini-4-hydrogen"
    assert data["agent_author"] == "medical_assistant"
    assert len(data["tool_calls"]) == 2
    assert "_inline_image_b64" not in data["tool_calls"][0]["args"]
    assert "_inline_image_b64" not in data["tool_calls"][1]["response"]
    assert data["tool_calls"][1]["response"]["sharpness"] == 2450.0

    # 2. Cloud model: gemini-3.8-flash
    chat_resp_38 = await ui_client.post(
        "/api/agent/chat",
        json={
            "message": "Inspect the field and classify the tissue",
            "model": "gemini-3.8-flash",
            "session_id": "test_session_f38",
        },
    )
    assert chat_resp_38.status_code == 200
    assert chat_resp_38.json()["model_used"] == "gemini-3.8-flash"
    assert chat_resp_38.json()["agent_author"] == "medical_assistant"

    # 3. Local VLM model: verifies automatic live stream frame injection + mocked Runner execution
    chat_resp_local = await ui_client.post(
        "/api/agent/chat",
        json={
            "message": "Inspect what is visible on the slide right now",
            "model": "local/medgemma-1.5-4b-it",
            "session_id": "test_session_local",
        },
    )
    assert chat_resp_local.status_code == 200
    local_data = chat_resp_local.json()
    assert local_data["model_used"] == "local/medgemma-1.5-4b-it"
    assert local_data["tool_calls"][0]["name"] == "live_microscope_stream"
    assert local_data["tool_calls"][0]["response"]["status"] == "acquired_live_frame"
    assert len(captured_messages) == 3


@pytest.mark.asyncio
async def test_verify_credentials_endpoint(ui_client, monkeypatch):
    import sys
    from types import SimpleNamespace

    from google import genai

    from openflexure_agent.config import Settings

    ui_app_mod = sys.modules["openflexure_agent.ui.app"]
    for var in ("GOOGLE_API_KEY", "GOOGLE_APPLICATION_CREDENTIALS", "GOOGLE_CLOUD_PROJECT", "GOOGLE_GENAI_USE_VERTEXAI"):
        monkeypatch.delenv(var, raising=False)

    empty_settings = Settings(
        _env_file=None,
        OPENFLEXURE_MOCK_MODE=True,
        GOOGLE_API_KEY=None,
        GOOGLE_GENAI_USE_VERTEXAI=False,
    )
    monkeypatch.setattr(ui_app_mod, "get_settings", lambda: empty_settings)

    # 1. Missing credentials -> deterministic offline rejection
    missing_resp = await ui_client.post(
        "/api/env/verify-credentials",
        json={"model": "gemini-4-hydrogen"},
    )
    assert missing_resp.status_code == 200
    assert missing_resp.json()["valid"] is False
    assert "No API key" in missing_resp.json()["error"]

    # 2. Mocked GenAI client rejecting an invalid key without network calls
    class FakeGenAIClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.models = self

        def get(self, *, model: str):
            if self.kwargs.get("api_key") == "valid_mock_key":
                return SimpleNamespace(display_name="Gemini 4 Hydrogen")
            raise RuntimeError("401 API_KEY_INVALID: API key not valid")

    monkeypatch.setattr(genai, "Client", FakeGenAIClient)

    invalid_resp = await ui_client.post(
        "/api/env/verify-credentials",
        json={"google_api_key": "invalid_fake_key_12345", "model": "gemini-4-hydrogen"},
    )
    assert invalid_resp.status_code == 200
    invalid_data = invalid_resp.json()
    assert invalid_data["valid"] is False
    assert "API_KEY_INVALID" in invalid_data["error"]

    # 3. Mocked GenAI client accepting a valid key
    valid_resp = await ui_client.post(
        "/api/env/verify-credentials",
        json={"google_api_key": "valid_mock_key", "model": "gemini-4-hydrogen"},
    )
    assert valid_resp.status_code == 200
    valid_data = valid_resp.json()
    assert valid_data["valid"] is True
    assert valid_data["display_name"] == "Gemini 4 Hydrogen"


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
    # Verify Captured Images browser sits below Readiness Check, Write Notes sits below Captured Images, and Lightbox modal exists
    idx_resp = await ui_client.get("/")
    assert idx_resp.status_code == 200
    html = idx_resp.text
    assert "captured-images-card" in html
    assert "capture-notes-card" in html
    assert "capture-notes-tags-list" in html
    assert "capture-notes-textarea" in html
    assert "capture-lightbox-modal" in html
    assert html.index("self-test-card") < html.index("captured-images-card") < html.index("capture-notes-card")

    # Verify frontend JS wires single-click toggle selection/unselection, tag deletion, and double-click lightbox popup
    js_resp = await ui_client.get("/static/app.js")
    assert js_resp.status_code == 200
    assert 'onclick="handleCaptureCardClick(event,' in js_resp.text
    assert 'ondblclick="handleCaptureCardDblClick(event,' in js_resp.text
    assert "deselectCapture()" in js_resp.text
    assert "removeSelectedCaptureTagByIndex(" in js_resp.text
    assert "deleteCaptureByIndex(" in js_resp.text
    assert 'data-lucide="trash-2"' in js_resp.text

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
    assert items_by_name["tagged_blood_smear.jpeg"]["notes"] == ""
    assert items_by_name["untagged_overview.jpeg"]["tags"] == []
    assert items_by_name["untagged_overview.jpeg"]["notes"] == ""

    # Save written notes for selected capture and verify they are stored in the same .captures_metadata.json file as tags
    notes_resp = await ui_client.post(
        "/api/captures/notes",
        json={
            "path": "tagged_blood_smear.jpeg",
            "notes": "Well-spread peripheral blood film; normocytic RBCs and 2 segmented neutrophils in FOV.",
        },
    )
    assert notes_resp.status_code == 200
    notes_data = notes_resp.json()
    assert notes_data["status"] == "saved"
    assert notes_data["notes"] == "Well-spread peripheral blood film; normocytic RBCs and 2 segmented neutrophils in FOV."
    assert notes_data["tags"] == ["blood-smear", "giemsa", "40x"]

    import json

    from openflexure_agent.capture_catalog import METADATA_FILENAME, record_capture_metadata

    meta_json = json.loads((gallery_dir / METADATA_FILENAME).read_text(encoding="utf-8"))
    entry = meta_json["captures"]["tagged_blood_smear.jpeg"]
    assert entry["tags"] == ["blood-smear", "giemsa", "40x"]
    assert entry["notes"] == "Well-spread peripheral blood film; normocytic RBCs and 2 segmented neutrophils in FOV."

    # Verify GET /api/captures/local returns persisted notes alongside tags
    list_after_notes = (await ui_client.get("/api/captures/local")).json()
    updated_items = {item["name"]: item for item in list_after_notes["captures"]}
    assert (
        updated_items["tagged_blood_smear.jpeg"]["notes"]
        == "Well-spread peripheral blood film; normocytic RBCs and 2 segmented neutrophils in FOV."
    )
    assert updated_items["tagged_blood_smear.jpeg"]["tags"] == ["blood-smear", "giemsa", "40x"]
    assert updated_items["untagged_overview.jpeg"]["notes"] == ""

    # Updating tags via record_capture_metadata without passing notes preserves existing written notes
    record_capture_metadata(
        base_dir=gallery_dir,
        image_path=gallery_dir / "tagged_blood_smear.jpeg",
        tags=["blood-smear", "giemsa", "40x", "reviewed"],
    )
    preserved_items = {
        item["name"]: item for item in (await ui_client.get("/api/captures/local")).json()["captures"]
    }
    assert preserved_items["tagged_blood_smear.jpeg"]["tags"] == ["blood-smear", "giemsa", "40x", "reviewed"]
    assert (
        preserved_items["tagged_blood_smear.jpeg"]["notes"]
        == "Well-spread peripheral blood film; normocytic RBCs and 2 segmented neutrophils in FOV."
    )

    # Words starting with # in written notes are automatically added as tags (ignoring URL #fragments and deduplicating)
    hashtag_notes_resp = await ui_client.post(
        "/api/captures/notes",
        json={
            "path": "tagged_blood_smear.jpeg",
            "notes": "Observed #normocytic RBCs and #neutrophil_2 (#40x); ref https://lab.local/atlas#slide1.",
        },
    )
    assert hashtag_notes_resp.status_code == 200
    hashtag_data = hashtag_notes_resp.json()
    assert hashtag_data["tags"] == ["blood-smear", "giemsa", "40x", "reviewed", "normocytic", "neutrophil_2"]

    gallery_with_hashtags = (await ui_client.get("/api/captures/local")).json()
    assert {"blood-smear", "giemsa", "40x", "reviewed", "normocytic", "neutrophil_2"} <= set(
        gallery_with_hashtags["all_tags"]
    )
    assert "slide1" not in gallery_with_hashtags["all_tags"]

    # Deleting an existing tag via Write Notes removes it from .captures_metadata.json (and strips '#' in notes if present)
    del_tag_resp = await ui_client.post(
        "/api/captures/tags/delete",
        json={"path": "tagged_blood_smear.jpeg", "tag": "normocytic"},
    )
    assert del_tag_resp.status_code == 200
    del_tag_data = del_tag_resp.json()
    assert del_tag_data["status"] == "deleted"
    assert "normocytic" not in del_tag_data["tags"]
    assert "Observed normocytic RBCs" in del_tag_data["notes"]

    # Deleting a non-note tag (e.g. 'giemsa') removes it cleanly without altering unrelated notes
    del_giemsa_resp = await ui_client.post(
        "/api/captures/tags/delete",
        json={"path": "tagged_blood_smear.jpeg", "tag": "#giemsa"},
    )
    assert del_giemsa_resp.status_code == 200
    assert "giemsa" not in del_giemsa_resp.json()["tags"]
    assert "neutrophil_2" in del_giemsa_resp.json()["tags"]

    # Clearing notes keeps remaining tags intact
    clear_notes_resp = await ui_client.post(
        "/api/captures/notes",
        json={"path": "tagged_blood_smear.jpeg", "notes": "   "},
    )
    assert clear_notes_resp.status_code == 200
    assert clear_notes_resp.json()["notes"] == ""
    assert clear_notes_resp.json()["tags"] == ["blood-smear", "40x", "reviewed", "neutrophil_2"]

    # Reject path traversal and missing files on notes and tag-delete endpoints
    notes_traversal = await ui_client.post(
        "/api/captures/notes",
        json={"path": "../../.env", "notes": "malicious"},
    )
    assert notes_traversal.status_code in (403, 404)

    tag_del_traversal = await ui_client.post(
        "/api/captures/tags/delete",
        json={"path": "../../.env", "tag": "40x"},
    )
    assert tag_del_traversal.status_code in (403, 404)

    notes_missing = await ui_client.post(
        "/api/captures/notes",
        json={"path": "does_not_exist.jpeg", "notes": "note"},
    )
    assert notes_missing.status_code == 404

    tag_del_missing = await ui_client.post(
        "/api/captures/tags/delete",
        json={"path": "does_not_exist.jpeg", "tag": "40x"},
    )
    assert tag_del_missing.status_code == 404

    # Fetch full-resolution image via popup endpoint
    file_resp = await ui_client.get("/api/captures/file", params={"path": "tagged_blood_smear.jpeg"})
    assert file_resp.status_code == 200
    assert file_resp.headers["content-type"].startswith("image/jpeg")
    assert len(file_resp.content) > 0

    # Ensure path traversal is rejected
    traversal_resp = await ui_client.get("/api/captures/file", params={"path": "../../.env"})
    assert traversal_resp.status_code in (403, 404)

    # Delete capture files via POST /api/captures/delete and confirm metadata cleanup
    del_traversal = await ui_client.post("/api/captures/delete", json={"path": "../../.env"})
    assert del_traversal.status_code in (403, 404)

    del_missing = await ui_client.post("/api/captures/delete", json={"path": "does_not_exist.jpeg"})
    assert del_missing.status_code == 404

    del_cap_resp = await ui_client.post("/api/captures/delete", json={"path": "tagged_blood_smear.jpeg"})
    assert del_cap_resp.status_code == 200
    assert del_cap_resp.json()["status"] == "deleted"
    assert not (gallery_dir / "tagged_blood_smear.jpeg").exists()

    meta_after_del = json.loads((gallery_dir / METADATA_FILENAME).read_text(encoding="utf-8"))
    assert "tagged_blood_smear.jpeg" not in meta_after_del["captures"]

    gallery_after_del = (await ui_client.get("/api/captures/local")).json()
    assert gallery_after_del["count"] == 1
    assert [c["name"] for c in gallery_after_del["captures"]] == ["untagged_overview.jpeg"]

    # Deleting the last image inside a subfolder automatically removes the empty subfolder(s), never the root capture dir
    nested_dir = gallery_dir / "scan_batch" / "sub_tile"
    nested_dir.mkdir(parents=True)
    nested_img = nested_dir / "tile_001.jpeg"
    nested_img.write_bytes(file_resp.content)
    nested_del_resp = await ui_client.post("/api/captures/delete", json={"path": "scan_batch/sub_tile/tile_001.jpeg"})
    assert nested_del_resp.status_code == 200
    assert not nested_img.exists()
    assert not nested_dir.exists()
    assert not (gallery_dir / "scan_batch").exists()
    assert gallery_dir.exists()
    assert nested_del_resp.json()["deleted_folders"] == ["scan_batch/sub_tile", "scan_batch"]

    # Deleting the last image in the root capture dir leaves the root capture dir itself intact
    root_last_del = await ui_client.post("/api/captures/delete", json={"path": "untagged_overview.jpeg"})
    assert root_last_del.status_code == 200
    assert root_last_del.json()["deleted_folders"] == []
    assert gallery_dir.exists()


