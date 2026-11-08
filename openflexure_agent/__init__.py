"""OpenFlexure Microscope Agentic System.

Provides typed HTTP API client, FastMCP server, and Google ADK agent integration
for controlling OpenFlexure microscope hardware over direct HTTP.
"""

from openflexure_agent.config import Settings, get_settings
from openflexure_agent.client.api_client import OpenFlexureClient

__version__ = "0.1.0"
__all__ = ["Settings", "get_settings", "OpenFlexureClient"]
