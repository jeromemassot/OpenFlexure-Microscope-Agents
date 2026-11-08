"""Google Agent Development Kit (ADK) Agents for OpenFlexure Microscope."""

from typing import List, Optional
from google.adk.agents.llm_agent import Agent

from openflexure_agent.adk.direct_tools import get_all_direct_tools
from openflexure_agent.adk.mcp_toolset import create_openflexure_mcp_toolset
from openflexure_agent.client.api_client import OpenFlexureClient
from openflexure_agent.config import Settings, get_settings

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

Operational Rules:
- You are ALWAYS ready to chat and answer questions, even when the physical microscope hardware is not connected.
- Only invoke hardware tools when the user specifically asks you to inspect hardware or perform an action (e.g., move stage, capture image, autofocus).
- Do NOT proactively invoke hardware tools on simple greetings or general conversational questions.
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


def create_microscope_operator_agent(
    model: str = "gemini-2.0-flash",
    use_mcp: bool = False,
    client: Optional[OpenFlexureClient] = None,
    settings: Optional[Settings] = None,
) -> Agent:
    """Create the primary OpenFlexure Microscope Operator Agent using Google ADK.

    Args:
        model: Gemini model identifier (e.g. 'gemini-2.0-flash' or 'gemini-1.5-pro').
        use_mcp: If True, uses the MCP Toolset; if False, uses direct Python API tools.
        client: Optional OpenFlexureClient instance for direct tools.
        settings: Application settings.
    """
    if use_mcp:
        tools = [create_openflexure_mcp_toolset(settings=settings)]
    else:
        tools = get_all_direct_tools(client=client)

    return Agent(
        model=model,
        name="microscope_operator",
        description="Autonomous and interactive operator for OpenFlexure microscope hardware",
        instruction=OPERATOR_INSTRUCTION,
        tools=tools,
    )


def create_autonomous_scanner_agent(
    model: str = "gemini-2.0-flash",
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
        model=model,
        name="scanner_specialist",
        description="Specialized agent for multi-field automated specimen tile scans",
        instruction=SCANNER_INSTRUCTION,
        tools=tools,
    )
