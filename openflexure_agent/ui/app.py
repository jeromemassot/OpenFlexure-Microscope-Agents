"""FastAPI Web UI backend for OpenFlexure Microscope Agent System."""

import asyncio
import mimetypes
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

import httpx
from fastapi import FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types
from pydantic import BaseModel, Field

from openflexure_agent.adk.agent import create_microscope_operator_agent
from openflexure_agent.adk.local_llm import detect_local_endpoint_models, is_local_model
from openflexure_agent.capture_catalog import (
    delete_capture_tag,
    delete_local_capture,
    list_local_captures,
    normalize_tags,
    record_capture_metadata,
    resolve_capture_dir,
    resolve_safe_capture_file,
    safe_capture_dest_path,
    update_capture_notes,
)
from openflexure_agent.client.api_client import OpenFlexureClient
from openflexure_agent.config import Settings, get_settings, normalize_gemini_model, resolve_vertex_location
from openflexure_agent.mcp.server import create_mcp_server
from openflexure_agent.ui.mcp_manager import get_mcp_manager

UI_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = UI_DIR / "templates"
STATIC_DIR = UI_DIR / "static"

app = FastAPI(
    title="OpenFlexure Microscope AI Dashboard",
    description="Configuration, MCP Server, and Agent Console for OpenFlexure Microscope",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:8080",
        "http://localhost:8080",
    ],
    allow_origin_regex=r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$",
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Accept"],
)

# Global session service for ADK agents
_session_service = InMemorySessionService()
_cached_runners: Dict[str, Runner] = {}


# --- Request/Response Schemas ---

class EnvUpdateRequest(BaseModel):
    base_url: str = Field(default="http://microscope.local:5000")
    timeout_seconds: float = Field(default=10.0)
    action_timeout_seconds: float = Field(default=120.0)
    mock_mode: bool = Field(default=False)
    google_api_key: Optional[str] = None
    clear_google_api_key: bool = Field(default=False)
    google_genai_use_vertexai: bool = Field(default=False)
    google_cloud_project: Optional[str] = None
    google_cloud_location: Optional[str] = Field(default="global")
    google_application_credentials: Optional[str] = None
    local_llm_base_url: str = Field(default="http://127.0.0.1:1234")
    local_llm_model: Optional[str] = None
    default_gemini_model: str = Field(default="gemini-4-hydrogen")
    default_capture_dir: str = Field(default="captures")
    save_on_microscope: bool = Field(default=False)


class LocalLLMDetectRequest(BaseModel):
    base_url: Optional[str] = None


class MicroscopeConnectionTestRequest(BaseModel):
    base_url: Optional[str] = None
    mock_mode: Optional[bool] = None


class CredentialVerifyRequest(BaseModel):
    google_api_key: Optional[str] = None
    google_genai_use_vertexai: bool = False
    google_cloud_project: Optional[str] = None
    google_cloud_location: Optional[str] = "global"
    google_application_credentials: Optional[str] = None
    model: Optional[str] = None


class MCPStartRequest(BaseModel):
    transport: Literal["stdio", "sse", "streamable-http"] = Field(default="sse")
    port: int = Field(default=8000, ge=1, le=65535)
    mock_mode: Optional[bool] = None


class AgentChatRequest(BaseModel):
    message: str
    model: str = Field(default="gemini-4-hydrogen")
    session_id: Optional[str] = Field(default="default_session")
    use_mcp: bool = Field(default=False)


class MicroscopeActionRequest(BaseModel):
    action: str  # 'move', 'zero', 'autofocus', 'capture'
    params: Dict[str, Any] = Field(default_factory=dict)


class CaptureNotesUpdateRequest(BaseModel):
    path: str = Field(..., min_length=1)
    notes: str = Field(default="", max_length=50000)


class CaptureTagDeleteRequest(BaseModel):
    path: str = Field(..., min_length=1)
    tag: str = Field(..., min_length=1, max_length=200)


class CaptureDeleteRequest(BaseModel):
    path: str = Field(..., min_length=1)


class SegmentationRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=200)
    image_path: Optional[str] = None
    capture_id: Optional[str] = None
    threshold: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    highlight_mode: Literal["overlay", "contours", "masks"] = Field(default="overlay")


class SegmentationSaveRequest(BaseModel):
    preview_id: str = Field(..., min_length=1, max_length=100)
    filename: Optional[str] = None


# --- Helper: Get API Client ---

def get_client() -> OpenFlexureClient:
    settings = get_settings()
    return OpenFlexureClient(settings=settings)


# --- 1. Environment & Configuration Endpoints ---

@app.get("/api/env")
async def get_env_settings():
    """Retrieve current settings (with API key masked for safe display)."""
    s = get_settings()
    masked_key = ""
    if s.google_api_key:
        if len(s.google_api_key) > 8:
            masked_key = s.google_api_key[:4] + "..." + s.google_api_key[-4:]
        else:
            masked_key = "********"

    return {
        "base_url": s.base_url,
        "timeout_seconds": s.timeout_seconds,
        "action_timeout_seconds": s.action_timeout_seconds,
        "action_poll_interval_seconds": s.action_poll_interval_seconds,
        "mock_mode": s.mock_mode,
        "default_capture_dir": s.default_capture_dir,
        "save_on_microscope": s.save_on_microscope,
        "google_api_key_masked": masked_key,
        "has_api_key": bool(s.google_api_key),
        "google_genai_use_vertexai": s.google_genai_use_vertexai,
        "google_cloud_project": s.google_cloud_project or "",
        "google_cloud_location": s.google_cloud_location or "global",
        "google_application_credentials": s.google_application_credentials or "",
        "local_llm_base_url": s.local_llm_base_url,
        "local_llm_model": s.local_llm_model or "",
        "default_gemini_model": normalize_gemini_model(s.default_gemini_model),
    }


@app.post("/api/env")
async def update_env_settings(req: EnvUpdateRequest):
    """Save updated settings to .env file and apply to runtime."""
    existing = get_settings()
    submitted_key = req.google_api_key.strip() if (req.google_api_key and req.google_api_key.strip()) else None
    if req.clear_google_api_key and not submitted_key:
        effective_api_key = None
    elif submitted_key:
        effective_api_key = submitted_key
    else:
        effective_api_key = existing.google_api_key

    s = Settings(
        OPENFLEXURE_BASE_URL=req.base_url,
        OPENFLEXURE_TIMEOUT_SECONDS=req.timeout_seconds,
        OPENFLEXURE_ACTION_TIMEOUT_SECONDS=req.action_timeout_seconds,
        OPENFLEXURE_MOCK_MODE=req.mock_mode,
        OPENFLEXURE_DEFAULT_CAPTURE_DIR=req.default_capture_dir,
        OPENFLEXURE_SAVE_ON_MICROSCOPE=req.save_on_microscope,
        GOOGLE_API_KEY=effective_api_key,
        GOOGLE_GENAI_USE_VERTEXAI=req.google_genai_use_vertexai,
        GOOGLE_CLOUD_PROJECT=req.google_cloud_project if req.google_cloud_project else None,
        GOOGLE_CLOUD_LOCATION=req.google_cloud_location or "global",
        GOOGLE_APPLICATION_CREDENTIALS=req.google_application_credentials if req.google_application_credentials else None,
        LOCAL_LLM_BASE_URL=(req.local_llm_base_url or "http://127.0.0.1:1234").strip(),
        LOCAL_LLM_MODEL=req.local_llm_model.strip() if (req.local_llm_model and req.local_llm_model.strip()) else None,
        DEFAULT_GEMINI_MODEL=normalize_gemini_model(req.default_gemini_model),
        SEGMENTATION_MODEL_ID=existing.segmentation_model_id,
        SEGMENTATION_DEVICE=existing.segmentation_device,
        SEGMENTATION_THRESHOLD=existing.segmentation_threshold,
        SEGMENTATION_MASK_THRESHOLD=existing.segmentation_mask_threshold,
        HF_TOKEN=existing.hf_token,
    )
    s.save_to_env_file()
    _cached_runners.clear()
    return {"status": "saved", "message": "Settings saved to .env and applied to runtime."}


@app.post("/api/env/test-connection")
async def test_microscope_connection(req: Optional[MicroscopeConnectionTestRequest] = None):
    """Ping the specified (or configured) microscope URL and test hardware communication."""
    current = get_settings()
    target_url = (
        req.base_url.strip()
        if (req and req.base_url and req.base_url.strip())
        else current.base_url
    )
    target_mock = req.mock_mode if (req and req.mock_mode is not None) else current.mock_mode
    probe_settings = current.model_copy(update={"base_url": target_url, "mock_mode": target_mock})
    client = OpenFlexureClient(settings=probe_settings)
    start = time.monotonic()
    try:
        desc = await client.system.get_thing_description()
        version = desc.get("version")
        if not version:
            try:
                cfg = await client.system.get_configuration()
                stage_cfg = cfg.get("stage") if isinstance(cfg, dict) else None
                if isinstance(stage_cfg, dict):
                    version = stage_cfg.get("firmware") or stage_cfg.get("board")
            except Exception:
                version = None
        latency = round((time.monotonic() - start) * 1000, 1)
        return {
            "online": True,
            "mock_mode": target_mock,
            "version": str(version or "v2"),
            "title": desc.get("title") or "OpenFlexure Microscope",
            "latency_ms": latency,
            "url": client.base_url,
        }
    except Exception as e:
        latency = round((time.monotonic() - start) * 1000, 1)
        return {
            "online": False,
            "mock_mode": target_mock,
            "error": str(e),
            "latency_ms": latency,
            "url": client.base_url,
        }
    finally:
        await client.aclose()


@app.post("/api/env/verify-credentials")
async def verify_credentials(req: Optional[CredentialVerifyRequest] = None):
    """Verify Google Gemini credentials directly with Google GenAI API."""
    settings = get_settings()
    api_key = (req.google_api_key if req and req.google_api_key else None) or settings.google_api_key or os.environ.get("GOOGLE_API_KEY")
    use_vertex = req.google_genai_use_vertexai if req else settings.google_genai_use_vertexai
    project = (req.google_cloud_project if req and req.google_cloud_project else None) or settings.google_cloud_project or os.environ.get("GOOGLE_CLOUD_PROJECT")
    location = (req.google_cloud_location if req and req.google_cloud_location else None) or settings.google_cloud_location or os.environ.get("GOOGLE_CLOUD_LOCATION") or "global"
    creds_file = (req.google_application_credentials if req and req.google_application_credentials else None) or settings.google_application_credentials or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    model_name = normalize_gemini_model((req.model if req and req.model else None) or settings.default_gemini_model)

    if creds_file:
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = creds_file

    has_any_creds = bool(api_key or use_vertex or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"))
    if not has_any_creds:
        return {
            "valid": False,
            "model": model_name,
            "error": "No API key or Vertex AI credentials provided.",
            "message": "Please enter a Gemini API Key or configure Vertex AI parameters.",
        }

    try:
        from google import genai
        if use_vertex:
            effective_location = resolve_vertex_location(model_name, location)
            client = genai.Client(vertexai=True, project=project, location=effective_location)
        elif api_key:
            client = genai.Client(api_key=api_key)
        else:
            client = genai.Client()

        # Query model information to verify authentication
        m = client.models.get(model=model_name)
        display_name = getattr(m, "display_name", model_name)
        return {
            "valid": True,
            "model": model_name,
            "display_name": display_name,
            "message": f"Successfully verified! Access confirmed for {display_name} ({model_name}).",
        }
    except Exception as e:
        return {
            "valid": False,
            "model": model_name,
            "error": str(e),
            "message": f"Verification failed: {str(e)}",
        }


@app.get("/api/llm/local-models")
async def get_local_llm_models(base_url: Optional[str] = None):
    """Auto-detect models served by the configured (or specified) local OpenAI/LM Studio endpoint."""
    settings = get_settings()
    target_url = (base_url or settings.local_llm_base_url or "http://127.0.0.1:1234").strip()
    return await detect_local_endpoint_models(base_url=target_url)


@app.post("/api/llm/detect-local")
async def detect_local_llm_endpoint(req: Optional[LocalLLMDetectRequest] = None):
    """Probe a local OpenAI-compatible / LM Studio endpoint URL and return its loaded and available models."""
    settings = get_settings()
    target_url = (
        (req.base_url if (req and req.base_url and req.base_url.strip()) else None)
        or settings.local_llm_base_url
        or "http://127.0.0.1:1234"
    ).strip()
    return await detect_local_endpoint_models(base_url=target_url)


# --- 2. MCP Server Management Endpoints ---

@app.get("/api/mcp/status")
async def get_mcp_status():
    """Get live status and recent logs of the MCP server process."""
    manager = get_mcp_manager()
    return manager.get_status()


@app.post("/api/mcp/start")
async def start_mcp_server(req: MCPStartRequest):
    """Start the MCP server process in background."""
    manager = get_mcp_manager()
    res = manager.start(
        transport=req.transport,
        port=req.port,
        mock_mode=req.mock_mode,
    )
    return res


@app.post("/api/mcp/stop")
async def stop_mcp_server():
    """Stop the running MCP server process."""
    manager = get_mcp_manager()
    return manager.stop()


@app.get("/api/mcp/tools")
async def list_mcp_tools():
    """List all available tools exposed by the OpenFlexure MCP server."""
    server = create_mcp_server()
    tools = await server.list_tools()
    return [
        {
            "name": t.name,
            "description": t.description,
            "parameters": t.parameters if hasattr(t, "parameters") else {},
        }
        for t in tools
    ]


# --- 3. Microscope Viewport & Quick Actions ---

@app.get("/api/microscope/state")
async def get_microscope_state():
    """Get current stage position and focal sharpness."""
    client = get_client()
    try:
        pos = await client.stage.get_position()
        try:
            sharp = await client.autofocus.measure_sharpness()
            sharpness_val = sharp.get("sharpness", 0.0)
        except Exception:
            sharpness_val = None

        return {
            "position": {"x": pos.x, "y": pos.y, "z": pos.z},
            "sharpness": sharpness_val,
            "status": "connected",
        }
    except Exception as e:
        return {"position": {"x": 0, "y": 0, "z": 0}, "sharpness": None, "status": "offline", "error": str(e)}
    finally:
        await client.aclose()


PLACEHOLDER_JPEG = (
    b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00H\x00H\x00\x00\xff\xdb\x00C\x00\x08\x06"
    b"\x06\x07\x06\x05\x08\x07\x07\x07\t\t\x08\n\x0c\x14\r\x0c\x0b\x0b\x0c\x19\x12\x13\x0f"
    b"\x14\x1d\x1a\x1f\x1e\x1d\x1a\x1c\x1c $.' \",#\x1c\x1c(7),01444\x1f'9=82<.342\xff\xc0"
    b"\x00\x0b\x08\x00\x01\x00\x01\x01\x01\x11\x00\xff\xc4\x00\x1f\x00\x00\x01\x05\x01\x01"
    b"\x01\x01\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x01\x02\x03\x04\x05\x06\x07\x08\t\n"
    b"\x0b\xff\xda\x00\x08\x01\x01\x00\x00?\x00\xbf\x00\xff\xd9"
)


@app.get("/api/microscope/stream")
async def get_microscope_stream():
    """Proxy live multipart/x-mixed-replace MJPEG video stream from OpenFlexure microscope."""
    settings = get_settings()

    if settings.mock_mode:
        async def mock_mjpeg_generator():
            client = get_client()
            try:
                for _ in range(50):
                    try:
                        frame = await client.camera.get_snapshot()
                    except Exception:
                        frame = PLACEHOLDER_JPEG
                    yield (
                        b"--frame\r\n"
                        b"Content-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"
                    )
                    await asyncio.sleep(0.08)
            except (asyncio.CancelledError, GeneratorExit):
                pass
            finally:
                await client.aclose()

        return StreamingResponse(
            mock_mjpeg_generator(),
            media_type="multipart/x-mixed-replace; boundary=frame",
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0",
            },
        )

    url = f"{settings.base_url.rstrip('/')}/api/v2/streams/mjpeg"

    async def mjpeg_proxy_generator():
        stream_worked = False
        stream_timeout = httpx.Timeout(connect=5.0, read=None, write=5.0, pool=5.0)
        try:
            async with httpx.AsyncClient(timeout=stream_timeout) as stream_client:
                async with stream_client.stream("GET", url) as resp:
                    if resp.status_code == 200:
                        stream_worked = True
                        async for chunk in resp.aiter_bytes(chunk_size=65536):
                            yield chunk
        except (asyncio.CancelledError, GeneratorExit):
            return
        except Exception:
            pass

        if not stream_worked:
            # Yield fallback single frame if live stream cannot be connected
            try:
                fallback_client = get_client()
                try:
                    frame = await fallback_client.camera.get_snapshot()
                except Exception:
                    frame = PLACEHOLDER_JPEG
                finally:
                    await fallback_client.aclose()
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"
                )
            except Exception:
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n\r\n" + PLACEHOLDER_JPEG + b"\r\n"
                )

    return StreamingResponse(
        mjpeg_proxy_generator(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
            "Connection": "close",
        },
    )


@app.get("/api/microscope/snapshot")
async def get_microscope_snapshot():
    """Proxy live JPEG camera snapshot directly to browser."""
    client = get_client()
    try:
        img_bytes = await client.camera.get_snapshot()
        return Response(
            content=img_bytes,
            media_type="image/jpeg",
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0",
            },
        )
    except Exception:
        return Response(
            content=PLACEHOLDER_JPEG,
            media_type="image/jpeg",
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0",
            },
        )
    finally:
        await client.aclose()


@app.post("/api/microscope/action")
async def execute_quick_action(req: MicroscopeActionRequest):
    """Execute quick manual microscope operations (zero, move, autofocus, capture)."""
    client = get_client()
    try:
        if req.action == "zero":
            res = await client.stage.zero(wait=True)
            return {"status": "success", "message": "Stage zeroed to (0, 0, 0)", "action_id": res.id}
        elif req.action == "move":
            x = req.params.get("x")
            y = req.params.get("y")
            z = req.params.get("z")
            abs_mode = req.params.get("absolute", False)
            action_id = None
            try:
                res = await client.stage.move(x=x, y=y, z=z, absolute=abs_mode, wait=True, timeout=30.0)
                action_id = res.id
            except Exception:
                pass
            try:
                pos = await client.stage.get_position()
                pos_dict = {"x": pos.x, "y": pos.y, "z": pos.z}
            except Exception:
                pos_dict = {"x": 0, "y": 0, "z": 0}
            return {
                "status": "success",
                "message": f"Stage moved to ({pos_dict['x']}, {pos_dict['y']}, {pos_dict['z']})",
                "position": pos_dict,
                "action_id": action_id,
            }
        elif req.action == "autofocus":
            dz = req.params.get("dz", [-300, -200, -100, 0, 100, 200, 300])
            res = await client.autofocus.autofocus(dz=dz, wait=True)
            pos = await client.stage.get_position()
            return {
                "status": "success",
                "message": f"Autofocus completed. Final position: z={pos.z}",
                "output": res.output,
                "action_id": res.id,
            }
        elif req.action == "capture":
            raw_fname = req.params.get("filename")
            manual_tags = normalize_tags(req.params.get("tags"))
            manual_annotations = req.params.get("annotations") if isinstance(req.params.get("annotations"), dict) else {}
            keep_on_microscope = bool(client.settings.save_on_microscope)
            save_dir = Path(client.settings.default_capture_dir).expanduser()
            stem, cname, dest_file = safe_capture_dest_path(
                save_dir,
                raw_fname,
                default_stem=f"manual_{int(time.time())}",
            )

            if not keep_on_microscope:
                img_bytes = await client.camera.capture_to_memory(use_video_port=False)
                dest_file.write_bytes(img_bytes)
                record_capture_metadata(save_dir, dest_file, tags=manual_tags, annotations=manual_annotations)
                local_path = str(dest_file.resolve())
                return {
                    "status": "success",
                    "message": f"Capture '{cname}' saved to {local_path}",
                    "output": {
                        "name": cname,
                        "format": "jpeg",
                        "tags": manual_tags,
                        "local_path": local_path,
                    },
                    "tags": manual_tags,
                    "local_path": local_path,
                    "saved_locally": True,
                    "saved_on_microscope": False,
                }

            res = await client.camera.capture(
                filename=stem,
                tags=manual_tags,
                annotations=manual_annotations,
                temporary=False,
                wait=True,
            )
            local_path = None
            output_meta = dict(res.output) if isinstance(res.output, dict) else res.output
            if isinstance(output_meta, dict):
                cid = output_meta.get("id")
                _, out_name, out_dest = safe_capture_dest_path(
                    save_dir,
                    output_meta.get("name") or cname,
                    default_stem=stem,
                )
                dl_link = None
                links = output_meta.get("links")
                if isinstance(links, dict):
                    dl_entry = links.get("download")
                    dl_link = dl_entry.get("href") if isinstance(dl_entry, dict) else dl_entry
                if cid:
                    try:
                        img_bytes = await client.captures.download(cid, out_name, download_url=dl_link)
                        out_dest.write_bytes(img_bytes)
                        out_tags = normalize_tags(output_meta.get("tags")) or manual_tags
                        record_capture_metadata(save_dir, out_dest, tags=out_tags, annotations=manual_annotations)
                        local_path = str(out_dest.resolve())
                    except Exception:
                        pass
            msg = f"Capture '{cname}' completed"
            if local_path:
                msg += f" and saved to {local_path}"
            return {
                "status": "success",
                "message": msg,
                "output": output_meta,
                "action_id": res.id,
                "local_path": local_path,
                "saved_locally": bool(local_path),
                "saved_on_microscope": True,
            }
        else:
            raise HTTPException(status_code=400, detail=f"Unknown action: {req.action}")
    finally:
        await client.aclose()


# --- Self-Test & Readiness Routine ---

_latest_self_test: Optional[Dict[str, Any]] = None


@app.get("/api/microscope/self-test")
async def get_self_test_status():
    """Get the status of the microscope readiness check for this session."""
    from openflexure_agent.client.readiness import get_latest_readiness_result
    latest = get_latest_readiness_result() or _latest_self_test
    return {
        "has_run": latest is not None,
        "latest": latest,
    }


@app.post("/api/microscope/self-test")
async def run_self_test():
    """Execute the full microscope readiness self-test routine."""
    global _latest_self_test
    client = get_client()
    try:
        from openflexure_agent.client.readiness import run_microscope_readiness_check
        result = await run_microscope_readiness_check(client)
        _latest_self_test = result
        return result
    finally:
        await client.aclose()


@app.get("/api/captures/local")
async def get_local_captures():
    """List captured images stored in the user's configured capture folder with their attached tags and notes."""
    settings = get_settings()
    base_dir = Path(settings.default_capture_dir or "captures").expanduser()
    return list_local_captures(base_dir=base_dir)


@app.post("/api/captures/notes")
async def save_local_capture_notes(req: CaptureNotesUpdateRequest):
    """Save or clear written user notes (and attach any `#hashtag` words as tags) in `.captures_metadata.json`."""
    settings = get_settings()
    base_dir = Path(settings.default_capture_dir or "captures").expanduser()
    try:
        updated = update_capture_notes(rel_path=req.path, notes=req.notes, base_dir=base_dir)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return {"status": "saved", **updated}


@app.post("/api/captures/tags/delete")
async def remove_local_capture_tag(req: CaptureTagDeleteRequest):
    """Delete an existing tag from a captured image in `.captures_metadata.json`."""
    settings = get_settings()
    base_dir = Path(settings.default_capture_dir or "captures").expanduser()
    try:
        updated = delete_capture_tag(rel_path=req.path, tag=req.tag, base_dir=base_dir)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return {"status": "deleted", **updated}


@app.post("/api/captures/delete")
async def remove_local_capture_file(req: CaptureDeleteRequest):
    """Delete a captured image file from the configured capture folder and clean up its metadata."""
    settings = get_settings()
    base_dir = Path(settings.default_capture_dir or "captures").expanduser()
    try:
        removed = delete_local_capture(rel_path=req.path, base_dir=base_dir)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return {"status": "deleted", **removed}


@app.get("/api/captures/file")
async def get_local_capture_file(path: str):
    """Serve a full-resolution captured image file from the user's configured capture folder."""
    settings = get_settings()
    base_dir = Path(settings.default_capture_dir or "captures").expanduser()
    try:
        target_file = resolve_safe_capture_file(rel_path=path, base_dir=base_dir)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e

    guessed_mime, _ = mimetypes.guess_type(target_file.name)
    return FileResponse(
        path=str(target_file),
        media_type=guessed_mime or "image/jpeg",
        filename=target_file.name,
    )


@app.post("/api/vision/segment")
async def segment_image_endpoint(req: SegmentationRequest):
    """Run SAM 3 promptable object segmentation on a live snapshot or local capture."""
    from openflexure_agent.vision.segmentation import segment_image_source

    client = get_client()
    save_dir = resolve_capture_dir(create=True)
    try:
        result = await segment_image_source(
            client=client,
            save_dir=save_dir,
            prompt=req.prompt,
            image_path=req.image_path,
            capture_id=req.capture_id,
            threshold=req.threshold,
            highlight_mode=req.highlight_mode,
        )
        return result
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Segmentation failed: {str(e)}") from e
    finally:
        await client.aclose()


_PREVIEW_ID_RE = re.compile(r"^seg_[0-9a-f]{12}$")


@app.get("/api/vision/preview/{preview_id}")
async def get_segmentation_preview(preview_id: str):
    """Serve an unsaved in-memory segmentation overlay JPEG preview."""
    if not _PREVIEW_ID_RE.match(preview_id):
        raise HTTPException(status_code=400, detail="Invalid segmentation preview ID format.")
    from openflexure_agent.vision.segmentation import get_preview_bytes

    img_bytes = get_preview_bytes(preview_id)
    if img_bytes is None:
        raise HTTPException(status_code=404, detail="Segmentation preview not found or expired.")
    return Response(content=img_bytes, media_type="image/jpeg")


@app.post("/api/vision/save")
async def save_segmentation_preview(req: SegmentationSaveRequest):
    """Persist an in-memory segmentation preview to the configured capture directory."""
    if not _PREVIEW_ID_RE.match(req.preview_id):
        raise HTTPException(status_code=400, detail="Invalid segmentation preview ID format.")
    from openflexure_agent.vision.segmentation import save_preview_to_captures

    save_dir = resolve_capture_dir(create=True)
    try:
        return save_preview_to_captures(
            preview_id=req.preview_id,
            save_dir=save_dir,
            filename=req.filename,
        )
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to save segmented image: {str(e)}") from e


# --- 4. Google ADK Agent Console ---

_VISUAL_PROMPT_KEYWORDS = (
    "inspect",
    "describe",
    "see",
    "look",
    "view",
    "field",
    "fov",
    "stream",
    "snapshot",
    "frame",
    "classify",
    "classification",
    "identify",
    "structure",
    "tissue",
    "cell",
    "histolog",
    "patholog",
    "morpholog",
    "stain",
    "smear",
    "sample",
    "specimen",
    "slide",
    "observe",
    "examine",
    "analyz",
    "analys",
    "image",
    "picture",
    "photo",
    "what is",
    "what's",
    "what are",
    "visible",
    "nucle",
    "focus",
    "sharp",
    "blur",
)


def _needs_live_microscope_frame(message: str) -> bool:
    """Return True when a user prompt asks to visually inspect, describe, or analyze the microscope stream."""
    lowered = (message or "").lower()
    return any(kw in lowered for kw in _VISUAL_PROMPT_KEYWORDS)


@app.post("/api/agent/chat")
async def chat_with_agent(req: AgentChatRequest):
    """Execute an agent turn with the selected Gemini or local LLM model, automatically routing to specialist sub-agents."""
    settings = get_settings()
    model_name = normalize_gemini_model(req.model or settings.default_gemini_model)
    using_local = is_local_model(model_name)

    # Check Google credentials only when using a cloud Gemini model
    has_credentials = bool(
        settings.google_api_key
        or settings.google_genai_use_vertexai
        or os.environ.get("GOOGLE_API_KEY")
        or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    )

    if not using_local and not has_credentials:
        return {
            "response": (
                "⚠️ **No Google Gemini Credentials Configured**\n\n"
                "Please configure your **Google AI Studio API Key** or **Vertex AI Project Parameters** "
                "in the **Settings & .env Setup** tab above, or select a **Local Endpoint Model** from **Model Selection**."
            ),
            "tool_calls": [],
            "model_used": model_name,
            "agent_author": "microscope_operator",
        }

    session_id = req.session_id or "default_session"
    hw_tag = f"{settings.base_url}_{'mock' if settings.mock_mode else 'hw'}"
    runner_key = (
        f"{model_name}_{settings.local_llm_base_url}_{'mcp' if req.use_mcp else 'direct'}_{hw_tag}"
        if using_local
        else f"{model_name}_{'mcp' if req.use_mcp else 'direct'}_{hw_tag}"
    )

    try:
        # Get or create root orchestrator runner (with medical_assistant and scanner_specialist sub_agents)
        if runner_key not in _cached_runners:
            agent = create_microscope_operator_agent(
                model=model_name,
                use_mcp=req.use_mcp,
                settings=settings,
                include_sub_agents=True,
            )
            _cached_runners[runner_key] = Runner(
                agent=agent,
                app_name="openflexure_ui",
                session_service=_session_service,
            )

        runner = _cached_runners[runner_key]

        # Ensure session exists (InMemorySessionService returns None if not found)
        existing_session = await _session_service.get_session(
            app_name="openflexure_ui", user_id="user", session_id=session_id
        )
        if existing_session is None:
            await _session_service.create_session(
                app_name="openflexure_ui", user_id="user", session_id=session_id
            )

        # Build user turn; when using a local LLM on a visual/specimen prompt, pull a fresh frame
        # directly from the live microscope stream right now so non-tool-trained VLMs (e.g. MedGemma 1.5)
        # always analyze the live camera feed rather than a previous capture or hallucinated image.
        user_parts: List[types.Part] = [types.Part.from_text(text=req.message)]
        tool_calls = []

        if using_local and _needs_live_microscope_frame(req.message):
            live_client = get_client()
            try:
                live_jpeg = await live_client.camera.get_snapshot()
                try:
                    pos = await live_client.stage.get_position()
                    pos_dict = {"x": pos.x, "y": pos.y, "z": pos.z}
                except Exception:
                    pos_dict = None
                try:
                    sharp_res = await live_client.autofocus.measure_sharpness()
                    sharp_val = sharp_res.get("sharpness")
                except Exception:
                    sharp_val = None

                telemetry_bits = []
                if pos_dict is not None:
                    telemetry_bits.append(
                        f"Stage Coordinates: X={pos_dict['x']}, Y={pos_dict['y']}, Z={pos_dict['z']} microsteps"
                    )
                if sharp_val is not None:
                    telemetry_bits.append(f"Sharpness Score: {sharp_val}")
                telemetry_note = " | ".join(telemetry_bits) if telemetry_bits else "Live camera stream active"

                user_parts.append(
                    types.Part.from_text(
                        text=(
                            f"\n\n[Live Microscope Stream Frame Acquired Now — {telemetry_note}. "
                            "Analyze ONLY this newly attached live microscope image and telemetry.]"
                        )
                    )
                )
                user_parts.append(types.Part.from_bytes(data=live_jpeg, mime_type="image/jpeg"))
                tool_calls.append({
                    "type": "response",
                    "name": "live_microscope_stream",
                    "response": {
                        "status": "acquired_live_frame",
                        "size_bytes": len(live_jpeg),
                        "position": pos_dict,
                        "sharpness": sharp_val,
                    },
                })
            except Exception as stream_err:
                user_parts.append(
                    types.Part.from_text(
                        text=(
                            f"\n\n[Live Microscope Stream Offline ({stream_err}): No live microscope image could be "
                            "acquired right now. Inform the user that the microscope stream is unreachable and do NOT "
                            "hallucinate or reuse any previous image.]"
                        )
                    )
                )
            finally:
                await live_client.aclose()

        content = types.Content(
            role="user",
            parts=user_parts,
        )

        full_response = []
        active_author = "microscope_operator"

        def _sanitize_tool_payload(payload: Any) -> Any:
            if not isinstance(payload, dict):
                return payload
            cleaned = {}
            for k, v in payload.items():
                if k == "_inline_image_b64":
                    continue
                if isinstance(v, dict):
                    cleaned[k] = _sanitize_tool_payload(v)
                else:
                    cleaned[k] = v
            if cleaned.get("local_path") and not cleaned.get("gallery_path"):
                try:
                    base_dir = resolve_capture_dir(create=False).expanduser().resolve()
                    lp = Path(str(cleaned["local_path"])).expanduser().resolve()
                    if lp.is_relative_to(base_dir) and lp.is_file():
                        cleaned["gallery_path"] = lp.relative_to(base_dir).as_posix()
                except Exception:
                    pass
            return cleaned

        async for event in runner.run_async(
            user_id="user",
            session_id=session_id,
            new_message=content,
        ):
            if getattr(event, "author", None) and event.author != "user":
                active_author = event.author

            if event.content and event.content.parts:
                for part in event.content.parts:
                    if hasattr(part, "text") and part.text:
                        full_response.append(part.text)
                    if hasattr(part, "function_call") and part.function_call:
                        tool_calls.append({
                            "type": "call",
                            "name": getattr(part.function_call, "name", "tool"),
                            "args": _sanitize_tool_payload(getattr(part.function_call, "args", {})),
                        })
                    if hasattr(part, "function_response") and part.function_response:
                        tool_calls.append({
                            "type": "response",
                            "name": getattr(part.function_response, "name", "tool"),
                            "response": _sanitize_tool_payload(getattr(part.function_response, "response", {})),
                        })

            if event.error_message:
                full_response.append(f"\n[Error: {event.error_message}]")

        response_text = "".join(full_response).strip() or "Task completed."
        return {
            "response": response_text,
            "tool_calls": tool_calls,
            "model_used": model_name,
            "agent_author": active_author,
        }

    except Exception as e:
        err_str = str(e)
        if "API_KEY_INVALID" in err_str or "unauthenticated" in err_str.lower() or "401" in err_str:
            title = "Gemini API Authentication Error"
            hint = "Your Google API Key appears to be invalid or unauthorized. Please verify your credentials in Settings."
        elif "quota" in err_str.lower() or "429" in err_str or "resource_exhausted" in err_str.lower():
            title = "Gemini Quota Exceeded"
            hint = "API rate limit reached. Please wait a moment before trying again."
        elif "connection" in err_str.lower() and "microscope" in err_str.lower():
            title = "Hardware Connection Warning"
            hint = "Microscope hardware is offline, but you can continue chatting about microscopy protocols and analysis."
        else:
            title = "Agent Turn Error"
            hint = "An unexpected error occurred during execution."

        return {
            "response": f"❌ **{title}**:\n\n```\n{err_str}\n```\n\n{hint}",
            "tool_calls": [],
            "model_used": model_name,
            "agent_author": "microscope_operator",
        }


# --- 5. Frontend UI Serving ---

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/favicon.ico", include_in_schema=False)
async def serve_favicon():
    favicon_path = STATIC_DIR / "favicon.svg"
    if favicon_path.exists():
        return FileResponse(path=str(favicon_path), media_type="image/svg+xml")
    raise HTTPException(status_code=404, detail="Favicon not found")


@app.get("/", response_class=HTMLResponse)
async def serve_index():
    index_path = TEMPLATES_DIR / "index.html"
    if index_path.exists():
        return HTMLResponse(
            content=index_path.read_text(encoding="utf-8"),
            headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
        )
    return HTMLResponse("<h1>OpenFlexure UI loading...</h1>")


if __name__ == "__main__":
    import uvicorn
    pkg_dir = str(Path(__file__).resolve().parent.parent)
    uvicorn.run("openflexure_agent.ui.app:app", host="127.0.0.1", port=8080, reload=True, reload_dirs=[pkg_dir])
