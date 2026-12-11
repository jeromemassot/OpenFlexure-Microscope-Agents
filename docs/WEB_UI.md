# Web UI Dashboard & Captured Images Gallery

[← Back to Main README](../README.md)

---

## Launching the Web UI

```bash
openflexure-ui
```
Open **http://127.0.0.1:8080** in your browser.

Optional flags:
```bash
openflexure-ui --host 127.0.0.1 --port 8080 [--no-reload]
```
By default, Uvicorn watches `openflexure_agent/` and reloads backend code changes automatically.

---

## Dashboard Tabs & Components

### 1. Microscope Operator Agent & Lab Console

- **Multi-Agent Chat & Model Selection**:
  - Natural-language chat routed automatically across `microscope_operator`, `medical_assistant`, and `scanner_specialist`.
  - **Model Selection** dropdown combines cloud **Google Gemini** models (`gemini-4-hydrogen`, `gemini-3.8-flash`) with **auto-detected Local Endpoint models** from LM Studio / OpenAI-compatible servers (e.g., `Local: Medgemma 1.5 4B Instruct (medgemma-1.5-4b-it) — Loaded`).
  - Toggle **Use MCP Toolset Transport** to switch between direct Python tools and `stdio` MCP transport.
  - Collapsible **Executed Tool Calls** inspector and full **GitHub-Flavored Markdown** rendering (Marked.js + DOMPurify with offline parser fallback).
  - One-click quick prompts (`🧪 Run Tests`, `📍 Zero Stage`, `🎯 Find Focus`, `📸 Capture Image`, `🗺️ 2x2 Tile Scan`, `🧬 Classify Tissue`).

- **Live Camera Viewport & Stage/Jog Controls**:
  - Direct hardware **MJPEG Live Stream** with automatic server-proxy fallback (`/api/microscope/stream`) and single-frame **Snapshot** mode.
  - Compact **Stage & Manual Jog** card with real-time `(X, Y, Z)` microstep coordinates, focal sharpness bar, selectable step sizes (`100` / 12μm, `1k` / 0.1mm, `5k` / 0.6mm, `20k` / 2.4mm), 3×3 XY D-pad, Zero Stage, and Z / Auto Focus controls.

- **6-Point Readiness Check**:
  - Collapsible diagnostic panel testing controller identity, live camera snapshot, stage telemetry, safe `±1000` step X-axis motion, sharpness evaluation, and gallery access.

- **Captured Images Browser, Write Notes & Full-Resolution Lightbox Popup**:
  - Located directly beneath **Readiness Check** on the right sidebar.
  - Automatically scans your configured `OPENFLEXURE_DEFAULT_CAPTURE_DIR` (including multi-tile scan subfolders) and displays responsive image thumbnails with file size, timestamp, subfolder badge, **attached `#tags`**, and a **`📝` note preview** whenever notes are saved.
  - Interactive **tag filter pills** appear automatically when tags are present so you can filter captures by tag.
  - **Single-clicking** a thumbnail selects the capture and reveals the **Write Notes** panel directly below the Captured Images viewer (single-clicking the selected thumbnail again unselects it). Inside **Write Notes**, you can inspect and delete attached `#tags`, and write, edit, or clear free-form notes (`Ctrl+Enter` or **Save Notes**) persisted alongside tags in `.captures_metadata.json` — any `#hashtag` words in the notes are automatically added as tags on the capture.
  - Hovering over a thumbnail reveals a **trashcan icon** on the top-left corner to delete the image (and its tags/notes metadata) from your captures folder, automatically removing any subfolder that becomes empty, and an **expand icon** on the top-right corner to open the high-resolution popup.
  - **Double-clicking** a thumbnail opens the **Full-Resolution Lightbox Popup** displaying the high-resolution image, pixel dimensions (`width × height`), attached tags and notes, a **Download** button, and `◀ Prev` / `Next ▶` navigation (with `←`, `→`, and `Esc` keyboard shortcuts).

---

### 2. MCP Server Manager

- Start and stop a background SSE MCP server process (default port `8000`) directly from the browser.
- Monitor live status, PID, uptime, and streaming console logs, and browse all 22 exposed MCP tools and descriptions.

---

### 3. Settings & `.env` Setup

- **Microscope Hardware Connection**: Set `OPENFLEXURE_BASE_URL`, toggle **Mock Simulator**, and ping hardware latency with **Test Microscope Connection**.
- **Captured Images Storage**: Configure `OPENFLEXURE_DEFAULT_CAPTURE_DIR` and choose whether captures should also be retained on the microscope SD card (`OPENFLEXURE_SAVE_ON_MICROSCOPE`, unchecked by default for local-only RAM captures).
- **Gemini API & Vertex AI Setup**: Switch between **Google AI Studio** (masked one-way `GOOGLE_API_KEY` storage with **Clear saved key** support) and **Google Cloud Vertex AI** (`GOOGLE_CLOUD_PROJECT`, `global` location, ADC / service account JSON), with one-click **Verify Gemini Credentials**.
- **Local LLM / LM Studio Endpoint**: Configure `LOCAL_LLM_BASE_URL` (default `http://127.0.0.1:1234`), inspect or override `LOCAL_LLM_MODEL`, and click **Auto-Detect Model from Endpoint**.
- **Themes**: Switch between **Light**, **Dark**, and **System** themes in the top header bar.
