# OpenFlexure Microscope Agent & MCP Server

![Python](https://img.shields.io/badge/Python-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Google ADK](https://img.shields.io/badge/Google_ADK-Framework-4285F4?style=for-the-badge&logo=google&logoColor=white)
![Google Gemini](https://img.shields.io/badge/Google_Gemini-4_Hydrogen_%7C_3.8-8E75C4?style=for-the-badge&logo=googlegemini&logoColor=white)
![Local LLM](https://img.shields.io/badge/LM_Studio_%7C_Local_LLM-MedGemma_1.5_%7C_OpenAI-10B981?style=for-the-badge)
![Model Context Protocol](https://img.shields.io/badge/MCP-Server-black?style=for-the-badge&logo=anthropic&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Framework-009688?style=for-the-badge&logo=fastapi&logoColor=white)
![Pydantic](https://img.shields.io/badge/Pydantic-v2-E92063?style=for-the-badge&logo=pydantic&logoColor=white)
![HTTPX](https://img.shields.io/badge/HTTPX-Async_Client-11998e?style=for-the-badge)
![Raspberry Pi](https://img.shields.io/badge/Raspberry_Pi-4B-C51A4A?style=for-the-badge&logo=raspberrypi&logoColor=white)
![OpenFlexure](https://img.shields.io/badge/OpenFlexure-API_v2.10.1-006699?style=for-the-badge)
![Pytest](https://img.shields.io/badge/Pytest-Async_Tests-0A9EDC?style=for-the-badge&logo=pytest&logoColor=white)
![Tailwind CSS](https://img.shields.io/badge/Tailwind_CSS-Dark_%26_Light_UI-38B2AC?style=for-the-badge&logo=tailwindcss&logoColor=white)

An agentic hardware control system, interactive web console, and **Model Context Protocol (MCP)** server for the [OpenFlexure Microscope](https://openflexure.org/), built against the **OpenFlexure Microscope HTTP API v2.10.1** specification.

Designed to connect an OpenFlexure microscope running on a **Raspberry Pi 4** (or the built-in hardware-free simulator) with **Google Agent Development Kit (ADK)** agents powered by either **Google Gemini** or **local OpenAI-compatible / LM Studio endpoints** (such as **MedGemma 1.5**), browser-based laboratory workflows, and external MCP clients (Claude Desktop, Claude Code, Cursor, Antigravity).

---

## Architecture Overview

```mermaid
flowchart TD
    subgraph Interfaces["User & External Client Layer"]
        Browser["Web UI Dashboard & Capture Lightbox (openflexure-ui :8080)"]
        ExtMCP["External MCP Hosts (Claude, Cursor, Antigravity)"]
        CLI["CLI & Python SDK (openflexure-agent)"]
    end

    subgraph Orchestration["Application & Multi-Agent Layer"]
        FastAPIUI["FastAPI UI Backend, Gallery API & Stream Proxy (ui.app)"]
        MCPMgr["MCP Subprocess Manager (ui.mcp_manager)"]
        ADK["Google ADK Runner & 3-Agent Team (Operator / Medical Assistant / Scanner)"]
        Gemini["Cloud LLMs: Gemini 4 Hydrogen & Gemini 3.8 Flash (AI Studio / Vertex AI)"]
        LocalLLM["Local LLMs: LM Studio / OpenAI Endpoint (e.g. MedGemma 1.5 :1234)"]
    end

    subgraph Tooling["Tool & Protocol Layer"]
        DirectTools["Option A: 16 Direct ADK Tools + Multimodal Vision Callback (adk.direct_tools)"]
        MCPToolset["ADK McpToolset Adapter (adk.mcp_toolset)"]
        MCPServer["Option B: FastMCP Server - 22 Tools, 3 Resources, 3 Prompts (mcp.server)"]
    end

    subgraph ClientLayer["Core Client & Storage Layer"]
        OFClient["OpenFlexure Async Client - 9 Subsystems & Action Polling (client)"]
        Readiness["6-Point Hardware Readiness Diagnostics (client.readiness)"]
        LocalStore["Local Capture Folder & Tag Catalog (capture_catalog / .captures_metadata.json)"]
    end

    subgraph Backends["Microscope Hardware & Simulation Layer"]
        RPi["OpenFlexure Server v2.10.1 on Raspberry Pi 4 (http://microscope.local:5000)"]
        Mock["FastAPI Mock Simulator (In-Process ASGI or openflexure-mock :5000)"]
    end

    Browser -->|"Chat, Settings, Gallery & Quick Actions"| FastAPIUI
    Browser -.->|"Direct MJPEG Stream (with Proxy Fallback)"| RPi
    FastAPIUI -->|"Agent Turns"| ADK
    FastAPIUI -->|"Auto-Detect Local Models"| LocalLLM
    FastAPIUI -->|"Start / Stop / Logs"| MCPMgr
    FastAPIUI -->|"Manual Jog, Stream Proxy & Self-Test"| OFClient
    FastAPIUI <-->|"Thumbnails, Tags & Full-Res Images"| LocalStore
    CLI --> ADK
    CLI --> OFClient

    ADK <-->|"GenerateContent (v1beta / v1beta1)"| Gemini
    ADK <-->|"LocalOpenAILlm (/v1/chat/completions + Vision)"| LocalLLM
    ADK --> DirectTools
    ADK --> MCPToolset
    MCPToolset -->|"stdio"| MCPServer
    MCPMgr -.->|"Spawns SSE Process (:8000)"| MCPServer
    ExtMCP -->|"stdio / SSE / Streamable HTTP"| MCPServer

    DirectTools --> OFClient
    MCPServer --> OFClient
    DirectTools -->|"Save JPEGs & Tags"| LocalStore
    MCPServer -->|"Save JPEGs & Tags"| LocalStore

    OFClient <--> Readiness
    OFClient -->|"HTTP REST API v2.10.1"| RPi
    OFClient -->|"OPENFLEXURE_MOCK_MODE=true"| Mock
```

---

## Key Features

- **Typed Python Client Library (`openflexure_agent.client`)**:
  - Complete asynchronous API coverage for OpenFlexure v2.10.1 across 9 subsystems: `stage`, `camera`, `autofocus`, `mapping`, `scan`, `captures`, `storage`, `zipbuilder`, and `system`.
  - **Intelligent Action Polling**: Transparently polls `/api/v2/actions/{task_id}` until hardware movements, autofocus routines, captures, or scans finish (`wait=True`), with configurable timeouts and structured error reporting.
  - **Live Snapshot & MJPEG Frame Extraction**: `CameraClient.get_snapshot()` acquires a live JPEG snapshot (`/api/v2/streams/snapshot`) and automatically falls back to parsing a complete JPEG frame directly from the `multipart/x-mixed-replace` live MJPEG stream (`/api/v2/streams/mjpeg`).
  - **6-Point Readiness Diagnostics (`openflexure_agent.client.readiness`)**: Automated hardware self-test verifying controller/Sangaboard identity, live JPEG snapshot stream, stage telemetry, safe actuator motion (`±1000` microsteps on X), focal sharpness evaluation, and capture gallery storage.
  - **Local-Only vs. Hardware Capture Control (`OPENFLEXURE_SAVE_ON_MICROSCOPE`) & Tag Catalog (`openflexure_agent.capture_catalog`)**:
    - By default (`OPENFLEXURE_SAVE_ON_MICROSCOPE=false`), single image captures use volatile RAM capture (`CameraClient.capture_to_memory()` via `POST /api/v2/actions/camera/ram-capture/`) so **zero files are written to the microscope SD card**, and agent metadata reports only the local file path in `OPENFLEXURE_DEFAULT_CAPTURE_DIR` (never a `'Microscope Storage Path'`). Multi-tile grid scans prompt for a `<folder_name>`, download all tile JPEGs into `<OPENFLEXURE_DEFAULT_CAPTURE_DIR>/<folder_name>/`, and immediately purge temporary captures from the microscope. Enabling **"Also save image captures on the local microscope hardware"** in Settings retains copies on the Raspberry Pi as well.
    - Tags and annotations attached to captures are persisted locally in `<OPENFLEXURE_DEFAULT_CAPTURE_DIR>/.captures_metadata.json` (with automatic fallback extraction of embedded OpenFlexure EXIF/JPEG `"tags"` on pre-existing files).
- **Model Context Protocol (MCP) Server (`openflexure_agent.mcp`)**:
  - FastMCP server exposing **22 tools**, **3 resources** (`microscope://state`, `microscope://settings`, `microscope://logs`), and **3 workflow prompts** (`find_and_capture_sample`, `grid_scan_area`, `classify_sample_tissue`).
  - Supports `stdio`, `sse`, and `streamable-http` transports.
- **Google Agent Development Kit (ADK) Multi-Agent Integration (`openflexure_agent.adk`)**:
  - **Hierarchical 3-Agent Team with Automatic Delegation**:
    1. **`microscope_operator` (OpenFlexure Microscope AI Operator)**: Root orchestrator and primary lab assistant handling 3D stage control, autofocus, single captures, pixel navigation, 6-point hardware readiness diagnostics, and automatic routing (`transfer_to_agent`) to specialist sub-agents.
    2. **`medical_assistant` (OpenFlexure Medical & Histopathology Assistant)**: Biomedical and histological vision specialist that inspects the live microscope stream (`inspect_microscope_field`), describes what is visible through the microscope, identifies cellular and histological structures, and proposes a structured tissue classification with morphological rationale and differential diagnoses.
    3. **`scanner_specialist` (OpenFlexure Automated Scanning Specialist)**: Multi-tile 3D grid scanning specialist (`run_tile_scan`) that prompts the user for a target subfolder name and downloads all tile captures into `<OPENFLEXURE_DEFAULT_CAPTURE_DIR>/<folder_name>/`.
  - **Token-Safe Multimodal Live Stream Vision (`_inject_microscope_vision_callback`)**: Built-in ADK `before_model_callback` loads JPEG bytes directly from `local_path` on disk on the active turn and attaches them as binary `inline_data` (`image/jpeg`) without storing large base64 strings in session text history—preventing context-window token overflows across both cloud and 8K-context local vision models.
  - **Local LLM / LM Studio Integration (`openflexure_agent.adk.local_llm`)**:
    - **`LocalOpenAILlm` (`BaseLlm` Adapter)**: Run the full 3-agent hierarchy against any local OpenAI-compatible server (e.g. **LM Studio** serving **MedGemma 1.5** `medgemma-1.5-4b-it`, Qwen, etc.) at `LOCAL_LLM_BASE_URL` (default `http://127.0.0.1:1234`) with zero cloud API keys required.
    - **Automatic Endpoint Model Detection**: Queries `/api/v1/models`, `/api/v0/models`, and `/v1/models` to automatically detect which model is actively loaded in memory, its human-readable display name, vision support, and all other non-embedding chat models on the endpoint.
    - **Multimodal Vision & Hybrid Tool Calling**: Converts microscope `inline_data` frames into OpenAI `image_url` data URIs, supports both native OpenAI `tools` and compact JSON prompt-based function calling for Gemma 3 / MedGemma 1.5 templates, merges adjacent same-role turns for strict Jinja templates, and strips internal `thought` preambles.
  - **16 Direct Function Tools** (`OpenFlexureDirectTools`) with graceful error discrimination—distinguishing offline/unreachable hardware (`hardware_offline`) from operational errors (`error`) so agents can continue chatting and planning protocols even without hardware attached.
  - **`McpToolset` Adapter** connecting Google ADK agents to the OpenFlexure MCP server over `stdio`.
  - **Smart Gemini 4 Endpoint Routing**: Cloud agents target `gemini-4-hydrogen` (or `gemini-3.8-flash`) and resolve Vertex AI endpoints to `global` (`https://aiplatform.googleapis.com/`, or `us` / `eu` multi-regions) even if a legacy regional value was stored in `.env`.
- **Interactive Web UI Dashboard (`openflexure-ui`)**:
  - **Multi-Agent Chat Console with Cloud & Local Model Selection**: Conversational control with automatic specialist routing (`microscope_operator`, `medical_assistant`, `scanner_specialist`), unified **Model Selection** dropdown listing both **Google Gemini** models and **auto-detected Local Endpoint models** (e.g. `Local: Medgemma 1.5 4B Instruct (medgemma-1.5-4b-it) — Loaded`), Direct vs. MCP Toolset transport toggle, quick-action prompt chips (including **🧬 Classify Tissue**), collapsible JSON tool-call execution traces, and rich **GitHub-Flavored Markdown** rendering (Marked.js + DOMPurify with offline parser fallback).
  - **Live Camera Viewport & Compact Stage/Jog Controls**: Direct hardware MJPEG live stream with automatic server-proxy fallback (`/api/microscope/stream`) and single-frame Snapshot mode, paired with a compact merged **Stage & Manual Jog** card—vertically stacked `(x, y, z)` microstep readouts and focal sharpness meter on the left, alongside the step-size selector (`100` / 12μm, `1k` / 0.1mm, `5k` / 0.6mm, `20k` / 2.4mm), 3×3 XY cross-pad, Zero Stage, and Z / Auto Focus controls on the right—plus a collapsible **Readiness Check** panel.
  - **Captured Images Collection Browser & Full-Resolution Lightbox Popup**: Located directly below **Readiness Check** on the right sidebar (`#captured-images-card`), displaying live-updating thumbnails of images saved in the user's configured capture folder (including tile-scan subfolders), `#tag` chips for every tag attached to an image, interactive tag filter pills, and a **Full-Resolution Popup Modal** (`#capture-lightbox-modal`) with pixel dimensions, tag list, one-click download, and `◀ Prev` / `Next ▶` + keyboard (`←`, `→`, `Esc`) navigation.
  - **MCP Server Manager**: Start/stop a background SSE MCP server process, monitor PID/uptime/console logs, and inspect all registered MCP tools.
  - **Environment, Storage & Local/Cloud LLM Setup**: Manage `.env` settings in the browser, toggle Mock Mode, configure the local capture folder and hardware-save checkbox (`OPENFLEXURE_SAVE_ON_MICROSCOPE`), configure **Google AI Studio** or **Vertex AI**, enter a **Local LLM / LM Studio Endpoint URL** (`LOCAL_LLM_BASE_URL`) with one-click **Auto-Detect Model from Endpoint**, and switch between **Light / Dark / System** themes. Runs with Uvicorn auto-reload scoped to `openflexure_agent/`.
- **Built-in Mock Simulator (`openflexure_agent.mock`)**:
  - FastAPI simulation of OpenFlexure HTTP API v2.10.1 supporting 3D stage travel, Z-dependent sharpness curves (peaking at `z=1500`), MJPEG/JPEG camera streams, multi-tile grid scans, capture downloads, and zip archives.
  - Runs **in-process** via ASGI transport when `OPENFLEXURE_MOCK_MODE=true` (zero external processes needed) or as a standalone HTTP server via `openflexure-mock`.

---

## Installation

### Prerequisites
- Python 3.10+
- *(Optional)* Raspberry Pi 4 running OpenFlexure Microscope Server v2.10.1
- **AI Model Provider** (one of the following):
  - **Cloud**: Google AI Studio API Key or Google Cloud Vertex AI credentials, **or**
  - **Local**: LM Studio or any OpenAI-compatible local server (e.g. `http://127.0.0.1:1234` serving **MedGemma 1.5** `medgemma-1.5-4b-it`)

### Setup
```bash
# Clone and enter the repository
git clone https://github.com/jeromemassot/OpenFlexure-Microscope-Agents.git
cd OpenFlexure-Microscope-Agents

# Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install package with Google ADK (required for Web UI & agents) and test dependencies
pip install -e ".[adk,dev]"
```

*(If you only need the standalone Python HTTP client, Mock server, or MCP server without Google ADK or `pytest`, you can run `pip install -e .`.)*

Copy the example environment file:
```bash
cp .env.example .env
```

---

## Web UI Application (Quickstart)

Launch the unified dashboard:
```bash
openflexure-ui
```
Open **http://127.0.0.1:8080** in your browser (customizable via `--host` and `--port`).

From the Web UI you can:
1. **Settings & `.env` Setup**: Configure the microscope URL (or enable **Mock Simulator** for hardware-free testing), choose your local capture directory (`captures`) and whether captures should also be saved on the microscope hardware, configure **Google AI Studio** / **Vertex AI** credentials, or enter your **Local LLM / LM Studio Endpoint URL** (`http://127.0.0.1:1234`) and auto-detect the served model.
2. **Run Readiness Diagnostics**: Click **Run Tests** in the chat header (or **Test** in the sidebar Readiness Check card) to execute the 6-point hardware self-test.
3. **Operate via Chat or Manual Controls**: Select any cloud Gemini or local endpoint model in **Model Selection**, watch the live MJPEG feed, jog the stage manually across X/Y/Z, or instruct the AI Operator in natural language while inspecting collapsible tool calls in real time.
4. **Browse Captured Images & Tags**: Inspect thumbnails and attached `#tags` in the **Captured Images** panel right below **Readiness Check**, filter by tag, and click any thumbnail to view the full-resolution image in a popup window.
5. **MCP Server Manager**: Launch and monitor an SSE MCP server on port `8000` with live console log streaming.

---

## Configuration Reference (`.env`)

| Variable | Default | Description |
| :--- | :--- | :--- |
| `OPENFLEXURE_BASE_URL` | `http://microscope.local:5000` | Base URL of the OpenFlexure HTTP server on Raspberry Pi 4. |
| `OPENFLEXURE_MOCK_MODE` | `false` | Route client requests to the in-process simulated microscope (`true`/`false`). |
| `OPENFLEXURE_DEFAULT_CAPTURE_DIR` | `captures` | Local directory where captured full-resolution images, scan tiles, and `.captures_metadata.json` tag records are saved. |
| `OPENFLEXURE_SAVE_ON_MICROSCOPE` | `false` | Whether to also save captured images on the local microscope hardware (`true`/`false`). When `false` (default), single captures use volatile RAM capture (`POST /api/v2/actions/camera/ram-capture/`) so nothing is written to the microscope SD card (and no `'Microscope Storage Path'` is reported), while tile scans mark captures `temporary=True` and immediately delete them from the microscope after local download. |
| `OPENFLEXURE_TIMEOUT_SECONDS` | `10.0` | Timeout (seconds) for standard HTTP requests. |
| `OPENFLEXURE_ACTION_TIMEOUT_SECONDS` | `120.0` | Maximum polling timeout (seconds) for long-running hardware actions (moves, scans). |
| `OPENFLEXURE_ACTION_POLL_INTERVAL_SECONDS` | `0.25` | Polling interval (seconds) while waiting on pending microscope actions. |
| `GOOGLE_API_KEY` | *(unset)* | Google AI Studio API key (also synced to `GEMINI_API_KEY` at runtime; not required when using a `local/...` model). |
| `GOOGLE_GENAI_USE_VERTEXAI` | `false` | Use Google Cloud Vertex AI instead of AI Studio (`true`/`false`). |
| `GOOGLE_CLOUD_PROJECT` | *(unset)* | Google Cloud Project ID when `GOOGLE_GENAI_USE_VERTEXAI=true`. |
| `GOOGLE_CLOUD_LOCATION` | `global` | Google Cloud location for Vertex AI endpoints (`global`, `us`, or `eu` for Gemini 4 Hydrogen). |
| `GOOGLE_APPLICATION_CREDENTIALS` | *(unset)* | Optional path to a GCP Service Account JSON key (omit if using ADC). |
| `LOCAL_LLM_BASE_URL` | `http://127.0.0.1:1234` | Base URL of a local LM Studio or OpenAI-compatible server (`/v1` suffix optional). |
| `LOCAL_LLM_MODEL` | *(auto-detected)* | Optional preferred model ID served by the local endpoint (e.g. `medgemma-1.5-4b-it`). Automatically detected when online. |
| `DEFAULT_GEMINI_MODEL` | `gemini-4-hydrogen` | Default primary AI model (`gemini-4-hydrogen`, `gemini-3.8-flash`, or `local/<model_id>` such as `local/medgemma-1.5-4b-it`). |

### Supported Cloud & Local Models

| Provider | Display Name / Example | Model Selection ID | Endpoint / Notes |
| :--- | :--- | :--- | :--- |
| **Google Gemini** | **Gemini 4 Hydrogen** *(Default)* | `gemini-4-hydrogen` | AI Studio (`v1beta`) or Vertex AI (`location="global"`, `us`, `eu`) |
| **Google Gemini** | **Gemini 3.8 Flash** | `gemini-3.8-flash` | AI Studio (`v1beta`) or Vertex AI (`location="global"` / regional) |
| **Local Endpoint (LM Studio / OpenAI)** | **MedGemma 1.5 4B Instruct** *(or any loaded chat/vision LLM)* | `local/medgemma-1.5-4b-it` | Auto-discovered from `LOCAL_LLM_BASE_URL` (`/api/v1/models`, `/api/v0/models`, `/v1/models`); supports multimodal vision & tool calling without cloud credentials |

> **Note on Vertex AI Locations**: `gemini-4-hydrogen` is served on the `global` endpoint (`GOOGLE_CLOUD_LOCATION=global`) and the `us` / `eu` multi-regions rather than single regions like `us-central1`. Both the Web UI credential check and ADK agent builder (`resolve_vertex_location` in `openflexure_agent.config`) automatically route `gemini-4-*` calls to `global` if a single-region location is configured.

> **Using LM Studio / Local LLMs**: Start your local server in LM Studio (default `http://127.0.0.1:1234`) with a model such as **MedGemma 1.5** (`medgemma-1.5-4b-it`). On page load—or when clicking **Auto-Detect Model from Endpoint** in **Settings & `.env` Setup**—the dashboard automatically detects the actively loaded model and adds it to the **Model Selection** dropdown.

---

## CLI Entry Points

Installing the package registers four CLI commands (also accessible via `python -m openflexure_agent.cli {ui,mcp,mock,agent}`):

```bash
# 1. Web UI Dashboard (default: 127.0.0.1:8080, auto-reloads on Python code changes)
openflexure-ui [--host 127.0.0.1] [--port 8080] [--no-reload]

# 2. MCP Server (transports: stdio, sse, streamable-http)
openflexure-mcp [--base-url URL] [--mock] [--transport stdio|sse|streamable-http] [--port 8000]

# 3. Standalone Mock OpenFlexure API Server (default: 127.0.0.1:5000)
openflexure-mock [--host 127.0.0.1] [--port 5000]

# 4. ADK Agent CLI Loader (supports Gemini or local/<model_id>)
openflexure-agent [--role operator|scanner|medical_assistant] [--mcp] [--model gemini-4-hydrogen|local/medgemma-1.5-4b-it] [--local-url http://127.0.0.1:1234] [--base-url URL] [prompt ...]
```

---

## Connecting to the Raspberry Pi 4

1. **Physical Connection**: Connect your computer to the Raspberry Pi 4 via Ethernet or shared Wi-Fi network.
2. **Network Discovery**:
   - OpenFlexure advertises via mDNS as `microscope.local` by default:
     ```bash
     ping microscope.local
     ```
   - Verify the HTTP v2 API endpoint (using `microscope.local` or a direct IP such as `192.168.1.100`):
     ```bash
     curl http://microscope.local:5000/api/v2/
     ```
3. **Configure Environment**:
   Set `OPENFLEXURE_BASE_URL` in `.env` (with `OPENFLEXURE_MOCK_MODE=false`):
   ```bash
   OPENFLEXURE_BASE_URL=http://microscope.local:5000
   OPENFLEXURE_MOCK_MODE=false
   ```

---

## Running the Mock Simulator (Hardware-Free)

You can develop and test without physical hardware in two ways:

1. **In-Process Mock Mode (Recommended for Web UI, ADK & MCP)**:
   Set `OPENFLEXURE_MOCK_MODE=true` in `.env` (or check **Enable Mock Simulator** in the Web UI Settings tab, or pass `openflexure-mcp --mock`). `OpenFlexureClient` automatically attaches to an in-memory FastAPI simulator over ASGI without requiring a separate server process.
2. **Standalone HTTP Mock Server**:
   Launch an HTTP server listening on TCP port `5000` for external REST clients:
   ```bash
   openflexure-mock --port 5000
   ```

---

## Running the MCP Server

### Stdio Transport (Default)
Used by MCP hosts such as Claude Desktop, Claude Code, Cursor, Antigravity, and Google ADK:
```bash
openflexure-mcp
```
To run in hardware-free mock mode:
```bash
openflexure-mcp --mock
```

### SSE / Streamable HTTP Transport
Expose the MCP server over HTTP for network clients:
```bash
openflexure-mcp --transport sse --port 8000
# or
openflexure-mcp --transport streamable-http --port 8000
```

### Claude Desktop / Cursor MCP Configuration
Add the server to your `claude_desktop_config.json` (or `.cursor/mcp.json`):
```json
{
  "mcpServers": {
    "openflexure": {
      "command": "/path/to/OpenFlexure-Microscope-Agents/.venv/bin/openflexure-mcp",
      "env": {
        "OPENFLEXURE_BASE_URL": "http://microscope.local:5000",
        "OPENFLEXURE_DEFAULT_CAPTURE_DIR": "/path/to/OpenFlexure-Microscope-Agents/captures"
      }
    }
  }
}
```

---

## MCP Reference

### Tools (22)

| Tool Name | Subsystem | Description |
| :--- | :--- | :--- |
| `move_stage` | Stage | Move stage along X, Y, Z in microsteps (relative or absolute). |
| `zero_stage` | Stage | Reset current stage coordinates to origin `(0, 0, 0)`. |
| `get_stage_position` | Stage | Read live stage coordinates `(x, y, z)` in microsteps. |
| `capture_image` | Camera | Capture full-res image on microscope, auto-download locally to `OPENFLEXURE_DEFAULT_CAPTURE_DIR`, and attach for multimodal vision. |
| `capture_ram_image` | Camera | Take a fast volatile capture held in RAM without writing to SD storage. |
| `get_live_snapshot_info` | Camera | Acquire a live stream JPEG snapshot frame, save locally, and attach for multimodal vision. |
| `control_preview` | Camera | Start or stop the onboard GPU hardware preview display (HDMI). |
| `run_autofocus` | Autofocus | Run standard automated Z-axis autofocus search routine. |
| `run_fast_autofocus` | Autofocus | Run fast down-up-down-up autofocus routine. |
| `measure_sharpness` | Autofocus | Measure real-time focal sharpness metric without moving the stage. |
| `move_by_image_pixels` | Mapping | Translate stage by `(x_pixels, y_pixels)` in camera image coordinates. |
| `get_camera_stage_calibration` | Mapping | Retrieve camera-to-stage calibration matrix and pixel scaling. |
| `run_tile_scan` | Scan | Execute an automated `grid_x × grid_y × grid_z` multi-field tile scan and download all tiles into `<OPENFLEXURE_DEFAULT_CAPTURE_DIR>/<folder_name>/`. |
| `list_captures` | Gallery | List all saved image captures stored on the microscope. |
| `get_capture_details` | Gallery | Retrieve metadata details for a specific capture UUID. |
| `delete_capture` | Gallery | Delete an image capture from microscope storage. |
| `get_microscope_state` | System | Read full instrument state including stage coordinates and camera status. |
| `get_microscope_settings` | System | Read current camera and motor configuration settings. |
| `update_microscope_settings` | System | Update camera exposure, ISO, resolution, or stage parameters. |
| `get_microscope_logs` | System | Fetch the recent system log buffer from the Raspberry Pi. |
| `test_microscope_readiness` | Diagnostics | Run the 6-point hardware readiness self-test (controller, stream, telemetry, `±1000` step motion, sharpness, storage). |
| `inspect_microscope_field` | Medical / Vision | Acquire or load the current microscope field of view with stage coordinates, sharpness evaluation, and multimodal JPEG attachment for histological analysis. |

### Resources (3) & Prompts (3)

| Type | Identifier | Description |
| :--- | :--- | :--- |
| **Resource** | `microscope://state` | JSON representation of real-time instrument state and stage coordinates. |
| **Resource** | `microscope://settings` | JSON representation of active camera and stage settings. |
| **Resource** | `microscope://logs` | Recent system log buffer from the microscope server. |
| **Prompt** | `find_and_capture_sample` | Guided workflow to verify focus, run autofocus if needed, and capture a tagged specimen image. |
| **Prompt** | `grid_scan_area` | Guided workflow to ask for a target folder name, execute a `rows × cols` multi-tile scan, and save tiles locally. |
| **Prompt** | `classify_sample_tissue` | Guided histopathology workflow to inspect the live field of view, describe morphology, identify cellular structures, and propose a tissue classification. |

---

## Python Client & Google ADK Usage

### 1. Async Python Client & Readiness Check
```python
import asyncio
from openflexure_agent.client import OpenFlexureClient, run_microscope_readiness_check


async def main():
    async with OpenFlexureClient(base_url="http://microscope.local:5000") as client:
        # Run 6-point hardware diagnostic self-test
        readiness = await run_microscope_readiness_check(client)
        print(f"Readiness: {readiness['score']} ({readiness['message']})")

        # Move stage, autofocus, and capture image
        await client.stage.move_rel(x=500, y=-250)
        await client.autofocus.fast_autofocus(dz=50)
        capture = await client.camera.capture(filename="sample_01", tags=["brightfield"])
        print("Captured:", capture.output)


asyncio.run(main())
```

### 2. Google ADK with Direct Python Tools
```python
from google.adk.agents.llm_agent import Agent
from openflexure_agent.client import OpenFlexureClient
from openflexure_agent.adk.direct_tools import get_all_direct_tools

client = OpenFlexureClient(base_url="http://microscope.local:5000")
tools = get_all_direct_tools(client=client)

agent = Agent(
    model="gemini-4-hydrogen",
    name="microscope_operator",
    instruction="Operate the OpenFlexure microscope to inspect specimens and find focus.",
    tools=tools,
)
```

### 3. Google ADK with MCP Toolset
```python
from google.adk.agents.llm_agent import Agent
from openflexure_agent.adk.mcp_toolset import create_openflexure_mcp_toolset

toolset = create_openflexure_mcp_toolset(base_url="http://microscope.local:5000")

agent = Agent(
    model="gemini-4-hydrogen",
    name="mcp_operator",
    instruction="Use OpenFlexure MCP tools to manage laboratory microscopy tasks.",
    tools=[toolset],
)
```

### 4. Pre-configured Multi-Agent Hierarchy & Specialist Agents
```python
from openflexure_agent.adk.agent import (
    create_microscope_operator_agent,
    create_medical_assistant_agent,
    create_autonomous_scanner_agent,
)

# Root orchestrator agent (includes medical_assistant and scanner_specialist as sub_agents)
operator = create_microscope_operator_agent(model="gemini-4-hydrogen", use_mcp=False)

# Root orchestrator agent with a local LM Studio model (e.g. MedGemma 1.5 at http://127.0.0.1:1234)
local_operator = create_microscope_operator_agent(model="local/medgemma-1.5-4b-it", use_mcp=False)

# Standalone Medical & Histopathology Assistant (live vision description, structure ID & tissue classification)
medical = create_medical_assistant_agent(model="gemini-4-hydrogen", use_mcp=False)

# Standalone Multi-tile Grid Scanning Specialist
scanner = create_autonomous_scanner_agent(model="gemini-4-hydrogen", use_mcp=False)
```

---

## Project Structure

```text
OpenFlexure-Microscope-Agents/
├── docs/
│   └── openflexure-microscope-api-V2.10.1.yaml  # OpenAPI v2.10.1 specification
├── openflexure_agent/
│   ├── adk/                                     # Google ADK 3-agent team, local LLM adapter, direct tools & McpToolset
│   │   ├── agent.py
│   │   ├── direct_tools.py
│   │   ├── local_llm.py                         # OpenAI/LM Studio BaseLlm adapter & automatic model discovery
│   │   └── mcp_toolset.py
│   ├── client/                                  # Async HTTPX client, Pydantic models & diagnostics
│   │   ├── api_client.py
│   │   ├── autofocus.py
│   │   ├── camera.py
│   │   ├── captures.py
│   │   ├── mapping.py
│   │   ├── models.py
│   │   ├── readiness.py
│   │   ├── scan.py
│   │   ├── stage.py
│   │   ├── storage.py
│   │   ├── system.py
│   │   └── zipbuilder.py
│   ├── mcp/                                     # FastMCP server (22 tools, 3 resources, 3 prompts)
│   │   └── server.py
│   ├── mock/                                    # Hardware-free FastAPI OpenFlexure v2.10.1 simulator
│   │   └── mock_server.py
│   ├── ui/                                      # FastAPI Web UI backend, gallery API, MCP manager & SPA
│   │   ├── app.py
│   │   ├── mcp_manager.py
│   │   ├── static/                              # Frontend JS & Light/Dark + GFM Markdown & Lightbox CSS
│   │   └── templates/                           # Tailwind CSS dashboard template
│   ├── capture_catalog.py                       # Local capture tag persistence (.captures_metadata.json) & safe file serving
│   ├── cli.py                                   # Unified CLI entry points
│   └── config.py                                # Pydantic Settings & .env synchronization
├── tests/                                       # Async pytest suite (client, mock, MCP, ADK, local LLM, Web UI)
├── .env.example
└── pyproject.toml
```

---

## Running the Test Suite

Execute the automated test suite against the built-in mock simulator:
```bash
pytest -v
```

The test suite covers:
- **`tests/test_mock_server.py`**: Simulated OpenFlexure v2.10.1 endpoints (Thing Description, stage, camera stream/captures, RAM capture, autofocus, tile scan).
- **`tests/test_client.py`**: `OpenFlexureClient` stage moves, captures, RAM captures, downloads, deletions, fast autofocus, tile scans, and system state/logs.
- **`tests/test_mcp_server.py`**: MCP tool registration and invocation, `microscope://*` resources, and guided prompts.
- **`tests/test_adk_integration.py`**: Direct ADK tool execution (RAM-only local captures, tile scan subfolder saving, token-safe disk vision callback), `LocalOpenAILlm` agent hierarchy & prompt-based JSON tool parsing, local capture tag catalog & path traversal safety, `ActionStatus` output flexibility, offline vs. operational error handling, and `gemini-4-hydrogen` Vertex AI `global` endpoint resolution.
- **`tests/test_ui_api.py`**: Web UI routes, `.env` persistence (including `LOCAL_LLM_BASE_URL`, `LOCAL_LLM_MODEL`, and `OPENFLEXURE_SAVE_ON_MICROSCOPE`), local LLM model auto-detection (`/api/llm/detect-local`, `/api/llm/local-models`), captured images gallery & tag listing (`/api/captures/local`), full-resolution popup image streaming (`/api/captures/file`), MJPEG stream & snapshot endpoints, MCP manager endpoints, Gemini credential verification, agent chat, and 6-point readiness self-test endpoints.
