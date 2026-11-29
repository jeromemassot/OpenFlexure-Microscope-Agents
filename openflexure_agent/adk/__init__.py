"""Google Agent Development Kit (ADK) integration package."""

from openflexure_agent.adk.agent import (
    SUPPORTED_AGENT_ROLES,
    create_agent_by_role,
    create_autonomous_scanner_agent,
    create_medical_assistant_agent,
    create_microscope_operator_agent,
)
from openflexure_agent.adk.direct_tools import OpenFlexureDirectTools, get_all_direct_tools
from openflexure_agent.adk.local_llm import (
    LocalOpenAILlm,
    detect_local_endpoint_models,
    is_local_model,
    to_local_model_id,
)
from openflexure_agent.adk.mcp_toolset import create_openflexure_mcp_toolset

__all__ = [
    "OpenFlexureDirectTools",
    "get_all_direct_tools",
    "LocalOpenAILlm",
    "detect_local_endpoint_models",
    "is_local_model",
    "to_local_model_id",
    "create_openflexure_mcp_toolset",
    "SUPPORTED_AGENT_ROLES",
    "create_agent_by_role",
    "create_microscope_operator_agent",
    "create_autonomous_scanner_agent",
    "create_medical_assistant_agent",
]
