"""Mock OpenFlexure Microscope HTTP API Server (v2.10.1).

Enables offline development and testing of agents and MCP servers without physical hardware.
"""

import io
import time
import uuid
from typing import Any, Dict, List, Optional
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field


def create_mock_app() -> FastAPI:
    """Create and configure FastAPI mock server for OpenFlexure Microscope API."""

    app = FastAPI(
        title="Mock OpenFlexure Microscope",
        version="2.10.1",
        description="Simulated OpenFlexure API for testing and offline agent development",
    )

    # Simulated microscope state
    state = {
        "stage": {"position": {"x": 0, "y": 0, "z": 0}, "type": "sangaboard"},
        "camera": {"preview": False, "shading": True},
        "settings": {
            "camera": {"resolution": [1920, 1080], "iso": 100, "exposure_mode": "auto"},
            "stage": {"step_delay": 1000},
        },
        "optimal_z_focus": 1500,
        "actions": {},
        "captures": {},
        "zips": {},
        "logs": ["Microscope initialized.", "Sangaboard connected on /dev/ttyUSB0."],
    }

    # Helper: 1x1 test JPEG image
    TEST_JPEG = (
        b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00H\x00H\x00\x00\xff\xdb\x00C\x00\x08\x06"
        b"\x06\x07\x06\x05\x08\x07\x07\x07\t\t\x08\n\x0c\x14\r\x0c\x0b\x0b\x0c\x19\x12\x13\x0f"
        b"\x14\x1d\x1a\x1f\x1e\x1d\x1a\x1c\x1c $.' \",#\x1c\x1c(7),01444\x1f'9=82<.342\xff\xc0"
        b"\x00\x0b\x08\x00\x01\x00\x01\x01\x01\x11\x00\xff\xc4\x00\x1f\x00\x00\x01\x05\x01\x01"
        b"\x01\x01\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x01\x02\x03\x04\x05\x06\x07\x08\t\n"
        b"\x0b\xff\xda\x00\x08\x01\x01\x00\x00?\x00\xbf\x00\xff\xd9"
    )

    def _create_action(action_name: str, payload: Dict[str, Any], output: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        task_id = str(uuid.uuid4())
        action_obj = {
            "id": task_id,
            "action": action_name,
            "status": "completed",
            "progress": 100,
            "input": payload,
            "output": output or {},
            "log": [{"levelname": "INFO", "message": f"Action {action_name} executed successfully"}],
            "timeRequested": time.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "timeCompleted": time.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "href": f"/api/v2/actions/{task_id}",
            "links": {"self": f"/api/v2/actions/{task_id}"},
        }
        state["actions"][task_id] = action_obj
        return action_obj

    # --- Root & System Endpoints ---

    @app.get("/api/v2/")
    async def get_thing_description():
        return {
            "title": "Mock OpenFlexure Microscope",
            "version": "2.10.1",
            "id": "openflexure:microscope:mock-device",
            "properties": {"state": {"href": "/api/v2/instrument/state"}},
            "actions": {"move": {"href": "/api/v2/actions/stage/move/"}},
        }

    @app.get("/api/v2/instrument/state")
    async def get_instrument_state():
        return state["stage"]

    @app.get("/api/v2/instrument/state/stage")
    async def get_stage_state():
        return state["stage"]

    @app.get("/api/v2/instrument/configuration")
    async def get_configuration():
        return {"version": "2.10.1", "device": "Mock Raspberry Pi 4", "extensions": ["autofocus", "scan"]}

    @app.get("/api/v2/instrument/settings")
    async def get_settings():
        return state["settings"]

    @app.put("/api/v2/instrument/settings")
    async def update_settings(payload: Dict[str, Any]):
        state["settings"].update(payload)
        return state["settings"]

    @app.get("/api/v2/instrument/stage/type")
    async def get_stage_type():
        return {"type": state["stage"]["type"]}

    @app.put("/api/v2/instrument/stage/type")
    async def set_stage_type(payload: Dict[str, Any]):
        state["stage"]["type"] = payload.get("type", "sangaboard")
        return {"type": state["stage"]["type"]}

    @app.get("/api/v2/log")
    async def get_log():
        return {"log": "\n".join(state["logs"])}

    @app.get("/api/v2/extensions")
    async def list_extensions():
        return [
            {"title": "Autofocus", "pythonName": "org.openflexure.autofocus"},
            {"title": "Camera-Stage Mapping", "pythonName": "org.openflexure.camera-stage-mapping"},
            {"title": "Scan", "pythonName": "org.openflexure.scan"},
            {"title": "ZipBuilder", "pythonName": "org.openflexure.zipbuilder"},
            {"title": "AutoStorage", "pythonName": "org.openflexure.autostorage"},
        ]

    # --- Actions Management ---

    @app.get("/api/v2/actions")
    async def list_actions():
        return list(state["actions"].values())

    @app.get("/api/v2/actions/{task_id}")
    async def get_action(task_id: str):
        if task_id not in state["actions"]:
            raise HTTPException(status_code=404, detail="Action not found")
        return state["actions"][task_id]

    @app.delete("/api/v2/actions/{task_id}")
    async def cancel_action(task_id: str):
        if task_id not in state["actions"]:
            raise HTTPException(status_code=404, detail="Action not found")
        action = state["actions"][task_id]
        action["status"] = "cancelled"
        return action

    # --- Stage Movement ---

    @app.post("/api/v2/actions/stage/move/")
    async def move_stage(payload: Dict[str, Any]):
        pos = state["stage"]["position"]
        absolute = payload.get("absolute", False)
        if absolute:
            if "x" in payload and payload["x"] is not None:
                pos["x"] = payload["x"]
            if "y" in payload and payload["y"] is not None:
                pos["y"] = payload["y"]
            if "z" in payload and payload["z"] is not None:
                pos["z"] = payload["z"]
        else:
            pos["x"] += payload.get("x") or 0
            pos["y"] += payload.get("y") or 0
            pos["z"] += payload.get("z") or 0

        state["logs"].append(f"Stage moved to ({pos['x']}, {pos['y']}, {pos['z']})")
        return _create_action("stage_move", payload, output={"position": dict(pos)})

    @app.post("/api/v2/actions/stage/zero/")
    async def zero_stage(payload: Optional[Dict[str, Any]] = None):
        state["stage"]["position"] = {"x": 0, "y": 0, "z": 0}
        state["logs"].append("Stage zeroed to (0, 0, 0)")
        return _create_action("stage_zero", payload or {}, output={"position": {"x": 0, "y": 0, "z": 0}})

    # --- Camera, Stream & Captures ---

    @app.get("/api/v2/streams/snapshot")
    async def stream_snapshot():
        return Response(content=TEST_JPEG, media_type="image/jpeg")

    @app.get("/api/v2/streams/mjpeg")
    async def stream_mjpeg():
        async def mock_frame_gen():
            for _ in range(5):
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + TEST_JPEG + b"\r\n"
        return StreamingResponse(mock_frame_gen(), media_type="multipart/x-mixed-replace; boundary=frame")

    @app.post("/api/v2/actions/camera/capture/")
    async def camera_capture(payload: Dict[str, Any]):
        capture_id = str(uuid.uuid4())
        filename = payload.get("filename") or f"capture_{int(time.time())}"
        capture_info = {
            "id": capture_id,
            "name": f"{filename}.jpeg",
            "path": f"/var/openflexure/data/captures/{filename}.jpeg",
            "format": "jpeg",
            "time": time.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tags": payload.get("tags", []),
            "annotations": payload.get("annotations", {}),
            "links": {
                "download": f"/api/v2/captures/{capture_id}/download/{filename}.jpeg",
                "self": f"/api/v2/captures/{capture_id}",
            },
        }
        state["captures"][capture_id] = capture_info
        state["logs"].append(f"Captured image {filename}.jpeg ({capture_id})")
        return _create_action("camera_capture", payload, output=capture_info)

    @app.post("/api/v2/actions/camera/ram-capture/")
    async def camera_ram_capture(payload: Dict[str, Any], request: Request):
        accept = (request.headers.get("accept") or "").lower()
        if "image/jpeg" in accept:
            return Response(content=TEST_JPEG, media_type="image/jpeg")
        return _create_action("ram_capture", payload, output={"status": "captured_in_ram"})

    @app.post("/api/v2/actions/camera/preview/start")
    async def preview_start(payload: Optional[Dict[str, Any]] = None):
        state["camera"]["preview"] = True
        return _create_action("preview_start", payload or {})

    @app.post("/api/v2/actions/camera/preview/stop")
    async def preview_stop(payload: Optional[Dict[str, Any]] = None):
        state["camera"]["preview"] = False
        return _create_action("preview_stop", payload or {})

    @app.get("/api/v2/captures")
    async def list_captures():
        return list(state["captures"].values())

    @app.get("/api/v2/captures/{capture_id}")
    async def get_capture(capture_id: str):
        if capture_id not in state["captures"]:
            raise HTTPException(status_code=404, detail="Capture not found")
        return state["captures"][capture_id]

    @app.delete("/api/v2/captures/{capture_id}")
    async def delete_capture(capture_id: str):
        if capture_id not in state["captures"]:
            raise HTTPException(status_code=404, detail="Capture not found")
        del state["captures"][capture_id]
        return {"status": "deleted", "id": capture_id}

    @app.get("/api/v2/captures/{capture_id}/download/{filename}")
    async def download_capture(capture_id: str, filename: str):
        if capture_id not in state["captures"]:
            raise HTTPException(status_code=404, detail="Capture not found")
        return Response(content=TEST_JPEG, media_type="image/jpeg")

    @app.get("/api/v2/captures/{capture_id}/tags")
    async def get_capture_tags(capture_id: str):
        if capture_id not in state["captures"]:
            raise HTTPException(status_code=404, detail="Capture not found")
        return list(state["captures"][capture_id].get("tags", []))

    @app.put("/api/v2/captures/{capture_id}/tags")
    async def add_capture_tags(capture_id: str, tags: List[str]):
        if capture_id not in state["captures"]:
            raise HTTPException(status_code=404, detail="Capture not found")
        existing = list(state["captures"][capture_id].get("tags", []))
        for t in tags:
            if t not in existing:
                existing.append(t)
        state["captures"][capture_id]["tags"] = existing
        return existing

    @app.delete("/api/v2/captures/{capture_id}/tags")
    async def delete_capture_tags(capture_id: str, request: Request):
        if capture_id not in state["captures"]:
            raise HTTPException(status_code=404, detail="Capture not found")
        to_remove = set(await request.json())
        remaining = [t for t in state["captures"][capture_id].get("tags", []) if t not in to_remove]
        state["captures"][capture_id]["tags"] = remaining
        return remaining

    # --- Autofocus Extension ---

    @app.post("/api/v2/extensions/org.openflexure.autofocus/measure_sharpness")
    async def measure_sharpness():
        current_z = state["stage"]["position"]["z"]
        optimal_z = state["optimal_z_focus"]
        diff = abs(current_z - optimal_z)
        sharpness = max(1.0, 100.0 - (diff * 0.05))
        return {"sharpness": sharpness, "z": current_z}

    @app.post("/api/v2/extensions/org.openflexure.autofocus/autofocus")
    async def autofocus(payload: Dict[str, Any]):
        state["stage"]["position"]["z"] = state["optimal_z_focus"]
        state["logs"].append(f"Autofocus completed at z={state['optimal_z_focus']}")
        return _create_action("autofocus", payload, output={"focus_z": state["optimal_z_focus"], "sharpness": 100.0})

    @app.post("/api/v2/extensions/org.openflexure.autofocus/fast_autofocus")
    async def fast_autofocus(payload: Dict[str, Any]):
        state["stage"]["position"]["z"] = state["optimal_z_focus"]
        state["logs"].append(f"Fast autofocus completed at z={state['optimal_z_focus']}")
        return _create_action("fast_autofocus", payload, output={"focus_z": state["optimal_z_focus"], "sharpness": 99.5})

    # --- Camera-Stage Mapping Extension ---

    @app.get("/api/v2/extensions/org.openflexure.camera-stage-mapping/get_calibration")
    async def get_calibration():
        return {
            "matrix": [[1.25, 0.0], [0.0, 1.25]],
            "pixel_size": 0.5,
            "units": "microns",
        }

    @app.post("/api/v2/extensions/org.openflexure.camera-stage-mapping/move_in_image_coordinates")
    async def move_in_image_coordinates(payload: Dict[str, Any]):
        dx_pixels = payload.get("x", 0)
        dy_pixels = payload.get("y", 0)
        # convert pixels to steps
        pos = state["stage"]["position"]
        pos["x"] += int(dx_pixels * 2)
        pos["y"] += int(dy_pixels * 2)
        return _create_action("move_in_image_coordinates", payload, output={"position": dict(pos)})

    # --- Scan Extension ---

    @app.post("/api/v2/extensions/org.openflexure.scan/tile")
    async def tile_scan(payload: Dict[str, Any]):
        grid = payload.get("grid", [3, 3, 1])
        total_tiles = grid[0] * grid[1] * (grid[2] if len(grid) > 2 else 1)
        created_captures = []
        for i in range(total_tiles):
            cid = str(uuid.uuid4())
            fname = f"{payload.get('filename', 'scan')}_tile_{i}.jpeg"
            cinfo = {"id": cid, "name": fname, "format": "jpeg", "links": {"download": f"/api/v2/captures/{cid}/download/{fname}"}}
            state["captures"][cid] = cinfo
            created_captures.append(cid)
        return _create_action("tile_scan", payload, output={"total_tiles": total_tiles, "captures": created_captures})

    # --- Zipbuilder Extension ---

    @app.post("/api/v2/extensions/org.openflexure.zipbuilder/build")
    async def zip_build(payload: Dict[str, Any]):
        session_id = str(uuid.uuid4())
        zip_obj = {"id": session_id, "zip_size": 1024, "data_size": 2048, "links": {"download": f"/api/v2/extensions/org.openflexure.zipbuilder/get/{session_id}"}}
        state["zips"][session_id] = zip_obj
        return _create_action("zip_build", payload, output=zip_obj)

    @app.get("/api/v2/extensions/org.openflexure.zipbuilder/get")
    async def list_zips():
        return list(state["zips"].values())

    @app.get("/api/v2/extensions/org.openflexure.zipbuilder/get/{session_id}")
    async def download_zip(session_id: str):
        if session_id not in state["zips"]:
            raise HTTPException(status_code=404, detail="Zip not found")
        # Dummy zip header
        return Response(content=b"PK\x05\x06" + b"\x00" * 18, media_type="application/zip")

    @app.delete("/api/v2/extensions/org.openflexure.zipbuilder/get/{session_id}")
    async def delete_zip(session_id: str):
        if session_id not in state["zips"]:
            raise HTTPException(status_code=404, detail="Zip not found")
        del state["zips"][session_id]
        return {"status": "deleted", "id": session_id}

    return app


if __name__ == "__main__":
    import uvicorn
    app = create_mock_app()
    uvicorn.run(app, host="127.0.0.1", port=5000)
