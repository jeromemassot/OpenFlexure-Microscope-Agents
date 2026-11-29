# Configuration, Models & Hardware Setup

[← Back to Main README](../README.md)

---

## Environment Variables Reference (`.env`)

Copy `.env.example` to `.env` at the repository root (or configure directly in the Web UI **Settings & `.env` Setup** tab):

| Variable | Default | Description |
| :--- | :--- | :--- |
| `OPENFLEXURE_BASE_URL` | `http://microscope.local:5000` | Base URL of the OpenFlexure HTTP server on Raspberry Pi 4. |
| `OPENFLEXURE_MOCK_MODE` | `false` | Route client requests to the in-process simulated microscope (`true`/`false`). |
| `OPENFLEXURE_DEFAULT_CAPTURE_DIR` | `captures` | Local directory where captured full-resolution images, scan tiles, and `.captures_metadata.json` tag & written-note records are saved. |
| `OPENFLEXURE_SAVE_ON_MICROSCOPE` | `false` | Whether to also save captured images on the local microscope hardware (`true`/`false`). When `false` (default), single captures use volatile RAM capture (`POST /api/v2/actions/camera/ram-capture/`) so nothing is written to the microscope SD card (and no `'Microscope Storage Path'` is reported), while tile scans mark captures `temporary=True` and delete them from the microscope immediately after local download. |
| `OPENFLEXURE_TIMEOUT_SECONDS` | `10.0` | Timeout (seconds) for standard HTTP requests. |
| `OPENFLEXURE_ACTION_TIMEOUT_SECONDS` | `120.0` | Maximum polling timeout (seconds) for long-running hardware actions (moves, scans). |
| `OPENFLEXURE_ACTION_POLL_INTERVAL_SECONDS` | `0.25` | Polling interval (seconds) while waiting on pending microscope actions. |
| `GOOGLE_API_KEY` | *(unset)* | Google AI Studio API key (also synced to `GEMINI_API_KEY` at runtime; not required when using a `local/...` model). |
| `GOOGLE_GENAI_USE_VERTEXAI` | `false` | Use Google Cloud Vertex AI instead of AI Studio (`true`/`false`). |
| `GOOGLE_CLOUD_PROJECT` | *(unset)* | Google Cloud Project ID when `GOOGLE_GENAI_USE_VERTEXAI=true`. |
| `GOOGLE_CLOUD_LOCATION` | `global` | Google Cloud location for Vertex AI endpoints (`global`, `us`, or `eu` for Gemini 4 Hydrogen). |
| `GOOGLE_APPLICATION_CREDENTIALS` | *(unset)* | Optional path to a GCP Service Account JSON key (omit if using ADC). |
| `LOCAL_LLM_BASE_URL` | `http://127.0.0.1:1234` | Base URL of a local LM Studio or OpenAI-compatible server (`/v1` suffix optional). |
| `LOCAL_LLM_MODEL` | *(auto-detected)* | Optional preferred model ID served by the local endpoint (e.g. `medgemma-1.5-4b-it`). Automatically detected when online. |
| `DEFAULT_GEMINI_MODEL` | `gemini-4-hydrogen` | Default primary AI model (`gemini-4-hydrogen`, `gemini-3.8-flash`, or `local/<model_id>` such as `local/medgemma-1.5-4b-it`). |

---

## Supported Cloud & Local AI Models

| Provider | Display Name / Example | Model Selection ID | Endpoint / Notes |
| :--- | :--- | :--- | :--- |
| **Google Gemini** | **Gemini 4 Hydrogen** *(Default)* | `gemini-4-hydrogen` | AI Studio (`v1beta`) or Vertex AI (`location="global"`, `us`, `eu`) |
| **Google Gemini** | **Gemini 3.8 Flash** | `gemini-3.8-flash` | AI Studio (`v1beta`) or Vertex AI (`location="global"` / regional) |
| **Local Endpoint (LM Studio / OpenAI)** | **MedGemma 1.5 4B Instruct** *(or any loaded chat/vision LLM)* | `local/medgemma-1.5-4b-it` | Auto-discovered from `LOCAL_LLM_BASE_URL` (`/api/v1/models`, `/api/v0/models`, `/v1/models`); supports multimodal vision & tool calling without cloud credentials |

### Vertex AI Location Routing
`gemini-4-hydrogen` is served on the `global` endpoint (`GOOGLE_CLOUD_LOCATION=global`) and the `us` / `eu` multi-regions rather than single regions like `us-central1`. Both the Web UI credential verifier and ADK agent builder (`resolve_vertex_location` in `openflexure_agent.config`) automatically route `gemini-4-*` calls to `global` if a single-region location is configured.

### Using LM Studio / Local LLMs
1. Start your local server in LM Studio (default `http://127.0.0.1:1234`) with a vision/chat model such as **MedGemma 1.5** (`medgemma-1.5-4b-it`) loaded.
2. Open the Web UI (**Settings & `.env` Setup**): verify `LOCAL_LLM_BASE_URL` and click **Auto-Detect Model from Endpoint** (also run automatically on page load).
3. Select the detected `Local: ...` entry from the **Model Selection** dropdown in the chat console (or set it as the **Default AI Model**). No `GOOGLE_API_KEY` is required when using a local model.

---

## Connecting to Physical Hardware (Raspberry Pi 4)

1. **Physical Connection**: Connect your computer to the Raspberry Pi 4 via Ethernet or a shared local Wi-Fi network.
2. **Network Discovery**:
   - OpenFlexure advertises via mDNS as `microscope.local` by default:
     ```bash
     ping microscope.local
     ```
   - Verify the HTTP v2 API endpoint (using `microscope.local` or a direct IP such as `192.168.1.100`):
     ```bash
     curl http://microscope.local:5000/api/v2/
     ```
3. **Configure Environment**:
   ```ini
   OPENFLEXURE_BASE_URL=http://microscope.local:5000
   OPENFLEXURE_MOCK_MODE=false
   ```

---

## Running Hardware-Free (Mock Simulator)

You can develop and test without physical microscope hardware in two ways:

1. **In-Process Mock Mode (Recommended for Web UI, ADK & MCP)**:
   Set `OPENFLEXURE_MOCK_MODE=true` in `.env` (or check **Enable Mock Simulator** in the Web UI Settings tab, or pass `openflexure-mcp --mock`). `OpenFlexureClient` attaches directly to an in-memory FastAPI v2.10.1 simulator over ASGI without requiring a separate server process.
2. **Standalone HTTP Mock Server**:
   Launch an HTTP server listening on TCP port `5000` for external REST clients:
   ```bash
   openflexure-mock --port 5000
   ```
