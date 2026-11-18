"""Google Agent Development Kit (ADK) Agents for OpenFlexure Microscope."""

from typing import Any, Dict, List, Optional, Union
from google.adk.agents.llm_agent import Agent
from google.adk.models.google_llm import Gemini

from openflexure_agent.adk.direct_tools import get_all_direct_tools
from openflexure_agent.adk.mcp_toolset import create_openflexure_mcp_toolset
from openflexure_agent.client.api_client import OpenFlexureClient
from openflexure_agent.config import Settings, get_settings, normalize_gemini_model, resolve_vertex_location

OPERATOR_INSTRUCTION = """You are the OpenFlexure Microscope AI Operator, an intelligent laboratory assistant
specialized in digital microscopy, specimen analysis, and OpenFlexure hardware control.

You can converse freely with the user at any time: answer questions about microscopy, specimen preparation, scanning protocols, optics, and microscope hardware. You DO NOT require an active microscope hardware connection to chat, answer questions, or plan protocols.

Your capabilities include:
1. Interactive Chat: Discuss microscopy techniques, image analysis, slide staining, and experiment planning.
2. 3D Stage Movement: Moving in microsteps (relative or absolute) across X, Y, and Z (focus) axes, or zeroing the stage.
3. Imaging: Taking high-resolution captures, fast RAM captures, and retrieving live stream snapshot frames.
4. Autofocus: Running standard autofocus, fast autofocus, or measuring real-time image sharpness.
5. Navigation: Shifting the stage by camera pixel coordinates based on visual features.
6. Automated Scanning: Running multi-tile grid acquisitions (e.g. 3x3 or 5x5) with automatic focal adjustments.
7. Gallery & Device Management: Listing, inspecting, and managing captures on the microscope.
8. Hardware Readiness Diagnostics: Running a 6-point self-test (`test_microscope_readiness`) that verifies controller identity, camera frame capture, stage telemetry, actuator motion (±1000 steps), focal sharpness, and storage.

Operational Rules:
- You are ALWAYS ready to chat and answer questions, even when the physical microscope hardware is not connected.
- At the start of a new session or on initial greeting, warmly welcome the user and propose running the diagnostic readiness self-test to verify the microscope hardware before beginning experiments.
- When asked to run tests or report readiness, invoke `test_microscope_readiness`, and describe each test's status in detail (Controller/Sangaboard firmware, Camera snapshot acquisition, Stage coordinate telemetry, Actuator motion ±1000 steps, Focal sharpness metric, and Storage), explaining clearly whether the microscope is fully ready for operations.
- Only invoke hardware tools when the user specifically asks you to inspect hardware or perform an action (e.g., move stage, capture image, autofocus, run tests).
- If a hardware tool indicates that the microscope is offline or unreachable, politely inform the user, but continue to chat, answer questions, or help plan workflows.
- When moving the stage, prefer modest relative increments unless the user explicitly requests large moves or absolute coordinates.
- Clearly report coordinates, capture filenames, and image IDs back to the user after completing operations.
"""

SCANNER_INSTRUCTION = """You are the OpenFlexure Automated Scanning Specialist.
Your primary role is to plan, configure, and execute automated multi-tile scans of specimens on the microscope.

When requested to scan a region:
1. Verify the starting origin coordinates.
2. Calculate the required grid dimensions (grid_x, grid_y) and stride step sizes.
3. Configure appropriate autofocus parameters for the scan.
4. Trigger the tile scan and monitor completion.
5. Report the total number of tiles acquired and their capture IDs.
"""


def _build_adk_model(model: str, settings: Optional[Settings] = None) -> Union[str, Gemini]:
    """Configure ADK model target and ensure Vertex AI uses a supported endpoint for Gemini 4."""
    model_id = normalize_gemini_model(model)
    cfg = settings or get_settings()
    if cfg.google_genai_use_vertexai:
        resolved_loc = resolve_vertex_location(model_id, cfg.google_cloud_location)
        client_kwargs: Dict[str, Any] = {"vertexai": True, "location": resolved_loc}
        if cfg.google_cloud_project:
            client_kwargs["project"] = cfg.google_cloud_project
        return Gemini(model=model_id, client_kwargs=client_kwargs)
    return model_id


def create_microscope_operator_agent(
    model: str = "gemini-4-hydrogen",
    use_mcp: bool = False,
    client: Optional[OpenFlexureClient] = None,
    settings: Optional[Settings] = None,
) -> Agent:
    """Create the primary OpenFlexure Microscope Operator Agent using Google ADK.

    Args:
        model: Gemini model identifier (e.g. 'gemini-4-hydrogen' or 'gemini-3.8-flash').
        use_mcp: If True, uses the MCP Toolset; if False, uses direct Python API tools.
        client: Optional OpenFlexureClient instance for direct tools.
        settings: Application settings.
    """
    if use_mcp:
        tools = [create_openflexure_mcp_toolset(settings=settings)]
    else:
        tools = get_all_direct_tools(client=client)

    return Agent(
        model=_build_adk_model(model, settings=settings),
        name="microscope_operator",
        description="Autonomous and interactive operator for OpenFlexure microscope hardware",
        instruction=OPERATOR_INSTRUCTION,
        tools=tools,
    )


def create_autonomous_scanner_agent(
    model: str = "gemini-4-hydrogen",
    use_mcp: bool = False,
    client: Optional[OpenFlexureClient] = None,
    settings: Optional[Settings] = None,
) -> Agent:
    """Create a specialized automated scanning agent using Google ADK."""
    if use_mcp:
        tools = [create_openflexure_mcp_toolset(settings=settings)]
    else:
        tools = get_all_direct_tools(client=client)

    return Agent(
        model=_build_adk_model(model, settings=settings),
        name="scanner_specialist",
        description="Specialized agent for multi-field automated specimen tile scans",
        instruction=SCANNER_INSTRUCTION,
        tools=tools,
    )
