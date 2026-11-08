# OpenFlexure Microscope Agent & MCP Server

![Python](https://img.shields.io/badge/Python-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Google ADK](https://img.shields.io/badge/Google_ADK-Framework-4285F4?style=for-the-badge&logo=google&logoColor=white)
![Google Gemini](https://img.shields.io/badge/Google_Gemini-2.5_%7C_3.8-8E75C4?style=for-the-badge&logo=googlegemini&logoColor=white)
![Model Context Protocol](https://img.shields.io/badge/MCP-Server-black?style=for-the-badge&logo=anthropic&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Framework-009688?style=for-the-badge&logo=fastapi&logoColor=white)
![Pydantic](https://img.shields.io/badge/Pydantic-v2-E92063?style=for-the-badge&logo=pydantic&logoColor=white)
![HTTPX](https://img.shields.io/badge/HTTPX-Async_Client-11998e?style=for-the-badge)
![Raspberry Pi](https://img.shields.io/badge/Raspberry_Pi-4B-C51A4A?style=for-the-badge&logo=raspberrypi&logoColor=white)
![OpenFlexure](https://img.shields.io/badge/OpenFlexure-API_v2.10.1-006699?style=for-the-badge)
![Pytest](https://img.shields.io/badge/Pytest-Async_Tests-0A9EDC?style=for-the-badge&logo=pytest&logoColor=white)
![Tailwind CSS](https://img.shields.io/badge/Tailwind_CSS-Dark_%26_Light_UI-38B2AC?style=for-the-badge&logo=tailwindcss&logoColor=white)


An agentic hardware control system and **Model Context Protocol (MCP)** server for the [OpenFlexure Microscope](https://openflexure.org/), built according to the **OpenFlexure Microscope HTTP API v2.10.1** specification.

Designed to interface all commands available on an OpenFlexure microscope running on a **Raspberry Pi 4** with **Google Agent Development Kit (ADK)** agents, LLM-based autonomous lab assistants, and external MCP clients (Claude Code, Cursor, Antigravity).

---

## Architecture Overview

```
                                +-----------------------------+
                                |      LLM / AI Agent         |
                                |  (Google ADK / Claude / etc)|
                                +--------------+--------------+
                                               |
                       +-----------------------+-----------------------+
                       |                                               |
                       v                                               v
        [ Option A: Direct ADK Tools ]                  [ Option B: MCP Server ]
       openflexure_agent.adk.direct_tools             openflexure_agent.mcp.server
                       |                                               |
                       +-----------------------+-----------------------+
                                               |
                                               v
                             +-----------------------------------+
                             |     OpenFlexure Python Client     |
                             |   (Async/Sync, Typed, Polling)    |
                             +-----------------+-----------------+
                                               |
                                               v  (HTTP REST API v2.10.1)
                             +-----------------------------------+
                             |   OpenFlexure Server on RPi 4     |
                             |   (or Built-in Mock Simulator)    |
                             |   http://microscope.local:5000    |
                             +-----------------------------------+
```

---

## Features

- **Typed Python Client Library (`openflexure_agent.client`)**:
  - Full asynchronous & synchronous API coverage for OpenFlexure v2.10.1.
  - Subsystems: Stage, Camera, Autofocus, Camera-Stage Mapping, Scanning, Gallery/Captures, Storage, ZipBuilder, and System.
  - Intelligent Action Polling: Transparently handles asynchronous microscope actions (`wait=True`), status checking, and error reporting.
- **Model Context Protocol (MCP) Server (`openflexure_agent.mcp`)**:
  - Modern MCP 2.x server exposing 14+ tools with validation.
  - Resources: `microscope://state`, `microscope://settings`, `microscope://logs`.
  - Prompts: `find_and_capture_sample`, `grid_scan_area`.
  - Supports standard `stdio`, `sse`, and `streamable-http` transports.
- **Google Agent Development Kit (ADK) Integration (`openflexure_agent.adk`)**:
  - Direct Function Tool bindings for `google-adk` agents.
  - `McpToolset` adapter connecting ADK to the OpenFlexure MCP server over stdio.
  - Pre-configured agents: `MicroscopeOperatorAgent` and `AutonomousScannerAgent`.
- **Interactive Web UI Dashboard (`openflexure-ui`)**:
  - Full graphical interface to manage `.env` setup, including Google AI Studio and Google Cloud Vertex AI parameters.
  - Controls for launching and monitoring the MCP server with live status and console logs.
  - Interactive chat console for the Microscope Operator Agent with Gemini model selection (**Gemini 2.5 Flash**, **Gemini 3.8 Flash**).
  - Real-time microscope viewport: stage coordinate readouts (x, y, z), focus sharpness gauge, live camera snapshots, and manual jog buttons.
- **Built-in Mock Simulator (`openflexure_agent.mock`)**:
  - Full FastAPI-based simulation of OpenFlexure API v2.10.1 for development without physical hardware.
  - Simulates 3D stage travel, autofocus sharpness curves, image generation, and capture archiving.

---

## Web UI Application (Quickstart)

Launch the unified dashboard in your web browser:
```bash
openflexure-ui
```
Open **http://127.0.0.1:8080** in your browser.

From the Web UI, you can:
1. **Configure `.env`**: Set microscope URL, toggle Mock Mode, configure Google AI Studio (`GOOGLE_API_KEY`) or Google Cloud Vertex AI (`GOOGLE_GENAI_USE_VERTEXAI`, `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION`, credentials).
2. **Start / Stop the MCP Server**: Run in SSE mode with live log streaming.
3. **Chat with the Agent**: Choose between **Gemini 2.5 Flash** and **Gemini 3.8 Flash**, issue natural language commands, view tool execution traces, and monitor live camera frames.

---

## Installation

### Prerequisites
- Python 3.10+
- (Optional) Raspberry Pi 4 running OpenFlexure Server v2.10.1

### Setup
```bash
# Clone and enter directory
cd "OpenFlexure Agents"

# Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies and package in editable mode
pip install -e .
```

Copy the example configuration:
```bash
cp .env.example .env
```

---

## Connecting to the Raspberry Pi 4

### Direct Connection Setup
When connecting your computer directly to the Raspberry Pi 4 (via Ethernet cable or Wi-Fi):

1. **Physical Connection**: Connect an Ethernet cable between your computer and the Raspberry Pi 4.
2. **Network Discovery**:
   - By default, OpenFlexure advertises via mDNS as `microscope.local`.
   - Test connection:
     ```bash
     ping microscope.local
     ```
   - If using direct static IP or USB gadget ethernet (e.g., `192.168.1.100`), verify using:
     ```bash
     curl http://<rpi-ip>:5000/api/v2/
     ```
3. **Configure Environment**:
   Update `.env` or set `OPENFLEXURE_BASE_URL`:
   ```bash
   export OPENFLEXURE_BASE_URL="http://microscope.local:5000"
   ```

---

## Running the Mock Simulator (Hardware-Free)

If you are developing without a physical microscope connected, start the mock server:
```bash
openflexure-mock --port 5000
```
or run in Python:
```python
from openflexure_agent.mock.mock_server import create_mock_app
import uvicorn

uvicorn.run(create_mock_app(), host="127.0.0.1", port=5000)
```

---

## Running the MCP Server

### Stdio Transport (Default)
Used by MCP hosts such as Claude Code, Cursor, Antigravity, and Google ADK:
```bash
openflexure-mcp
```
To run against the local mock server:
```bash
openflexure-mcp --mock
```

### SSE / HTTP Transport
To expose the MCP server over HTTP for network clients:
```bash
openflexure-mcp --transport sse --port 8000
```

### Claude Desktop / Cursor MCP Configuration
Add the server to your `claude_desktop_config.json`:
```json
{
  "mcpServers": {
    "openflexure": {
      "command": "/path/to/OpenFlexure Agents/.venv/bin/openflexure-mcp",
      "env": {
        "OPENFLEXURE_BASE_URL": "http://microscope.local:5000"
      }
    }
  }
}
```

---

## MCP Tools Reference

| Tool Name | Subsystem | Description |
| :--- | :--- | :--- |
| `move_stage` | Stage | Move stage along X, Y, Z (microsteps, relative or absolute). |
| `zero_stage` | Stage | Reset current stage coordinates to origin (0, 0, 0). |
| `get_stage_position` | Stage | Read live coordinates (x, y, z). |
| `capture_image` | Camera | Take full-res capture, attach tags/annotations, and save to storage. |
| `capture_ram_image` | Camera | Fast volatile capture held in RAM. |
| `get_live_snapshot_info` | Camera | Fetch a live stream JPEG snapshot frame. |
| `control_preview` | Camera | Start/stop onboard GPU hardware preview display. |
| `run_autofocus` | Autofocus | Run standard automated Z focus routine. |
| `run_fast_autofocus` | Autofocus | Run fast down-up-down-up autofocus routine. |
| `measure_sharpness` | Autofocus | Query real-time image sharpness without moving stage. |
| `move_by_image_pixels` | Mapping | Translate stage based on camera pixel coordinates. |
| `get_camera_stage_calibration`| Mapping | Get camera-to-stage coordinate scaling and calibration. |
| `run_tile_scan` | Scan | Execute automated multi-field tile scanning. |
| `list_captures` | Gallery | List all saved images and datasets. |
| `get_capture_details` | Gallery | Get metadata for a specific capture. |
| `delete_capture` | Gallery | Delete a capture from storage. |
| `get_microscope_state` | System | Read complete instrument state. |
| `get_microscope_settings` | System | Read camera and motor settings. |
| `update_microscope_settings` | System | Update exposure, gain, or motor parameters. |
| `get_microscope_logs` | System | Read latest 1MB device log buffer. |

---

## Google Agent Development Kit (ADK) Usage

### 1. Direct Python Tools
Connect direct Python functions to an ADK Agent:
```python
from google.adk.agents.llm_agent import Agent
from openflexure_agent.client import OpenFlexureClient
from openflexure_agent.adk.direct_tools import get_all_direct_tools

client = OpenFlexureClient(base_url="http://microscope.local:5000")
tools = get_all_direct_tools(client=client)

agent = Agent(
    model="gemini-2.0-flash",
    name="microscope_operator",
    instruction="Operate the OpenFlexure microscope to inspect specimens and find focus.",
    tools=tools,
)
```

### 2. Using the MCP Toolset
Connect an ADK Agent via the OpenFlexure MCP Server:
```python
from google.adk.agents.llm_agent import Agent
from openflexure_agent.adk.mcp_toolset import create_openflexure_mcp_toolset

toolset = create_openflexure_mcp_toolset(base_url="http://microscope.local:5000")

agent = Agent(
    model="gemini-2.0-flash",
    name="mcp_operator",
    instruction="Use OpenFlexure MCP tools to manage laboratory microscopy tasks.",
    tools=[toolset],
)
```

### 3. Using the Pre-configured Operator Agent
```python
from openflexure_agent.adk.agent import create_microscope_operator_agent

# Initialize agent with safety guardrails and microscopy instructions
operator = create_microscope_operator_agent(model="gemini-2.0-flash", use_mcp=False)
```

---

## Running the Test Suite

Execute all tests against the mock server:
```bash
pytest -v
```

All 14 tests verify:
- Stage movement, absolute/relative coordinates, zeroing
- Camera capture, RAM capture, JPEG snapshot streaming
- Autofocus, sharpness measurement, grid tile scanning
- MCP tool listing, tool invocation, resources, prompts
- Google ADK direct tools and McpToolset integration
