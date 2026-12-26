"""Tests for SAM 3 object segmentation engine, ADK/MCP tools, and Web UI endpoints."""

from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

from openflexure_agent.adk.direct_tools import OpenFlexureDirectTools
from openflexure_agent.capture_catalog import list_local_captures
from openflexure_agent.client.api_client import OpenFlexureClient
from openflexure_agent.mcp.server import create_mcp_server
from openflexure_agent.mock.mock_server import create_mock_app
from openflexure_agent.ui.app import app as ui_app
from openflexure_agent.vision.segmentation import (
    SegmentationEngine,
    SegmentationInstance,
    SegmentationResult,
    _sanitize_prompt_slug,
    _store_preview,
    segment_image_source,
)


@pytest.fixture
def mock_client():
    app = create_mock_app()
    client = OpenFlexureClient(base_url="http://test")
    client._async_client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    return client


def _fake_segment_bytes(
    image_bytes: bytes,
    prompt: str,
    source_stem: str = "capture",
    threshold=None,
    mask_threshold=None,
    highlight_mode="overlay",
) -> SegmentationResult:
    from openflexure_agent.capture_catalog import normalize_tags

    slug = _sanitize_prompt_slug(prompt)
    suggested_filename = f"{source_stem}_seg_{slug}.jpeg"
    tags = normalize_tags(["segmentation", prompt])
    preview_id = _store_preview(
        image_bytes,
        {
            "prompt": prompt,
            "model_id": "facebook/sam3",
            "count": 2,
            "highlight_mode": highlight_mode,
            "suggested_filename": suggested_filename,
        },
    )
    return SegmentationResult(
        preview_id=preview_id,
        prompt=prompt,
        model_id="facebook/sam3",
        device="cuda",
        highlight_mode=highlight_mode,
        image_width=640,
        image_height=480,
        count=2,
        instances=[
            SegmentationInstance(id=1, score=0.95, bbox_xyxy=[10, 10, 50, 50], area_px=1200, centroid_xy=[30.0, 30.0]),
            SegmentationInstance(id=2, score=0.88, bbox_xyxy=[100, 100, 140, 140], area_px=1100, centroid_xy=[120.0, 120.0]),
        ],
        suggested_filename=suggested_filename,
        tags=tags,
    )


def test_sanitize_prompt_slug():
    assert _sanitize_prompt_slug("Blood Cell!") == "blood_cell"
    assert _sanitize_prompt_slug("   ") == "object"


@pytest.mark.asyncio
async def test_segment_image_source_does_not_save_automatically(mock_client, tmp_path):
    with patch("openflexure_agent.vision.segmentation.SegmentationEngine.segment_bytes", side_effect=_fake_segment_bytes):
        # 1. Live snapshot segmentation must NOT write to disk
        res = await segment_image_source(
            client=mock_client,
            save_dir=tmp_path,
            prompt="blood cell",
        )
        assert res["status"] == "success"
        assert res["source"] == "live_snapshot"
        assert res["count"] == 2
        assert len(res["instances"]) == 2
        assert "segmentation" in res["tags"]
        assert "blood cell" in res["tags"]
        assert res["saved_locally"] is False
        assert res["visual_attached"] is True
        assert res["preview_id"].startswith("seg_")
        assert res["preview_url"] == f"/api/vision/preview/{res['preview_id']}"
        assert "_inline_image_b64" in res
        assert list(tmp_path.iterdir()) == []

        # 2. Path traversal must be rejected
        with pytest.raises(PermissionError):
            await segment_image_source(
                client=mock_client,
                save_dir=tmp_path,
                prompt="cell",
                image_path="../outside.jpeg",
            )


@pytest.mark.asyncio
async def test_direct_tools_segment_and_deferred_save(mock_client, tmp_path, monkeypatch):
    monkeypatch.setenv("OPENFLEXURE_DEFAULT_CAPTURE_DIR", str(tmp_path))
    from openflexure_agent.config import get_settings

    get_settings.cache_clear()
    tools = OpenFlexureDirectTools(client=mock_client)

    with patch("openflexure_agent.vision.segmentation.SegmentationEngine.segment_bytes", side_effect=_fake_segment_bytes):
        seg_res = await tools.segment_microscope_image(prompt="blood cell")
        assert seg_res["status"] == "success"
        assert seg_res["saved_locally"] is False
        assert list(tmp_path.iterdir()) == []

        # Explicit post-segmentation save
        save_res = await tools.save_segmented_image(preview_id=seg_res["preview_id"])
        assert save_res["status"] == "success"
        assert save_res["saved_locally"] is True
        assert "segmentation" in save_res["tags"]
        assert Path(save_res["local_path"]).exists()

        catalog = list_local_captures(base_dir=tmp_path)
        assert any("segmentation" in item["tags"] for item in catalog["captures"])


@pytest.mark.asyncio
async def test_mcp_server_registers_segmentation_tools(mock_client):
    server = create_mcp_server(client=mock_client)
    tools = await server.list_tools()
    tool_names = [t.name for t in tools]
    assert "segment_microscope_image" in tool_names
    assert "save_segmented_image" in tool_names


def test_ui_vision_segment_preview_and_save_endpoints(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENFLEXURE_DEFAULT_CAPTURE_DIR", str(tmp_path))
    monkeypatch.setenv("OPENFLEXURE_MOCK_MODE", "true")
    from openflexure_agent.config import get_settings

    get_settings.cache_clear()

    with patch("openflexure_agent.vision.segmentation.SegmentationEngine.segment_bytes", side_effect=_fake_segment_bytes):
        with TestClient(ui_app) as client:
            resp = client.post(
                "/api/vision/segment",
                json={"prompt": "cell nucleus", "highlight_mode": "overlay"},
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["status"] == "success"
            assert data["count"] == 2
            assert data["saved_locally"] is False
            assert list(tmp_path.iterdir()) == []

            # Preview endpoint serves in-memory JPEG bytes
            prev_resp = client.get(data["preview_url"])
            assert prev_resp.status_code == 200
            assert prev_resp.headers["content-type"].startswith("image/jpeg")

            # Explicit save endpoint writes to capture directory with 'segmentation' tag
            save_resp = client.post("/api/vision/save", json={"preview_id": data["preview_id"]})
            assert save_resp.status_code == 200
            save_data = save_resp.json()
            assert save_data["saved_locally"] is True
            assert "segmentation" in save_data["tags"]
            assert Path(save_data["local_path"]).exists()

            # Invalid preview_id format must be rejected with 400
            bad_prev = client.get("/api/vision/preview/not-a-valid-id")
            assert bad_prev.status_code == 400
            bad_save = client.post("/api/vision/save", json={"preview_id": "not-a-valid-id"})
            assert bad_save.status_code == 400


def test_deduplicate_candidates_suppresses_tile_overlap():
    cands = [
        {"box": [10.0, 10.0, 50.0, 50.0], "score": 0.90, "area": 1600, "offset": (0, 0), "mask": None},
        {"box": [12.0, 12.0, 48.0, 48.0], "score": 0.75, "area": 1296, "offset": (0, 0), "mask": None},
        {"box": [100.0, 100.0, 140.0, 140.0], "score": 0.85, "area": 1600, "offset": (0, 0), "mask": None},
    ]
    kept = SegmentationEngine._deduplicate_candidates(cands)
    assert len(kept) == 2
    assert kept[0]["score"] == 0.90
    assert kept[1]["score"] == 0.85


def test_update_env_preserves_segmentation_and_hf_settings(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HF_TOKEN", "hf_test_secret_value")
    monkeypatch.setenv("SEGMENTATION_MODEL_ID", "facebook/sam3")
    monkeypatch.setenv("SEGMENTATION_THRESHOLD", "0.25")

    from openflexure_agent.config import get_settings

    get_settings.cache_clear()
    with TestClient(ui_app) as client:
        resp = client.post(
            "/api/env",
            json={
                "base_url": "http://microscope.local:5000",
                "mock_mode": True,
                "default_capture_dir": str(tmp_path),
            },
        )
        assert resp.status_code == 200

    written = env_file.read_text(encoding="utf-8")
    assert "HF_TOKEN=hf_test_secret_value" in written
    assert "SEGMENTATION_MODEL_ID=facebook/sam3" in written
    assert "SEGMENTATION_THRESHOLD=0.25" in written
