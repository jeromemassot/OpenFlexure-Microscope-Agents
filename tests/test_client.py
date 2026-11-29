"""Tests for OpenFlexureClient against mock API."""

import pytest
from httpx import ASGITransport, AsyncClient

from openflexure_agent.client.api_client import OpenFlexureClient
from openflexure_agent.mock.mock_server import create_mock_app


@pytest.fixture
def mock_client():
    app = create_mock_app()
    transport = ASGITransport(app=app)
    client = OpenFlexureClient(base_url="http://test")
    # inject mock ASGI transport into client's httpx client
    client._async_client = AsyncClient(transport=transport, base_url="http://test")
    return client


@pytest.mark.asyncio
async def test_client_stage_operations(mock_client):
    # Relative move
    action = await mock_client.stage.move_rel(x=150, y=250, z=30, wait=True)
    assert action.status == "completed"

    # Get position
    pos = await mock_client.stage.get_position()
    assert pos.x == 150
    assert pos.y == 250
    assert pos.z == 30

    # Absolute move
    await mock_client.stage.move_abs(x=500, y=600, z=100, wait=True)
    pos = await mock_client.stage.get_position()
    assert pos.x == 500
    assert pos.y == 600
    assert pos.z == 100

    # Zero
    await mock_client.stage.zero(wait=True)
    pos = await mock_client.stage.get_position()
    assert pos.x == 0
    assert pos.y == 0
    assert pos.z == 0


@pytest.mark.asyncio
async def test_client_camera_and_captures(mock_client):
    # Snapshot bytes
    raw_img = await mock_client.camera.get_snapshot()
    assert isinstance(raw_img, bytes)
    assert raw_img.startswith(b"\xff\xd8")

    # Capture
    action = await mock_client.camera.capture(filename="slide_01", tags=["blood_smear"], wait=True)
    assert action.status == "completed"
    capture_id = action.output["id"]

    # List
    captures = await mock_client.captures.list()
    assert any(c.id == capture_id for c in captures)

    # Download
    img_data = await mock_client.captures.download(capture_id, "slide_01.jpeg")
    assert isinstance(img_data, bytes)

    # Tags CRUD (get, add, delete_tags)
    assert await mock_client.captures.get_tags(capture_id) == ["blood_smear"]
    added_tags = await mock_client.captures.add_tags(capture_id, ["giemsa", "40x"])
    assert set(added_tags) == {"blood_smear", "giemsa", "40x"}
    remaining_tags = await mock_client.captures.delete_tags(capture_id, ["giemsa"])
    assert set(remaining_tags) == {"blood_smear", "40x"}

    # Delete
    del_res = await mock_client.captures.delete(capture_id)
    assert del_res["status"] == "deleted"


@pytest.mark.asyncio
async def test_client_autofocus_and_scan(mock_client):
    # Sharpness
    sharpness = await mock_client.autofocus.measure_sharpness()
    assert "sharpness" in sharpness

    # Fast autofocus
    action = await mock_client.autofocus.fast_autofocus(dz=50, wait=True)
    assert action.status == "completed"
    assert action.output["focus_z"] == 1500

    # Tile scan
    scan_action = await mock_client.scan.tile(grid=[2, 2, 1], filename="client_scan", wait=True)
    assert scan_action.status == "completed"
    assert scan_action.output["total_tiles"] == 4


@pytest.mark.asyncio
async def test_client_system_info(mock_client):
    desc = await mock_client.system.get_thing_description()
    assert desc["version"] == "2.10.1"

    state = await mock_client.system.get_state()
    assert "position" in state

    settings = await mock_client.system.get_settings()
    assert "camera" in settings

    logs = await mock_client.system.get_logs()
    assert "Microscope initialized" in logs
