# Architecture & Multi-Agent Design

[← Back to Main README](../README.md)

---

## System Architecture Diagram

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
        LocalStore["Local Capture Folder, Tags & Notes Catalog (capture_catalog / .captures_metadata.json)"]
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
    FastAPIUI <-->|"Thumbnails, Tags, Notes & Full-Res Images"| LocalStore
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

## Multi-Agent Hierarchy (`openflexure_agent.adk`)

The system uses **Google Agent Development Kit (ADK)** to coordinate a hierarchical 3-agent team with automatic delegation (`transfer_to_agent`):

1. **`microscope_operator` (OpenFlexure Microscope AI Operator — Root Orchestrator)**
   - Handles 3D stage actuation (`x`, `y`, `z` microsteps & zeroing), standard/fast autofocus, single captures, camera-stage pixel navigation, 6-point hardware readiness diagnostics (`test_microscope_readiness`), general microscopy Q&A, and automatic routing to specialist sub-agents.
2. **`medical_assistant` (OpenFlexure Medical & Histopathology Assistant)**
   - Biomedical and histological vision specialist that inspects the live microscope field of view (`inspect_microscope_field`), describes optical/staining characteristics, identifies cellular and tissue structures, and proposes a structured tissue classification with morphological rationale and differential considerations.
3. **`scanner_specialist` (OpenFlexure Automated Scanning Specialist)**
   - Multi-tile 3D grid scanning specialist (`run_tile_scan`) that prompts the user for a target subfolder name first and saves all acquired tile JPEGs into `<OPENFLEXURE_DEFAULT_CAPTURE_DIR>/<folder_name>/`.

---

## Multimodal Live Vision & Local LLM Adapter

### Token-Safe Live Stream Vision (`_inject_microscope_vision_callback`)
- Loads JPEG bytes directly from `local_path` on disk only for the active step and attaches them as binary `inline_data` (`image/jpeg`) without persisting multi-megabyte base64 strings inside session JSON events.
- Strips `inline_data` from prior turns so previous specimen captures never bleed into subsequent slides or overflow 8K-token local VLM context windows.

### Local OpenAI / LM Studio Adapter (`LocalOpenAILlm`)
- Custom ADK `BaseLlm` implementation (`openflexure_agent/adk/local_llm.py`) enabling all 3 agents to run against local OpenAI-compatible servers (such as **LM Studio** serving **MedGemma 1.5** `medgemma-1.5-4b-it`) with zero cloud credentials.
- Queries `/api/v1/models`, `/api/v0/models`, and `/v1/models` to auto-detect actively loaded models, display names, and vision capabilities.
- Supports multimodal `image_url` payloads, hybrid native OpenAI `tools` + compact JSON prompt-based tool calling for Gemma 3 / MedGemma templates, consecutive same-role message merging for strict Jinja templates, automatic fresh live-stream frame injection on visual prompts, and `<unused95>` internal thought-preamble cleaning.

---

## Core Client & Storage Layer

- **Typed Async Client (`openflexure_agent.client`)**: Covers 9 OpenFlexure HTTP API v2.10.1 subsystems (`stage`, `camera`, `autofocus`, `mapping`, `scan`, `captures`, `storage`, `zipbuilder`, `system`) with automatic `/api/v2/actions/{task_id}` polling, cache-busted live snapshot acquisition, MJPEG stream frame extraction, and 6-point readiness diagnostics.
- **Privacy-First Capture Storage (`openflexure_agent.capture_catalog`)**:
  - When `OPENFLEXURE_SAVE_ON_MICROSCOPE=false` (default), single captures execute in volatile RAM (`POST /api/v2/actions/camera/ram-capture/`) so nothing is written to the microscope SD card, and tile scans immediately delete temporary device captures after local download.
  - Persists capture tags, written user notes (with automatic `#hashtag` tag extraction and per-tag deletion), and annotations locally in `<OPENFLEXURE_DEFAULT_CAPTURE_DIR>/.captures_metadata.json` with path-traversal-safe read/write helpers.

---

## Project Structure

```text
OpenFlexure-Microscope-Agents/
├── .github/
│   └── workflows/
│       └── ci.yml                               # Multi-OS Ruff, doc-link & Pytest CI pipeline
├── docs/
│   ├── ARCHITECTURE.md                          # System architecture, multi-agent & vision design
│   ├── CONFIGURATION.md                         # .env reference, Gemini/Local LLM & RPi setup
│   ├── CONTRIBUTING.md                          # Developer setup, standards & PR workflow
│   ├── MCP_SERVER.md                            # MCP transports, host config & 22-tool catalog
│   ├── PYTHON_SDK_AND_ADK.md                    # CLI, Python client, ADK examples & pytest suite
│   ├── SECURITY.md                              # Vulnerability reporting & lab security policy
│   ├── WEB_UI.md                                # Dashboard console, gallery, notes & lightbox guide
│   └── openflexure-microscope-api-V2.10.1.yaml  # OpenFlexure HTTP API v2.10.1 OpenAPI spec
├── openflexure_agent/
│   ├── adk/                                     # Google ADK 3-agent team, local LLM adapter & tools
│   │   ├── agent.py
│   │   ├── direct_tools.py
│   │   ├── local_llm.py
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
│   ├── ui/                                      # FastAPI Web UI backend, gallery/notes API & SPA
│   │   ├── app.py
│   │   ├── mcp_manager.py
│   │   ├── static/                              # Frontend JS, CSS & SVG favicon
│   │   └── templates/                           # Tailwind CSS dashboard HTML template
│   ├── capture_catalog.py                       # Local capture tag/notes persistence & path-safe serving
│   ├── cli.py                                   # Unified CLI entry points
│   └── config.py                                # Pydantic Settings & .env synchronization
├── public/
│   └── openflexure-agents-banner.jpg            # README architecture overview banner
├── tests/                                       # Async pytest suite (client, mock, MCP, ADK, Web UI)
├── .env.example
├── LICENSE                                      # Dual MIT OR Apache-2.0 license
├── pyproject.toml
└── README.md
```
