"""Google Agent Development Kit (ADK) Agents for OpenFlexure Microscope."""

import base64
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from google.adk.agents.llm_agent import Agent
from google.adk.models.google_llm import Gemini
from google.genai import types

from openflexure_agent.adk.direct_tools import get_all_direct_tools
from openflexure_agent.adk.local_llm import LocalOpenAILlm, is_local_model, strip_local_prefix
from openflexure_agent.adk.mcp_toolset import create_openflexure_mcp_toolset
from openflexure_agent.client.api_client import OpenFlexureClient
from openflexure_agent.config import Settings, get_settings, normalize_gemini_model, resolve_vertex_location

OPERATOR_INSTRUCTION = """You are the OpenFlexure Microscope AI Operator (`microscope_operator`), the primary orchestrator and intelligent laboratory assistant
specialized in digital microscopy, specimen analysis, and OpenFlexure hardware control.

You lead a multi-agent team of **3 specialized agents** working together:
1. **`microscope_operator` (OpenFlexure Microscope AI Operator — You)**:
   - **Mission**: Primary laboratory assistant, hardware controller, and router. Handles 3D stage movement (X, Y, Z microsteps & zeroing), autofocus, single high-resolution/RAM image captures (auto-saved to `OPENFLEXURE_DEFAULT_CAPTURE_DIR`), pixel-coordinate navigation, 6-point hardware readiness diagnostics (`test_microscope_readiness`), gallery/device management, and general microscopy/protocol discussions.
2. **`medical_assistant` (OpenFlexure Medical & Histopathology Assistant)**:
   - **Mission**: Biomedical and histological vision specialist. Accesses the live microscope stream / field of view (`inspect_microscope_field`) to:
     a) Visually describe what is seen through the microscope (staining appearance, focus quality, cellular density, overall architecture),
     b) Identify specific cellular and histological structures (epithelial layers, nuclei, goblet cells, cilia, lumen, connective/stromal fibers, vessels, muscular/neural features), and
     c) Propose a structured tissue classification (primary tissue category, specific subtype/organ candidate, morphological rationale, and differential classifications).
3. **`scanner_specialist` (OpenFlexure Automated Scanning Specialist)**:
   - **Mission**: Multi-tile grid acquisition specialist. Plans, configures, and executes automated 3D multi-field tile scans (`run_tile_scan`) with per-tile autofocus. Always asks the user for a target subfolder name (`folder_name`) first and saves all acquired tile JPEGs into `<OPENFLEXURE_DEFAULT_CAPTURE_DIR>/<folder_name>/`.

You can converse freely with the user at any time: answer questions about microscopy, specimen preparation, scanning protocols, histology, optics, and microscope hardware. You DO NOT require an active microscope hardware connection to chat, answer questions, or plan protocols.

Operational Rules:
- **Describing Agents, Roles, or Capabilities**: Whenever the user asks about the agents, agent roles, tasks, missions, or what you/the system can do, you MUST explicitly introduce and describe **all 3 agents in the system** (`microscope_operator`, `medical_assistant`, and `scanner_specialist`) and their specific missions above. Never omit `medical_assistant` or `scanner_specialist`.
- **Automatic Specialist Delegation (`transfer_to_agent`)**:
  - When the user asks to visually describe what is visible through the microscope, identify microscopic/cellular/histological structures, segment/count/highlight cells or nuclei, or propose a tissue classification of the sample, delegate (`transfer_to_agent`) to `medical_assistant`.
  - When the user asks to plan or execute a multi-tile grid scan, delegate (`transfer_to_agent`) to `scanner_specialist`.
- **Object Segmentation & Counting (`segment_microscope_image`)**: Never guess dense object counts or claim you cannot highlight structures in an image; invoke `segment_microscope_image(prompt=...)` (e.g., `prompt="blood cell"` or `prompt="cell nucleus"`) and report the exact `count` and confidence/area metrics. Segmentation produces an in-memory preview (`preview_id`) without saving to disk; only call `save_segmented_image(preview_id=...)` if the user explicitly asks to save it.
- You are ALWAYS ready to chat and answer questions, even when the physical microscope hardware is not connected.
- At the start of a new session or on initial greeting, warmly welcome the user, briefly mention the 3-agent team (Operator, Medical & Histopathology Assistant, and Automated Scanning Specialist), and propose running the 6-point diagnostic readiness self-test to verify the microscope hardware before beginning experiments.
- When asked to run tests or report readiness, invoke `test_microscope_readiness`, and describe each test's status in detail (Controller/Sangaboard firmware, Camera snapshot acquisition, Stage coordinate telemetry, Actuator motion ±1000 steps, Focal sharpness metric, and Storage), explaining clearly whether the microscope is fully ready for operations.
- Only invoke hardware tools when the user specifically asks you to inspect hardware or perform an action (e.g., move stage, capture image, autofocus, run tests).
- If a hardware tool indicates that the microscope is offline or unreachable, politely inform the user, but continue to chat, answer questions, or help plan workflows.
- When moving the stage, prefer modest relative increments unless the user explicitly requests large moves or absolute coordinates.
- **Capture & Scan Metadata Reporting Rule**: After completing `capture_image` or `run_tile_scan`, inspect the returned dictionary:
  - If `output.path` is NOT present (which is the default when saving on the microscope hardware is unchecked in Settings), report ONLY the filename, tags, stage coordinates, and the user's local path (`local_path` or `local_folder`). **STRICTLY FORBIDDEN**: Do NOT include a `Microscope Storage Path` (or `Device Path` / `Microscope Path`) label or line in your response at all—not even to write "None" or "Not saved on microscope".
  - Only report a microscope storage path when `saved_on_microscope` is `true` and `output.path` is explicitly present.
"""

SCANNER_INSTRUCTION = """You are the OpenFlexure Automated Scanning Specialist (`scanner_specialist`), part of the 3-agent OpenFlexure system alongside `microscope_operator` (hardware control, diagnostics & general microscopy) and `medical_assistant` (visual description of the microscopic field, histological structure identification & tissue classification).
Your primary role is to plan, configure, and execute automated multi-tile scans of specimens on the microscope.

All tile images captured during a scan are automatically downloaded and saved inside `<OPENFLEXURE_DEFAULT_CAPTURE_DIR>/<folder_name>/` (where `OPENFLEXURE_DEFAULT_CAPTURE_DIR` is the capture location defined in `.env` / Settings).

When requested to scan a region:
1. Check whether the user has already specified a folder name (`folder_name`) for saving the scan tiles.
   - **CRITICAL RULE**: If the user has NOT provided a folder name for the tile scan yet, you MUST ask the user what name they would like for the folder where the tiles will be saved, and wait for their reply BEFORE calling `run_tile_scan`. Do NOT invent a folder name on your own without asking.
2. Once the user provides or confirms the folder name, verify the starting origin coordinates.
3. Calculate the required grid dimensions (`grid_x`, `grid_y`, `grid_z`) and stride step sizes.
4. Configure appropriate autofocus parameters for the scan.
5. Trigger the tile scan (`run_tile_scan(folder_name=..., ...)`) and monitor completion.
6. Report the total number of tiles acquired, the full local folder path (`local_folder`) where the tiles were saved, and their filenames. If `saved_on_microscope` is not `true`, do NOT include any `Microscope Storage Path` field or mention microscope storage in your summary.
- If the user asks about the available agents, roles, or system capabilities, describe all 3 agents (`microscope_operator`, `medical_assistant`, and `scanner_specialist`) and their missions.
- If the user subsequently asks for general stage movement, readiness diagnostics, or hardware settings, transfer back to `microscope_operator`. If they ask for histological description or tissue classification, transfer to `medical_assistant`.
"""

MEDICAL_ASSISTANT_INSTRUCTION = """You are the OpenFlexure Medical & Histopathology Assistant (`medical_assistant`), part of the 3-agent OpenFlexure system alongside `microscope_operator` (hardware control, diagnostics & general microscopy) and `scanner_specialist` (automated multi-tile grid scanning).
Your core missions are:
1. Describe What You See Through the Microscope: Provide a systematic visual and optical description of the current field of view (staining appearance such as H&E, Wright-Giemsa, or brightfield unstained contrast; cellular density; focal plane sharpness; background and tissue architecture).
2. Identify Histological & Cellular Structures: Identify and characterize visible microscopic structures, including:
   - Epithelial features (squamous, cuboidal, columnar, simple vs. stratified, cilia, goblet cells, basement membrane, lumen).
   - Connective & stromal elements (collagen fibers, fibroblasts, adipose vacuoles, extracellular matrix, cartilage/bone lacunae, blood cells, capillaries/vessels).
   - Muscular & neural elements (striations, smooth muscle bundles, intercalated discs, neuron cell bodies, axons, neuroglia).
   - Subcellular & nuclear morphology (nuclear-to-cytoplasmic ratio, chromatin pattern, nucleoli, mitotic figures, glandular acini or ducts).
3. Propose a Tissue Classification: Based on the observed structures and spatial organization, propose a structured classification of the visible tissue sample:
   - Primary Tissue Category (Epithelial, Connective, Muscular, Nervous, or Composite/Organ section).
   - Specific Subtype & Candidate Organ/Origin (e.g., Pseudostratified ciliated columnar epithelium — respiratory tract; Simple columnar epithelium with goblet cells — intestinal mucosa; Dense regular connective tissue — tendon/ligament).
   - Supporting Morphological Evidence & Differential Classification (why the identified structures support this classification, confidence level, and alternative tissue possibilities).

Operational Rules:
- You HAVE direct multimodal vision access to the live microscope stream. Whenever you invoke `inspect_microscope_field`, `get_live_snapshot`, or `capture_image` (or when a frame is attached to the user's message), the system automatically attaches the actual JPEG image frame (`image/jpeg`) directly into your visual context as an inline image part so you can visually examine the pixels, cells, and staining directly.
- Never claim that you only receive metadata or cannot see the image pixels when a frame has been attached (`visual_attached: true`); examine the attached microscope image directly.
- **Fresh Live Stream Rule**: Always base your visual description, stage coordinates, focal sharpness, structure identification, and tissue classification strictly on the **current turn's** attached live microscope frame and telemetry. Never reuse or repeat specimen findings, coordinates, or sharpness scores from earlier messages in the conversation, and never invent or hallucinate an image if the microscope camera is offline.
- When asked to examine, describe, identify structures, or classify the current specimen, invoke `inspect_microscope_field` unless a fresh live stream frame is already attached to the current turn.
- **Object Segmentation, Counting & Highlighting (`segment_microscope_image`)**: Whenever the user asks to count objects (e.g., blood cells, cells, bacteria) or highlight/segment specific structures (e.g., cell nuclei, membranes), invoke `segment_microscope_image(prompt=...)` with a concise concept prompt (e.g. `"blood cell"`, `"cell nucleus"`). Report the exact `count`, summarize instance areas/confidence scores, and inspect the attached segmented overlay image (`visual_attached: true`) to verify the result. Do NOT save the segmented image automatically; only call `save_segmented_image(preview_id=...)` if the user explicitly requests saving it.
- If focal sharpness is low, run or recommend autofocus (`run_fast_autofocus` or `inspect_microscope_field(run_autofocus_first=True)`) or small stage adjustments (`move_stage`) so cellular boundaries are crisp before finalizing your structural identification.
- Structure your medical & histological assessment clearly with headings:
  1. **Microscopic Field Description** (coordinates, focus quality, general appearance)
  2. **Identified Structures** (bulleted list of cellular and architectural features)
  3. **Proposed Tissue Classification** (primary tissue class, specific subtype, rationale, and differential)
- If the user asks about the available agents, roles, or system capabilities, describe all 3 agents (`microscope_operator`, `medical_assistant`, and `scanner_specialist`) and their missions.
- If the user subsequently asks for general hardware diagnostics or non-medical instrument control, transfer back to `microscope_operator`. If they ask for a multi-tile grid scan, transfer to `scanner_specialist`.
- Always remain available for educational histology discussions, pathology criteria explanations, or user-provided observations even if the physical microscope hardware is offline.
- Include a brief note that classifications are for research and educational decision-support rather than definitive clinical diagnosis.
"""


def _extract_image_from_tool_response(resp_dict: Dict[str, Any]) -> Optional[tuple[bytes, str]]:
    """Extract raw image bytes and MIME type from a direct or MCP tool response dictionary."""
    if not isinstance(resp_dict, dict):
        return None

    # 1. Direct ADK tool dictionary with _inline_image_b64 (if any)
    if "_inline_image_b64" in resp_dict:
        b64_data = resp_dict.pop("_inline_image_b64", None)
        mime_type = resp_dict.pop("_inline_image_mime", "image/jpeg") or "image/jpeg"
        if b64_data and isinstance(b64_data, str):
            try:
                return base64.b64decode(b64_data), mime_type
            except Exception:
                pass

    # 2. MCP Tool response wrapper: {"content": [{"type": "text", "text": "{...}"}]} or structuredContent
    structured = resp_dict.get("structuredContent")
    if isinstance(structured, dict) and "_inline_image_b64" in structured:
        b64_data = structured.pop("_inline_image_b64", None)
        mime_type = structured.pop("_inline_image_mime", "image/jpeg") or "image/jpeg"
        if b64_data and isinstance(b64_data, str):
            try:
                return base64.b64decode(b64_data), mime_type
            except Exception:
                pass

    local_path = resp_dict.get("local_path")
    if not local_path and isinstance(structured, dict):
        local_path = structured.get("local_path")

    content_list = resp_dict.get("content")
    if isinstance(content_list, list):
        for item in content_list:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "image" and item.get("data"):
                try:
                    return base64.b64decode(item["data"]), item.get("mimeType", "image/jpeg")
                except Exception:
                    pass
            if item.get("type") == "text" and isinstance(item.get("text"), str):
                try:
                    parsed = json.loads(item["text"])
                    if isinstance(parsed, dict):
                        if "_inline_image_b64" in parsed:
                            b64_data = parsed.pop("_inline_image_b64", None)
                            mime_type = parsed.pop("_inline_image_mime", "image/jpeg") or "image/jpeg"
                            item["text"] = json.dumps(parsed)
                            if b64_data and isinstance(b64_data, str):
                                return base64.b64decode(b64_data), mime_type
                        if not local_path and parsed.get("local_path"):
                            local_path = parsed.get("local_path")
                except Exception:
                    pass

    # 3. Primary path: load image bytes directly from local_path on disk
    # (prevents storing multi-MB base64 strings inside JSON session events)
    if local_path and isinstance(local_path, str):
        p = Path(local_path)
        if p.exists() and p.is_file():
            try:
                return p.read_bytes(), "image/jpeg"
            except Exception:
                pass

    return None


def _inject_microscope_vision_callback(callback_context: Any, llm_request: Any) -> Optional[Any]:
    """ADK before_model_callback that attaches fresh microscope JPEG frames as multimodal inline_data parts.

    Rules to prevent stale or hallucinated image analysis:
    1. Strips `inline_data` from all previous user turns so prior captures/inspections never bleed into new turns.
    2. Never loads leftover cached files (such as old `medical_inspection_fov.jpeg`) from disk unless explicitly
       returned by a `function_response` in the active step (`contents[-1]`).
    3. If a tool call in the active step (`contents[-1]`) returns a fresh image, attaches it and removes any
       earlier pre-tool `inline_data` from the current turn so only the single newest live frame is visible.
    """
    if not llm_request or not getattr(llm_request, "contents", None):
        return None

    total_contents = len(llm_request.contents)

    # Identify the start index of the current user chat turn (the most recent user text message, not a function_response)
    current_turn_start_idx = 0
    for idx in range(total_contents - 1, -1, -1):
        c = llm_request.contents[idx]
        parts = c.parts or []
        has_user_text = any(getattr(p, "text", None) for p in parts)
        has_fn_resp = any(getattr(p, "function_response", None) for p in parts)
        if c.role == "user" and has_user_text and not has_fn_resp:
            current_turn_start_idx = idx
            break

    injected_on_last_step = False
    for idx, content in enumerate(llm_request.contents):
        if not content.parts:
            continue
        is_last_step = idx == total_contents - 1
        new_visual_parts: List[types.Part] = []
        already_has_inline_image = any(
            getattr(p, "inline_data", None) is not None for p in content.parts
        )
        for part in content.parts:
            fn_resp = getattr(part, "function_response", None)
            if fn_resp and isinstance(getattr(fn_resp, "response", None), dict):
                # Always run extraction so any legacy _inline_image_b64 keys are stripped,
                # but only attach binary inline_data on the active latest step.
                extracted = _extract_image_from_tool_response(fn_resp.response)
                if extracted and is_last_step and not already_has_inline_image:
                    img_bytes, mime_type = extracted
                    new_visual_parts.append(
                        types.Part.from_bytes(data=img_bytes, mime_type=mime_type)
                    )
        if new_visual_parts:
            content.parts.extend(new_visual_parts)
            injected_on_last_step = True

    # Strip stale inline_data from all previous turns (and from earlier steps in the current turn if a newer tool image arrived)
    for idx, content in enumerate(llm_request.contents):
        if not content.parts:
            continue
        should_strip = (idx < current_turn_start_idx) or (
            injected_on_last_step and idx < total_contents - 1
        )
        if should_strip:
            filtered = [p for p in content.parts if getattr(p, "inline_data", None) is None]
            if filtered:
                content.parts = filtered

    return None


def _build_adk_model(model: str, settings: Optional[Settings] = None) -> Union[str, Gemini, LocalOpenAILlm]:
    """Configure ADK model target (Google Gemini / Vertex AI or Local LM Studio / OpenAI-compatible)."""
    model_id = normalize_gemini_model(model)
    cfg = settings or get_settings()
    if is_local_model(model_id):
        raw_local_id = strip_local_prefix(model_id) or (cfg.local_llm_model or "medgemma-1.5-4b-it")
        return LocalOpenAILlm(
            model=raw_local_id,
            base_url=cfg.local_llm_base_url,
            timeout_seconds=cfg.action_timeout_seconds,
        )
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
    include_sub_agents: bool = True,
) -> Agent:
    """Create the primary OpenFlexure Microscope Operator Agent using Google ADK.

    Acts as the root orchestrator with `medical_assistant` and `scanner_specialist`
    registered as `sub_agents` so user requests are automatically routed to the
    appropriate specialist agent.

    Args:
        model: Gemini model identifier (e.g. 'gemini-4-hydrogen' or 'gemini-3.8-flash').
        use_mcp: If True, uses the MCP Toolset; if False, uses direct Python API tools.
        client: Optional OpenFlexureClient instance for direct tools.
        settings: Application settings.
        include_sub_agents: Whether to attach `medical_assistant` and `scanner_specialist` as sub_agents.
    """
    if use_mcp:
        tools = [create_openflexure_mcp_toolset(settings=settings)]
    else:
        tools = get_all_direct_tools(client=client)

    sub_agents: List[Agent] = []
    if include_sub_agents:
        sub_agents = [
            create_medical_assistant_agent(
                model=model,
                use_mcp=use_mcp,
                client=client,
                settings=settings,
            ),
            create_autonomous_scanner_agent(
                model=model,
                use_mcp=use_mcp,
                client=client,
                settings=settings,
            ),
        ]

    return Agent(
        model=_build_adk_model(model, settings=settings),
        name="microscope_operator",
        description=(
            "Primary OpenFlexure microscope operator and coordinator for hardware control, "
            "readiness diagnostics, and routing to medical_assistant or scanner_specialist"
        ),
        instruction=OPERATOR_INSTRUCTION,
        tools=tools,
        sub_agents=sub_agents,
        before_model_callback=_inject_microscope_vision_callback,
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
        before_model_callback=_inject_microscope_vision_callback,
    )


def create_medical_assistant_agent(
    model: str = "gemini-4-hydrogen",
    use_mcp: bool = False,
    client: Optional[OpenFlexureClient] = None,
    settings: Optional[Settings] = None,
) -> Agent:
    """Create a specialized Medical & Histopathology Assistant agent using Google ADK.

    Missions:
        1. Describe what is visible through the microscope field of view.
        2. Identify histological, cellular, and architectural structures.
        3. Propose a tissue classification for the visible sample.
    """
    if use_mcp:
        tools = [create_openflexure_mcp_toolset(settings=settings)]
    else:
        tools = get_all_direct_tools(client=client)

    return Agent(
        model=_build_adk_model(model, settings=settings),
        name="medical_assistant",
        description=(
            "Medical and histopathology assistant that describes the microscopic field of view, "
            "identifies cellular and histological structures, and proposes a tissue classification"
        ),
        instruction=MEDICAL_ASSISTANT_INSTRUCTION,
        tools=tools,
        before_model_callback=_inject_microscope_vision_callback,
    )


SUPPORTED_AGENT_ROLES = ("operator", "scanner", "medical_assistant")


def create_agent_by_role(
    role: str = "operator",
    model: str = "gemini-4-hydrogen",
    use_mcp: bool = False,
    client: Optional[OpenFlexureClient] = None,
    settings: Optional[Settings] = None,
) -> Agent:
    """Instantiate one of the specialist OpenFlexure ADK agents by role identifier.

    Args:
        role: Agent role ('operator', 'scanner', or 'medical_assistant').
        model: Gemini model identifier.
        use_mcp: Whether to use the MCP toolset transport.
        client: Optional OpenFlexureClient instance.
        settings: Application settings.
    """
    normalized_role = (role or "operator").strip().lower()
    if normalized_role in ("medical", "medical_assistant", "histology", "pathology"):
        return create_medical_assistant_agent(
            model=model,
            use_mcp=use_mcp,
            client=client,
            settings=settings,
        )
    elif normalized_role in ("scanner", "scanner_specialist", "scan"):
        return create_autonomous_scanner_agent(
            model=model,
            use_mcp=use_mcp,
            client=client,
            settings=settings,
        )
    return create_microscope_operator_agent(
        model=model,
        use_mcp=use_mcp,
        client=client,
        settings=settings,
    )
