"""Tests for the mock OpenFlexure API server."""

import pytest
from httpx import ASGITransport, AsyncClient

from openflexure_agent.mock.mock_server import create_mock_app


@pytest.fixture
def app():
    return create_mock_app()


@pytest.fixture
async def client(app):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.mark.asyncio
async def test_thing_description(client):
    resp = await client.get("/api/v2/")
    assert resp.status_code == 200
    data = resp.json()
    assert "version" in data
    assert data["version"] == "2.10.1"


@pytest.mark.asyncio
async def test_stage_move_and_zero(client):
    # Relative move
    resp = await client.post("/api/v2/actions/stage/move/", json={"x": 100, "y": 200, "z": 50})
    assert resp.status_code == 200
    action = resp.json()
    assert action["status"] == "completed"
    assert action["output"]["position"]["x"] == 100
    assert action["output"]["position"]["y"] == 200
    assert action["output"]["position"]["z"] == 50

    # Read state
    resp = await client.get("/api/v2/instrument/state/stage")
    assert resp.status_code == 200
    assert resp.json()["position"]["x"] == 100

    # Zero
    resp = await client.post("/api/v2/actions/stage/zero/", json={})
    assert resp.status_code == 200
    assert resp.json()["output"]["position"]["x"] == 0


@pytest.mark.asyncio
async def test_camera_stream_and_capture(client):
    # Live snapshot
    resp = await client.get("/api/v2/streams/snapshot")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/jpeg"
    assert len(resp.content) > 0

    # Image capture
    resp = await client.post(
        "/api/v2/actions/camera/capture/",
        json={"filename": "sample_cell", "tags": ["test"]},
    )
    assert resp.status_code == 200
    capture_id = resp.json()["output"]["id"]

    # List captures
    resp = await client.get("/api/v2/captures")
    assert resp.status_code == 200
    captures = resp.json()
    assert any(c["id"] == capture_id for c in captures)

    # Download capture
    resp = await client.get(f"/api/v2/captures/{capture_id}/download/sample_cell.jpeg")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/jpeg"


@pytest.mark.asyncio
async def test_autofocus_and_scan(client):
    # Measure sharpness
    resp = await client.post("/api/v2/extensions/org.openflexure.autofocus/measure_sharpness")
    assert resp.status_code == 200
    assert "sharpness" in resp.json()

    # Fast autofocus
    resp = await client.post("/api/v2/extensions/org.openflexure.autofocus/fast_autofocus", json={"dz": 50})
    assert resp.status_code == 200
    assert resp.json()["output"]["focus_z"] == 1500

    # Tile scan
    resp = await client.post(
        "/api/v2/extensions/org.openflexure.scan/tile",
        json={"grid": [2, 2, 1], "filename": "tile_test"},
    )
    assert resp.status_code == 200
    assert resp.json()["output"]["total_tiles"] == 4
