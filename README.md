# OpenFlexure Microscope Agent & MCP Server

[![CI](https://img.shields.io/github/actions/workflow/status/jeromemassot/OpenFlexure-Microscope-Agents/ci.yml?branch=main&style=for-the-badge&logo=githubactions&logoColor=white&label=CI)](https://github.com/jeromemassot/OpenFlexure-Microscope-Agents/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Google ADK](https://img.shields.io/badge/Google_ADK-Framework-4285F4?style=for-the-badge&logo=google&logoColor=white)
![Google Gemini](https://img.shields.io/badge/Google_Gemini-4_Hydrogen_%7C_3.8-8E75C4?style=for-the-badge&logo=googlegemini&logoColor=white)
![Local LLM](https://img.shields.io/badge/LM_Studio_%7C_Local_LLM-MedGemma_1.5_%7C_OpenAI-10B981?style=for-the-badge)
![Model Context Protocol](https://img.shields.io/badge/MCP-Server-black?style=for-the-badge&logo=anthropic&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Framework-009688?style=for-the-badge&logo=fastapi&logoColor=white)
![Pydantic](https://img.shields.io/badge/Pydantic-v2-E92063?style=for-the-badge&logo=pydantic&logoColor=white)
![Raspberry Pi](https://img.shields.io/badge/Raspberry_Pi-4B-C51A4A?style=for-the-badge&logo=raspberrypi&logoColor=white)
![OpenFlexure](https://img.shields.io/badge/OpenFlexure-API_v2.10.1-006699?style=for-the-badge)
![License](https://img.shields.io/badge/License-MIT_OR_Apache--2.0-blue?style=for-the-badge)

![OpenFlexure Microscope Agent & MCP Server Overview](public/openflexure-agents-banner.jpg)

An agentic hardware control system, interactive web dashboard, and **Model Context Protocol (MCP)** server for the [OpenFlexure Microscope](https://openflexure.org/), built against the **OpenFlexure Microscope HTTP API v2.10.1** specification.

Connects an OpenFlexure microscope on a **Raspberry Pi 4** (or the built-in hardware-free simulator) with **Google Agent Development Kit (ADK)** agents powered by either **Google Gemini** (`gemini-4-hydrogen`, `gemini-3.8-flash`) or **local OpenAI-compatible / LM Studio servers** (such as **MedGemma 1.5**), browser-based laboratory workflows, and external MCP clients (Claude Desktop, Claude Code, Cursor, Antigravity).

---

## Highlights

- **Hierarchical 3-Agent ADK Team (`openflexure_agent.adk`)**: Automatic specialist delegation across **`microscope_operator`** (3D stage control, autofocus, captures & 6-point readiness diagnostics), **`medical_assistant`** (live stream histological inspection, cellular structure ID & tissue classification), and **`scanner_specialist`** (multi-tile grid scanning into dedicated local subfolders).
- **Cloud Gemini & Local LLM Support**: Run agents on **Google AI Studio**, **Google Cloud Vertex AI (`global`)**, or **local OpenAI-compatible / LM Studio endpoints** (`http://127.0.0.1:1234`, e.g., `medgemma-1.5-4b-it`) with automatic served-model detection and zero cloud credentials required in local mode.
- **Interactive Web Console (`openflexure-ui`)**: Live MJPEG/Snapshot camera viewport, compact manual X/Y/Z jog & autofocus pad, GFM Markdown chat with collapsible tool traces, **Captured Images** thumbnail browser (single-click selection, **Write Notes** with automatic `#hashtag` tagging & tag deletion, `#tag` filter bar, and double-click full-resolution Lightbox popup), MCP process manager, and masked `.env` setup.
- **FastMCP Server (`openflexure-mcp`)**: Exposes **22 tools**, **3 resources** (`microscope://state`, `microscope://settings`, `microscope://logs`), and **3 guided prompts** over `stdio`, `sse`, and `streamable-http`.
- **Typed Async Client & Privacy-First Capture Storage**: Full OpenFlexure v2.10.1 async SDK across 9 subsystems; defaults to volatile RAM capture (`OPENFLEXURE_SAVE_ON_MICROSCOPE=false`) so captures are saved only in your local folder alongside `.captures_metadata.json` tag and written-note records, plus an in-process **Mock Simulator** for hardware-free development.

---

## Enrichments (`enriched` Branch)

This branch adds **open-vocabulary object segmentation** powered by **Meta SAM 3 (`facebook/sam3`)** so users and AI agents can count dense objects (e.g., `"blood cell"`) and highlight subcellular structures (e.g., `"cell nucleus"`):

- **SAM 3 Vision Engine (`openflexure_agent.vision`)**:
  - **Promptable Concept Segmentation**: Accepts natural-language prompts (`overlay`, `contours`, or `masks` highlight modes) and returns exact instance counts, confidence scores, bounding boxes, pixel areas, and centroids.
  - **Auto-Tiled Dense Inference**: Automatically switches to a 3×3 overlapping tile grid with giant-cluster filtering and IoU/containment deduplication when a crowded microscopy FOV would otherwise collapse into a single mask.
  - **In-Memory Previews & Deferred Save**: Segmented overlays are cached in memory (`GET /api/vision/preview/{preview_id}`) and displayed immediately in the chat UI without writing to disk. Images are only persisted to `OPENFLEXURE_DEFAULT_CAPTURE_DIR` (automatically tagged `segmentation` + the prompt) when you click **Save to Captures** (`POST /api/vision/save`) or ask the agent to save (`save_segmented_image`).
- **Dual-Surface Integration**:
  - **ADK & MCP Tools**: Exposes `segment_microscope_image` and `save_segmented_image` to both `microscope_operator` / `medical_assistant` and external MCP clients.
  - **Web UI Controls**: Adds a **Segment FOV** bar under the Live Camera Stream, **Segment** buttons in the Capture Notes and Lightbox views, and inline segmented previews with one-click **Save to Captures** inside the chat stream.
- **Vision Dependencies & Configuration**:
  - Install optional vision packages with `pip install -e ".[vision]"` (on Windows with an NVIDIA GPU, pass `--extra-index-url https://download.pytorch.org/whl/cu128` to install CUDA-enabled PyTorch).
  - Configure `SEGMENTATION_MODEL_ID`, `SEGMENTATION_DEVICE` (`auto`, `cuda`, `cpu`), `SEGMENTATION_THRESHOLD`, `SEGMENTATION_MASK_THRESHOLD`, and `HF_TOKEN` in `.env`.

---

## Quickstart

### 1. Install
Requires **Python 3.10+**:

```bash
git clone https://github.com/jeromemassot/OpenFlexure-Microscope-Agents.git
cd OpenFlexure-Microscope-Agents

python3 -m venv .venv
source .venv/bin/activate   # Windows PowerShell: .\.venv\Scripts\Activate.ps1

pip install -e ".[dev]"
cp .env.example .env
```

### 2. Launch the Web UI Dashboard
```bash
openflexure-ui
```
Open **http://127.0.0.1:8080** in your browser to configure hardware or **Mock Mode**, verify **Gemini** or auto-detect **Local LLM / LM Studio** models, run the 6-point readiness check, and chat with the microscopy team.

### 3. CLI Commands at a Glance
```bash
openflexure-ui    [--host 127.0.0.1] [--port 8080] [--no-reload]
openflexure-mcp   [--base-url URL] [--mock] [--transport stdio|sse|streamable-http] [--port 8000]
openflexure-mock  [--host 127.0.0.1] [--port 5000]
openflexure-agent [--role operator|scanner|medical_assistant] [--mcp] [--model MODEL] [--local-url URL]
```

### 4. Run Tests
```bash
pytest -v
```

---

## Documentation

Detailed guides and technical references are organized in the [`docs/`](./docs/) directory:

| Document | Contents |
| :--- | :--- |
| **[Architecture & Multi-Agent Design](docs/ARCHITECTURE.md)** | System Mermaid diagram, 3-agent ADK hierarchy, token-safe live stream vision, `LocalOpenAILlm` design, and repository layout. |
| **[Configuration, Models & Hardware Setup](docs/CONFIGURATION.md)** | Full `.env` variable reference, Gemini / Vertex AI `global` routing, LM Studio / MedGemma 1.5 setup, Raspberry Pi 4 connection, and Mock Simulator modes. |
| **[Web UI & Captured Images Gallery](docs/WEB_UI.md)** | Operator chat console, live MJPEG viewport, manual jog controls, readiness check, Captured Images browser, **Write Notes** (`#hashtag` auto-tagging & tag management), full-res Lightbox popup, and MCP manager. |
| **[MCP Server & Tool Reference](docs/MCP_SERVER.md)** | `stdio` / `sse` / `streamable-http` usage, Claude Desktop & Cursor JSON config, all 22 MCP tools, 3 resources, and 3 prompts. |
| **[Python SDK, Google ADK & Testing](docs/PYTHON_SDK_AND_ADK.md)** | CLI flags, async `OpenFlexureClient` examples, Google ADK Direct Tools & `McpToolset` code snippets, and `pytest` coverage details. |
| **[OpenFlexure API v2.10.1 Spec](docs/openflexure-microscope-api-V2.10.1.yaml)** | Official OpenAPI 3 specification for OpenFlexure Microscope Server v2.10.1. |
| **[Contributing Guide](docs/CONTRIBUTING.md)** | Local development workflow, coding/security standards, testing guidelines, and pull request checklist. |
| **[Security Policy](docs/SECURITY.md)** | Supported versions, private vulnerability reporting, credential handling, and laboratory hardware safety guidelines. |

---

## License

Dual-licensed under either the **MIT License** or the **Apache License, Version 2.0**, at your option — see [LICENSE](./LICENSE) for full terms.
