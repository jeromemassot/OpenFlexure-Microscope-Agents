# Contributing to OpenFlexure Microscope Agents

[← Back to Main README](../README.md)

Thank you for your interest in contributing to **OpenFlexure Microscope Agent & MCP Server**! Contributions of all kinds—bug fixes, new MCP tools, hardware compatibility improvements, local LLM adapters, UI enhancements, and documentation—are welcome.

---

## Getting Started

### 1. Fork & Clone
```bash
git clone https://github.com/<your-username>/OpenFlexure-Microscope-Agents.git
cd OpenFlexure-Microscope-Agents
```

### 2. Set Up a Virtual Environment
Requires **Python 3.10+**:

```bash
# Linux / macOS
python3 -m venv .venv
source .venv/bin/activate

# Windows (PowerShell)
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Install the package in editable mode with development/testing dependencies:
```bash
pip install -e ".[dev]"
```

### 3. Configure Local Environment (Hardware-Free Mode)
You do **not** need physical OpenFlexure hardware to develop and test features:
```bash
cp .env.example .env
```
Set `OPENFLEXURE_MOCK_MODE=true` in `.env` to route all microscope calls to the built-in FastAPI v2.10.1 simulator. For agent testing without cloud API keys, you can point `LOCAL_LLM_BASE_URL` at a local OpenAI-compatible server (e.g., LM Studio at `http://127.0.0.1:1234`). See [CONFIGURATION.md](./CONFIGURATION.md) for all `.env` options.

---

## Codebase Structure

| Module / Path | Responsibility |
| :--- | :--- |
| `openflexure_agent/client/` | Async `httpx` client & Pydantic v2 models for OpenFlexure HTTP API v2.10.1 (`stage`, `camera`, `autofocus`, `mapping`, `scan`, `captures`, `storage`, `zipbuilder`, `system`, `readiness`). |
| `openflexure_agent/mcp/` | FastMCP server exposing microscope tools, `microscope://*` resources, and guided prompts. |
| `openflexure_agent/adk/` | Google ADK 3-agent hierarchy (`microscope_operator`, `medical_assistant`, `scanner_specialist`), direct tools, `McpToolset`, multimodal vision callback, and `LocalOpenAILlm` adapter. |
| `openflexure_agent/ui/` | FastAPI Web UI backend, MJPEG proxy, capture gallery/lightbox endpoints, MCP subprocess manager, and frontend (`templates/index.html`, `static/app.js`, `static/style.css`). |
| `openflexure_agent/mock/` | In-process and standalone OpenFlexure HTTP API v2.10.1 simulator. |
| `openflexure_agent/capture_catalog.py` | Local capture tag & written-note persistence (`#hashtag` auto-tagging in `.captures_metadata.json`) and path-safe image resolution. |
| `docs/` | Project documentation and OpenFlexure HTTP API v2.10.1 OpenAPI specification. |
| `tests/` | Automated `pytest` + `pytest-asyncio` test suite. |

---

## Development & Quality Guidelines

1. **Typing & Validation**:
   - Use Python 3.10+ type annotations on public functions and methods.
   - Validate external API payloads and configuration fields with **Pydantic v2** models (`openflexure_agent/client/models.py`, `openflexure_agent/config.py`).

2. **Asynchronous I/O**:
   - Use `httpx.AsyncClient` for network calls inside async functions rather than blocking synchronous I/O.

3. **Hardware & Privacy Defaults**:
   - Respect `OPENFLEXURE_SAVE_ON_MICROSCOPE=false` by default: single captures should not leave files on the microscope SD card or expose device storage paths unless explicitly enabled by the user.
   - Ensure tools fail gracefully (`hardware_offline` vs. operational `error`) when physical microscope hardware is disconnected.

4. **Security**:
   - Never log or commit API keys, tokens, or `.env` files.
   - Validate and sanitize user- or LLM-supplied file/folder names (`safe_capture_dest_path`, `resolve_safe_capture_file`) to prevent path traversal.
   - Escape dynamic strings rendered into HTML in `app.js` (`escapeHtml()` / `DOMPurify.sanitize()`).

5. **Linting & Testing**:
   - Run static analysis and the test suite locally before submitting a pull request (matching the GitHub Actions CI pipeline in `.github/workflows/ci.yml`):
     ```bash
     ruff check openflexure_agent tests
     pytest -v
     ```
   - Add deterministic unit/integration tests in `tests/` using the built-in `create_mock_app()` ASGI simulator—tests should pass offline without physical hardware or billed external API calls.

---

## Submitting a Pull Request

1. Create a feature or fix branch from `main` (e.g., `feat/new-tool` or `fix/stage-timeout`).
2. Keep commits focused and use clear commit messages (e.g., `feat: ...`, `fix: ...`, `docs: ...`, `test: ...`).
3. Update relevant guides in `docs/`, `README.md`, and `.env.example` if your change introduces new configuration variables, CLI flags, or MCP/ADK tools.
4. Confirm `pytest -v` passes cleanly and open a Pull Request describing what changed and why.

---

## License

By contributing to this repository, you agree that your contributions will be dual-licensed under both the **MIT License** and the **Apache License, Version 2.0**, as stated in [LICENSE](../LICENSE).
