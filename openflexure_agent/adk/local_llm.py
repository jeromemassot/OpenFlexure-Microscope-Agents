"""Local OpenAI-compatible / LM Studio LLM integration and automatic model discovery for Google ADK."""

from __future__ import annotations

import base64
import json
import logging
import re
import uuid
from typing import Any, AsyncGenerator, Dict, List, Optional, Tuple

import httpx
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from pydantic import Field

try:
    from google.adk.models._capabilities import LlmCapabilities
except ImportError:  # pragma: no cover - fallback for older google-adk on Python 3.10
    from dataclasses import dataclass

    @dataclass(frozen=True)
    class LlmCapabilities:  # type: ignore[no-redef]
        """Fallback stub for older google-adk versions without _capabilities."""

        output_schema_and_tools: bool = False

logger = logging.getLogger(__name__)

LOCAL_MODEL_PREFIX = "local/"


def is_local_model(model: Optional[str]) -> bool:
    """Return True if the model identifier targets a local OpenAI-compatible endpoint."""
    if not model:
        return False
    m = model.strip()
    if m.startswith(LOCAL_MODEL_PREFIX):
        return True
    if m.startswith("gemini-"):
        return False
    return True


def strip_local_prefix(model: str) -> str:
    """Strip the 'local/' prefix to obtain the raw model ID expected by LM Studio / OpenAI API."""
    m = (model or "").strip()
    if m.startswith(LOCAL_MODEL_PREFIX):
        return m[len(LOCAL_MODEL_PREFIX) :]
    return m


def to_local_model_id(raw_model_id: str) -> str:
    """Format a raw local model ID with the 'local/' prefix."""
    clean = strip_local_prefix(raw_model_id)
    return f"{LOCAL_MODEL_PREFIX}{clean}" if clean else ""


def normalize_local_endpoint_urls(base_url: str) -> Tuple[str, str]:
    """Normalize user-supplied endpoint URL into (root_url, v1_url).

    Accepts forms like 'http://127.0.0.1:1234', 'http://127.0.0.1:1234/', or 'http://127.0.0.1:1234/v1'.
    """
    raw = (base_url or "http://127.0.0.1:1234").strip().rstrip("/")
    if raw.endswith("/v1"):
        root_url = raw[:-3]
        v1_url = raw
    else:
        root_url = raw
        v1_url = f"{raw}/v1"
    return root_url, v1_url


async def detect_local_endpoint_models(
    base_url: str = "http://127.0.0.1:1234",
    timeout: float = 5.0,
) -> Dict[str, Any]:
    """Query LM Studio / OpenAI-compatible server to auto-detect loaded and available models.

    Checks:
      1. `/api/v1/models` (LM Studio rich metadata with `display_name`, `loaded_instances`, `capabilities`)
      2. `/api/v0/models` (LM Studio metadata with `state == "loaded"`)
      3. `/v1/models` (Standard OpenAI-compatible model list)
    """
    root_url, v1_url = normalize_local_endpoint_urls(base_url)
    models_by_id: Dict[str, Dict[str, Any]] = {}

    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            # 1. Try LM Studio /api/v1/models for display names & loaded_instances
            try:
                r_v1_meta = await client.get(f"{root_url}/api/v1/models")
                if r_v1_meta.status_code == 200:
                    data = r_v1_meta.json()
                    for item in data.get("models", []):
                        if not isinstance(item, dict):
                            continue
                        mtype = str(item.get("type") or "").lower()
                        key = item.get("key") or item.get("id")
                        if not key or "embed" in mtype or "embed" in str(key).lower():
                            continue
                        loaded_instances = item.get("loaded_instances") or []
                        is_loaded = len(loaded_instances) > 0
                        instance_id = (
                            loaded_instances[0].get("id")
                            if (is_loaded and isinstance(loaded_instances[0], dict) and loaded_instances[0].get("id"))
                            else key
                        )
                        caps = item.get("capabilities") or {}
                        vision = bool(caps.get("vision")) if isinstance(caps, dict) else False
                        tool_use = bool(caps.get("trained_for_tool_use")) if isinstance(caps, dict) else False
                        models_by_id[instance_id] = {
                            "id": instance_id,
                            "select_value": to_local_model_id(instance_id),
                            "display_name": item.get("display_name") or instance_id,
                            "architecture": item.get("architecture") or "",
                            "loaded": is_loaded,
                            "vision": vision,
                            "tool_use": tool_use,
                        }
            except Exception:
                pass

            # 2. Try LM Studio /api/v0/models for state == "loaded" and vlm type
            try:
                r_v0 = await client.get(f"{root_url}/api/v0/models")
                if r_v0.status_code == 200:
                    data = r_v0.json()
                    for item in data.get("data", []):
                        if not isinstance(item, dict):
                            continue
                        mid = item.get("id")
                        mtype = str(item.get("type") or "").lower()
                        if not mid or mtype == "embeddings" or "embed" in str(mid).lower():
                            continue
                        is_loaded = str(item.get("state") or "").lower() == "loaded"
                        caps_list = item.get("capabilities") or []
                        has_tool_use = "tool_use" in caps_list if isinstance(caps_list, list) else False
                        is_vlm = mtype == "vlm"
                        existing = models_by_id.get(mid, {})
                        models_by_id[mid] = {
                            "id": mid,
                            "select_value": to_local_model_id(mid),
                            "display_name": existing.get("display_name") or mid,
                            "architecture": item.get("arch") or existing.get("architecture") or "",
                            "loaded": is_loaded or existing.get("loaded", False),
                            "vision": is_vlm or existing.get("vision", False),
                            "tool_use": has_tool_use or existing.get("tool_use", False),
                        }
            except Exception:
                pass

            # 3. Standard OpenAI-compatible GET /v1/models
            r_oai = await client.get(f"{v1_url}/models")
            r_oai.raise_for_status()
            oai_data = r_oai.json()
            for item in oai_data.get("data", []):
                if not isinstance(item, dict):
                    continue
                mid = item.get("id")
                if not mid or "embed" in str(mid).lower():
                    continue
                if mid not in models_by_id:
                    models_by_id[mid] = {
                        "id": mid,
                        "select_value": to_local_model_id(mid),
                        "display_name": mid,
                        "architecture": "",
                        "loaded": False,
                        "vision": "vl" in mid.lower() or "gemma" in mid.lower() or "vision" in mid.lower(),
                        "tool_use": "gemma" not in mid.lower(),
                    }

        # Sort so loaded models come first, preserving discovery order otherwise
        models_list = sorted(
            models_by_id.values(),
            key=lambda m: (0 if m.get("loaded") else 1),
        )
        active_model = models_list[0] if models_list else None

        return {
            "online": True,
            "base_url": root_url,
            "v1_url": v1_url,
            "active_model": active_model,
            "models": models_list,
            "message": (
                f"Connected to {root_url} — Active model: {active_model['display_name']} ({active_model['id']})"
                if active_model
                else f"Connected to {root_url}, but no chat/vision LLM models were listed."
            ),
        }
    except Exception as e:
        return {
            "online": False,
            "base_url": root_url,
            "v1_url": v1_url,
            "active_model": None,
            "models": [],
            "error": str(e),
            "message": f"Cannot reach local endpoint at {root_url}: {str(e)}",
        }


def _clean_thought_preamble(text: str) -> str:
    """Strip raw Gemma 3 / MedGemma 1.5 `<unused94>thought...<unused95>` or leading `thought\\n` traces."""
    if not text:
        return text

    # 1. Handle explicit special tokens if present
    cleaned = re.sub(r"<unused94>thought[\s\S]*?<unused95>\s*", "", text)
    cleaned = re.sub(r"<think>[\s\S]*?</think>\s*", "", cleaned)

    # 2. In llama.cpp / LM Studio GGUF decoding of MedGemma 1.5, <unused94> decodes to 'thought\n'
    # and <unused95> is stripped right before the user-facing Markdown response
    # (e.g. '...smear preparation.### 1. Microscopic Field Description' or '...coordinates.The current...').
    if cleaned.startswith("thought\n") or cleaned.startswith("thought "):
        candidate: Optional[str] = None

        # 2a. Look for the FIRST stripped <unused95> zero-space seam after a word ending in sentence punctuation,
        # followed immediately by a Markdown heading ('### '), bold block ('**Title'), or capitalized sentence ('The ').
        # Avoids single-asterisk italic closings like 'diagnosis.*' and abbreviations like 'e.g.'.
        seam_match = re.search(
            r"[a-z0-9]{2,}[)\"']?[.!?][)\"']?(?=#{1,6}\s+\S|\*\*[A-Z0-9]|[A-Z][a-z]|[A-Z]\s)",
            cleaned,
        )
        if seam_match:
            candidate = cleaned[seam_match.end() :].strip()

        # 2b. If <unused95> followed a newline right before a Markdown heading (e.g. '\n### 1. ...')
        if not candidate:
            md_heading_match = re.search(r"\n(#{1,6}\s+\S[\s\S]*)$", cleaned)
            if md_heading_match:
                candidate = md_heading_match.group(1).strip()

        # 2c. If MedGemma concluded its thought with a 'Confidence Score: ...' line followed by a newline
        if not candidate:
            conf_match = re.search(r"Confidence Score:[^\n]*\n+([\s\S]+)$", cleaned)
            if conf_match:
                candidate = conf_match.group(1).strip()

        # 2d. Fenced JSON block (when model only emitted thought + JSON)
        if not candidate:
            fence_idx = cleaned.find("```")
            if fence_idx != -1:
                candidate = cleaned[fence_idx:].strip()

        # Safety guard: never return a tiny punctuation artifact (such as '*') if real text existed
        if candidate and len(re.sub(r"\W+", "", candidate)) >= 3:
            return candidate

        # Fallback: strip only the leading 'thought' marker line so the response is never lost
        return re.sub(r"^thought[ \t]*\r?\n?", "", cleaned, count=1).strip()

    return cleaned.strip()


def _extract_json_tool_call(
    text: str,
    valid_tool_names: set[str],
) -> Optional[Tuple[str, Dict[str, Any]]]:
    """Extract `{"name": ..., "parameters": ...}` from model text output."""
    if not text or not valid_tool_names:
        return None

    candidates: List[str] = []
    for match in re.finditer(r"```(?:json|tool_code)?\s*([\s\S]*?)\s*```", text):
        candidates.append(match.group(1).strip())

    # Also scan for raw JSON objects in the text
    decoder = json.JSONDecoder()
    pos = 0
    while pos < len(text):
        brace = text.find("{", pos)
        if brace == -1:
            break
        try:
            _, end_offset = decoder.raw_decode(text[brace:])
            candidates.append(text[brace : brace + end_offset])
            pos = brace + end_offset
        except json.JSONDecodeError:
            pos = brace + 1

    for cand in reversed(candidates):
        try:
            obj = json.loads(cand)
            if not isinstance(obj, dict):
                continue
            fn_name = obj.get("name") or obj.get("function") or obj.get("tool")
            params = obj.get("parameters")
            if params is None:
                params = obj.get("arguments")
            if params is None:
                params = obj.get("args")
            if params is None:
                params = {}
            if isinstance(params, str):
                try:
                    params = json.loads(params)
                except Exception:
                    params = {}
            if isinstance(fn_name, str) and fn_name in valid_tool_names and isinstance(params, dict):
                return fn_name, params
        except Exception:
            continue

    return None


def _build_compact_tool_catalog(llm_request: LlmRequest) -> Tuple[List[Dict[str, Any]], str]:
    """Build both OpenAI `tools` list and a compact prompt-based JSON tool catalog."""
    openai_tools: List[Dict[str, Any]] = []
    compact_specs: List[Dict[str, Any]] = []

    if not llm_request.config or not llm_request.config.tools:
        return openai_tools, ""

    for tool_item in llm_request.config.tools:
        if not isinstance(tool_item, types.Tool) or not tool_item.function_declarations:
            continue
        for decl in tool_item.function_declarations:
            name = decl.name
            desc = (decl.description or "").strip().split("\n")[0][:200]
            schema_dict: Dict[str, Any] = {"type": "object", "properties": {}}
            if decl.parameters_json_schema and isinstance(decl.parameters_json_schema, dict):
                schema_dict = decl.parameters_json_schema
            elif decl.parameters:
                raw_schema = decl.parameters.model_dump(exclude_none=True, mode="json")
                schema_dict = _normalize_json_schema_types(raw_schema)

            openai_tools.append({
                "type": "function",
                "function": {
                    "name": name,
                    "description": desc,
                    "parameters": schema_dict,
                },
            })

            # Compact parameter summary for prompt-based tool calling (keeps token usage small for 8K context windows)
            props = schema_dict.get("properties") or {}
            req_fields = set(schema_dict.get("required") or [])
            compact_params = {}
            for pname, pinfo in props.items():
                ptype = pinfo.get("type", "any") if isinstance(pinfo, dict) else "any"
                suffix = " (required)" if pname in req_fields else ""
                compact_params[pname] = f"{ptype}{suffix}"

            compact_specs.append({
                "name": name,
                "description": desc,
                "parameters": compact_params,
            })

    if not compact_specs:
        return openai_tools, ""

    prompt_instruction = (
        "\n\n## Available Functions (Tools)\n"
        "You can call the following functions when needed:\n"
        f"{json.dumps(compact_specs, ensure_ascii=False)}\n\n"
        "TOOL CALLING FORMAT:\n"
        "- ONLY when you need to invoke a function/tool, respond with ONLY a JSON object in this exact format:\n"
        '```json\n{"name": "<function_name>", "parameters": {<arg_name>: <value>}}\n```\n'
        "- Do NOT output a JSON tool call when answering general questions, describing what you already see in an attached image, or after a tool has already returned the needed result.\n"
        "- Provide your final user-facing answer directly in clear Markdown without any internal 'thought' preamble."
    )
    return openai_tools, prompt_instruction


def _normalize_json_schema_types(schema: Any) -> Any:
    """Convert uppercase Gemini Schema types (e.g. 'STRING', 'INTEGER', 'OBJECT') to lowercase JSON Schema types."""
    if isinstance(schema, dict):
        out = {}
        for k, v in schema.items():
            if k == "type" and isinstance(v, str):
                out[k] = v.lower()
            else:
                out[k] = _normalize_json_schema_types(v)
        return out
    if isinstance(schema, list):
        return [_normalize_json_schema_types(x) for x in schema]
    return schema


def _merge_consecutive_roles(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Merge adjacent same-role user/assistant messages so strict Jinja templates (e.g. Gemma 3) never fail."""
    if not messages:
        return messages

    def _to_parts(content: Any) -> List[Dict[str, Any]]:
        if isinstance(content, list):
            return list(content)
        if isinstance(content, str) and content:
            return [{"type": "text", "text": content}]
        return []

    merged: List[Dict[str, Any]] = []
    for msg in messages:
        role = msg.get("role")
        if (
            merged
            and role in ("user", "assistant")
            and merged[-1].get("role") == role
            and "tool_calls" not in msg
            and "tool_calls" not in merged[-1]
        ):
            prev_content = merged[-1].get("content", "")
            curr_content = msg.get("content", "")
            if isinstance(prev_content, str) and isinstance(curr_content, str):
                merged[-1]["content"] = f"{prev_content}\n\n{curr_content}".strip()
            else:
                merged[-1]["content"] = _to_parts(prev_content) + _to_parts(curr_content)
        else:
            merged.append(dict(msg))

    # Ensure first non-system message is 'user'
    first_non_sys_idx = 1 if (merged and merged[0].get("role") == "system") else 0
    if len(merged) > first_non_sys_idx and merged[first_non_sys_idx].get("role") == "assistant":
        merged.insert(first_non_sys_idx, {"role": "user", "content": "Continue."})

    return merged


class LocalOpenAILlm(BaseLlm):
    """Google ADK BaseLlm implementation for LM Studio and OpenAI-compatible local endpoints."""

    model: str
    base_url: str = Field(default="http://127.0.0.1:1234")
    timeout_seconds: float = Field(default=120.0)

    @property
    def capabilities(self) -> LlmCapabilities:
        return LlmCapabilities(output_schema_and_tools=False)

    def _uses_prompt_based_tools(self) -> bool:
        """Gemma 3 / MedGemma models do not support native OpenAI `tools` in GGUF templates and use JSON prompt tool calls."""
        raw_id = strip_local_prefix(self.model).lower()
        return "gemma" in raw_id

    def _build_openai_messages(
        self,
        llm_request: LlmRequest,
        use_prompt_tools: bool,
        tool_prompt_suffix: str,
    ) -> List[Dict[str, Any]]:
        messages: List[Dict[str, Any]] = []

        sys_inst = ""
        if llm_request.config and isinstance(llm_request.config.system_instruction, str):
            sys_inst = llm_request.config.system_instruction.strip()

        vision_guard = (
            "\n\nCRITICAL LIVE VISION RULE:\n"
            "- When an image is attached in the current message, examine ONLY that newly attached live microscope image "
            "and use ONLY the current stage coordinates and sharpness provided with it.\n"
            "- Completely ignore any specimen descriptions, classifications, or coordinates from earlier turns in the conversation.\n"
            "- If NO image is attached and the microscope stream is reported offline, NEVER invent or hallucinate microscopic structures."
        )

        if use_prompt_tools and tool_prompt_suffix:
            sys_inst = f"{sys_inst}\n{tool_prompt_suffix}{vision_guard}".strip()
        elif sys_inst:
            sys_inst = f"{sys_inst}{vision_guard}\n\nProvide your answer directly in clear Markdown without raw internal 'thought' preambles."

        if sys_inst:
            messages.append({"role": "system", "content": sys_inst})

        # Identify the single most recent content entry containing inline_data so older frames are never sent
        contents_list = list(llm_request.contents or [])
        latest_image_idx = -1
        for idx, c in enumerate(contents_list):
            if any(p.inline_data and p.inline_data.data for p in (c.parts or [])):
                latest_image_idx = idx

        for idx, content in enumerate(contents_list):
            role = "assistant" if content.role == "model" else "user"
            parts = content.parts or []
            if not parts:
                continue

            # Check for function calls or function responses
            fn_calls = [p.function_call for p in parts if p.function_call]
            fn_resps = [p.function_response for p in parts if p.function_response]
            inline_blobs = (
                [p.inline_data for p in parts if p.inline_data and p.inline_data.data]
                if idx == latest_image_idx
                else []
            )
            text_segments = [p.text for p in parts if p.text]

            if fn_calls:
                if use_prompt_tools:
                    call_texts = [
                        json.dumps({"name": fc.name, "parameters": dict(fc.args or {})}, ensure_ascii=False)
                        for fc in fn_calls
                    ]
                    messages.append({"role": "assistant", "content": "\n".join(call_texts)})
                else:
                    oai_tool_calls = []
                    for fc in fn_calls:
                        call_id = fc.id or f"call_{uuid.uuid4().hex[:10]}"
                        oai_tool_calls.append({
                            "id": call_id,
                            "type": "function",
                            "function": {
                                "name": fc.name,
                                "arguments": json.dumps(dict(fc.args or {}), ensure_ascii=False),
                            },
                        })
                    messages.append({
                        "role": "assistant",
                        "content": "\n".join(text_segments) if text_segments else "",
                        "tool_calls": oai_tool_calls,
                    })
                continue

            if fn_resps:
                if use_prompt_tools:
                    resp_lines = []
                    for fr in fn_resps:
                        resp_json = json.dumps(fr.response or {}, ensure_ascii=False, default=str)
                        resp_lines.append(
                            f"Result of tool `{fr.name}`:\n{resp_json}\n"
                            "Now use this tool result (and any attached image) to respond to the user in clear Markdown."
                        )
                    if inline_blobs:
                        content_items: List[Dict[str, Any]] = [{"type": "text", "text": "\n\n".join(resp_lines)}]
                        for blob in inline_blobs:
                            b64 = base64.b64encode(blob.data).decode("ascii")
                            mime = blob.mime_type or "image/jpeg"
                            content_items.append({
                                "type": "image_url",
                                "image_url": {"url": f"data:{mime};base64,{b64}"},
                            })
                        messages.append({"role": "user", "content": content_items})
                    else:
                        messages.append({"role": "user", "content": "\n\n".join(resp_lines)})
                else:
                    for fr in fn_resps:
                        messages.append({
                            "role": "tool",
                            "tool_call_id": fr.id or fr.name,
                            "content": json.dumps(fr.response or {}, ensure_ascii=False, default=str),
                        })
                    if inline_blobs:
                        img_items: List[Dict[str, Any]] = [
                            {"type": "text", "text": "Attached live microscope frame from tool execution:"}
                        ]
                        for blob in inline_blobs:
                            b64 = base64.b64encode(blob.data).decode("ascii")
                            mime = blob.mime_type or "image/jpeg"
                            img_items.append({
                                "type": "image_url",
                                "image_url": {"url": f"data:{mime};base64,{b64}"},
                            })
                        messages.append({"role": "user", "content": img_items})
                continue

            # Standard user or assistant content (with optional multimodal images)
            combined_text = "\n".join(text_segments).strip()
            if inline_blobs and role == "user":
                mm_items: List[Dict[str, Any]] = []
                if combined_text:
                    mm_items.append({"type": "text", "text": combined_text})
                for blob in inline_blobs:
                    b64 = base64.b64encode(blob.data).decode("ascii")
                    mime = blob.mime_type or "image/jpeg"
                    mm_items.append({
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime};base64,{b64}"},
                    })
                messages.append({"role": "user", "content": mm_items})
            elif combined_text:
                messages.append({"role": role, "content": combined_text})

        return _merge_consecutive_roles(messages)

    async def generate_content_async(
        self,
        llm_request: LlmRequest,
        stream: bool = False,
    ) -> AsyncGenerator[LlmResponse, None]:
        """Execute chat completion against the local LM Studio / OpenAI-compatible server."""
        self._maybe_append_user_content(llm_request)
        raw_model_id = strip_local_prefix(llm_request.model or self.model)
        _, v1_url = normalize_local_endpoint_urls(self.base_url)

        openai_tools, tool_prompt_suffix = _build_compact_tool_catalog(llm_request)
        valid_tool_names = set(llm_request.tools_dict.keys())
        use_prompt_tools = self._uses_prompt_based_tools()

        messages = self._build_openai_messages(
            llm_request=llm_request,
            use_prompt_tools=use_prompt_tools,
            tool_prompt_suffix=tool_prompt_suffix,
        )

        payload: Dict[str, Any] = {
            "model": raw_model_id,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": 3072,
        }
        if openai_tools and not use_prompt_tools:
            payload["tools"] = openai_tools

        async with httpx.AsyncClient(timeout=self.timeout_seconds, follow_redirects=True) as client:
            resp = await client.post(f"{v1_url}/chat/completions", json=payload)
            if resp.status_code == 400 and "tools" in payload:
                # Fallback if model template rejects native `tools` parameter
                fallback_messages = self._build_openai_messages(
                    llm_request=llm_request,
                    use_prompt_tools=True,
                    tool_prompt_suffix=tool_prompt_suffix,
                )
                payload.pop("tools", None)
                payload["messages"] = fallback_messages
                resp = await client.post(f"{v1_url}/chat/completions", json=payload)

            resp.raise_for_status()
            data = resp.json()

        choices = data.get("choices") or []
        if not choices:
            yield LlmResponse(
                content=types.Content(role="model", parts=[types.Part.from_text(text="")]),
                finish_reason=types.FinishReason.STOP,
                model_version=raw_model_id,
            )
            return

        msg = choices[0].get("message") or {}
        raw_content = msg.get("content") or ""
        native_tool_calls = msg.get("tool_calls") or []

        response_parts: List[types.Part] = []

        # 1. Native OpenAI tool_calls
        if native_tool_calls:
            for tc in native_tool_calls:
                fn = tc.get("function") or {}
                fn_name = fn.get("name")
                raw_args = fn.get("arguments") or "{}"
                try:
                    parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                except Exception:
                    parsed_args = {}
                if fn_name:
                    fc = types.FunctionCall(
                        id=tc.get("id") or f"call_{uuid.uuid4().hex[:10]}",
                        name=fn_name,
                        args=parsed_args,
                    )
                    response_parts.append(types.Part(function_call=fc))
        else:
            # 2. Check for prompt-based JSON function call
            extracted_call = _extract_json_tool_call(raw_content, valid_tool_names)
            if extracted_call:
                fn_name, fn_args = extracted_call
                fc = types.FunctionCall(
                    id=f"call_{uuid.uuid4().hex[:10]}",
                    name=fn_name,
                    args=fn_args,
                )
                response_parts.append(types.Part(function_call=fc))
            else:
                cleaned_text = _clean_thought_preamble(raw_content)
                response_parts.append(types.Part.from_text(text=cleaned_text or raw_content))

        usage = data.get("usage") or {}
        usage_meta = types.GenerateContentResponseUsageMetadata(
            prompt_token_count=usage.get("prompt_tokens"),
            candidates_token_count=usage.get("completion_tokens"),
            total_token_count=usage.get("total_tokens"),
        )

        yield LlmResponse(
            content=types.Content(role="model", parts=response_parts),
            finish_reason=types.FinishReason.STOP,
            usage_metadata=usage_meta,
            model_version=data.get("model") or raw_model_id,
        )
