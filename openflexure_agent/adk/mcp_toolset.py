"""Google ADK McpToolset adapter for OpenFlexure MCP Server."""

import sys
from typing import Optional

from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from google.adk.tools.mcp_tool.mcp_toolset import McpToolset
from mcp import StdioServerParameters

from openflexure_agent.config import Settings, get_settings


def create_openflexure_mcp_toolset(
    base_url: Optional[str] = None,
    mock_mode: Optional[bool] = None,
    settings: Optional[Settings] = None,
) -> McpToolset:
    """Create a configured McpToolset connecting Google ADK to the OpenFlexure MCP Server over stdio.

    Args:
        base_url: Optional microscope HTTP URL override.
        mock_mode: Whether to run in simulated mock mode.
        settings: Application settings.
    """
    cfg = settings or get_settings()
    url = base_url or cfg.base_url
    is_mock = mock_mode if mock_mode is not None else cfg.mock_mode

    env = {
        "OPENFLEXURE_BASE_URL": url,
        "OPENFLEXURE_MOCK_MODE": "true" if is_mock else "false",
        "OPENFLEXURE_DEFAULT_CAPTURE_DIR": cfg.default_capture_dir,
        "OPENFLEXURE_SAVE_ON_MICROSCOPE": "true" if cfg.save_on_microscope else "false",
    }
    if cfg.google_api_key:
        env["GOOGLE_API_KEY"] = cfg.google_api_key

    server_params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "openflexure_agent.mcp.server"],
        env=env,
    )

    return McpToolset(
        connection_params=StdioConnectionParams(
            server_params=server_params,
            timeout=cfg.action_timeout_seconds,
        )
    )
