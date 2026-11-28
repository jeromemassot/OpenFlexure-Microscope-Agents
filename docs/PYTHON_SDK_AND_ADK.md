# Python Client SDK, Google ADK Agents & Testing

[← Back to Main README](../README.md)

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

## Python SDK & Google ADK Usage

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

### 4. Pre-Configured Multi-Agent Hierarchy & Local LLM Agents
```python
from openflexure_agent.adk.agent import (
    create_microscope_operator_agent,
    create_medical_assistant_agent,
    create_autonomous_scanner_agent,
)

# Root orchestrator agent with cloud Gemini (includes medical_assistant & scanner_specialist sub_agents)
operator = create_microscope_operator_agent(model="gemini-4-hydrogen", use_mcp=False)

# Root orchestrator agent with a local LM Studio model (e.g. MedGemma 1.5 at http://127.0.0.1:1234)
local_operator = create_microscope_operator_agent(model="local/medgemma-1.5-4b-it", use_mcp=False)

# Standalone Medical & Histopathology Assistant
medical = create_medical_assistant_agent(model="gemini-4-hydrogen", use_mcp=False)

# Standalone Multi-Tile Grid Scanning Specialist
scanner = create_autonomous_scanner_agent(model="gemini-4-hydrogen", use_mcp=False)
```

---

## Running the Automated Test Suite

Execute the test suite against the built-in mock simulator:
```bash
pytest -v
```

### Test Coverage Overview
- **`tests/test_mock_server.py`**: Simulated OpenFlexure v2.10.1 endpoints (Thing Description, stage, camera stream/captures, RAM capture, autofocus, tile scan).
- **`tests/test_client.py`**: `OpenFlexureClient` stage moves, captures, RAM captures, tag CRUD (`get_tags`, `add_tags`, `delete_tags`), downloads, deletions, fast autofocus, tile scans, and system state/logs.
- **`tests/test_mcp_server.py`**: MCP tool registration and invocation, `microscope://*` resources, guided prompts, and injection-safe `MCPServerManager` subprocess launch construction.
- **`tests/test_adk_integration.py`**: Direct ADK tool execution (RAM-only local captures, tile-scan subfolder saving, token-safe vision callback & historical image stripping), `LocalOpenAILlm` hierarchy & MedGemma thought-preamble parsing, capture filename traversal & `.env` newline sanitization, `ActionStatus` output flexibility, error discrimination, and Vertex AI `global` endpoint resolution.
- **`tests/test_ui_api.py`**: Web UI routes & SVG favicon, masked API key & localhost CORS enforcement on `/api/env`, local LLM model auto-detection (`/api/llm/detect-local`, `/api/llm/local-models`), captured images gallery & tag listing (`/api/captures/local`), full-resolution popup image streaming (`/api/captures/file`), MJPEG stream & snapshot endpoints, MCP manager endpoints, credential verification, agent chat, and 6-point readiness self-test endpoints.
