# MCP Server & Tool Reference

[← Back to Main README](../README.md)

---

## Running the MCP Server

### Stdio Transport (Default)
Used by MCP hosts such as Claude Desktop, Claude Code, Cursor, Antigravity, and Google ADK:
```bash
openflexure-mcp
```
Run in hardware-free mock mode:
```bash
openflexure-mcp --mock
```

### SSE / Streamable HTTP Transport
Expose the MCP server over HTTP for local network clients:
```bash
openflexure-mcp --transport sse --port 8000
# or
openflexure-mcp --transport streamable-http --port 8000
```

---

## Claude Desktop / Cursor Configuration

Add the server to your `claude_desktop_config.json` (or `.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "openflexure": {
      "command": "/path/to/OpenFlexure-Microscope-Agents/.venv/bin/openflexure-mcp",
      "env": {
        "OPENFLEXURE_BASE_URL": "http://microscope.local:5000",
        "OPENFLEXURE_DEFAULT_CAPTURE_DIR": "/path/to/OpenFlexure-Microscope-Agents/captures",
        "OPENFLEXURE_SAVE_ON_MICROSCOPE": "false"
      }
    }
  }
}
```

---

## Exposed MCP Tools (22)

| Tool Name | Subsystem | Description |
| :--- | :--- | :--- |
| `move_stage` | Stage | Move stage along X, Y, Z in microsteps (relative or absolute). |
| `zero_stage` | Stage | Reset current stage coordinates to origin `(0, 0, 0)`. |
| `get_stage_position` | Stage | Read live stage coordinates `(x, y, z)` in microsteps. |
| `capture_image` | Camera | Capture a full-resolution image, save locally to `OPENFLEXURE_DEFAULT_CAPTURE_DIR` (with persistent tags), and attach for multimodal vision. |
| `capture_ram_image` | Camera | Trigger a fast volatile capture action held in RAM without writing to SD storage. |
| `get_live_snapshot_info` | Camera | Acquire a live stream JPEG snapshot frame, save locally, and attach for multimodal vision. |
| `control_preview` | Camera | Start or stop the onboard GPU hardware preview display (HDMI). |
| `run_autofocus` | Autofocus | Run standard automated Z-axis autofocus search routine. |
| `run_fast_autofocus` | Autofocus | Run fast down-up-down-up autofocus routine. |
| `measure_sharpness` | Autofocus | Measure real-time focal sharpness metric without moving the stage. |
| `move_by_image_pixels` | Mapping | Translate stage by `(x_pixels, y_pixels)` in camera image coordinates. |
| `get_camera_stage_calibration` | Mapping | Retrieve camera-to-stage calibration matrix and pixel scaling. |
| `run_tile_scan` | Scan | Execute an automated `grid_x × grid_y × grid_z` multi-field tile scan and download all tiles into `<OPENFLEXURE_DEFAULT_CAPTURE_DIR>/<folder_name>/`. |
| `list_captures` | Gallery | List saved image captures stored on the microscope device. |
| `get_capture_details` | Gallery | Retrieve metadata details for a specific capture UUID. |
| `delete_capture` | Gallery | Delete an image capture from microscope storage. |
| `get_microscope_state` | System | Read full instrument state including stage coordinates and camera status. |
| `get_microscope_settings` | System | Read current camera and motor configuration settings. |
| `update_microscope_settings` | System | Update camera exposure, ISO, resolution, or stage parameters. |
| `get_microscope_logs` | System | Fetch the recent system log buffer from the Raspberry Pi. |
| `test_microscope_readiness` | Diagnostics | Run the 6-point hardware readiness self-test (controller, stream, telemetry, `±1000` step motion, sharpness, storage). |
| `inspect_microscope_field` | Medical / Vision | Acquire or load the current microscope field of view with stage coordinates, sharpness evaluation, and multimodal JPEG attachment for histological analysis. |

---

## Exposed Resources (3) & Guided Prompts (3)

| Type | Identifier | Description |
| :--- | :--- | :--- |
| **Resource** | `microscope://state` | JSON representation of real-time instrument state and stage coordinates. |
| **Resource** | `microscope://settings` | JSON representation of active camera and stage settings. |
| **Resource** | `microscope://logs` | Recent system log buffer from the microscope server. |
| **Prompt** | `find_and_capture_sample` | Guided workflow to verify focus, run autofocus if needed, and capture a tagged specimen image. |
| **Prompt** | `grid_scan_area` | Guided workflow to ask for a target folder name, execute a `rows × cols` multi-tile scan, and save tiles locally. |
| **Prompt** | `classify_sample_tissue` | Guided histopathology workflow to inspect the live field of view, describe morphology, identify cellular structures, and propose a tissue classification. |
