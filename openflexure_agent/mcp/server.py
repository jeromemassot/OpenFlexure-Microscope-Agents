"""Model Context Protocol (MCP) Server for OpenFlexure Microscope."""

import asyncio
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer

from openflexure_agent.client.api_client import OpenFlexureClient
from openflexure_agent.client.models import CaptureResize


def create_mcp_server(client: Optional[OpenFlexureClient] = None) -> MCPServer:
    """Create and configure the OpenFlexure MCP Server with all tools, resources, and prompts."""
    api_client = client or OpenFlexureClient()
    server = MCPServer(name="OpenFlexure Microscope Controller")

    # =========================================================================
    # Tools: Stage Control
    # =========================================================================

    @server.tool()
    async def move_stage(
        x: Optional[int] = None,
        y: Optional[int] = None,
        z: Optional[int] = None,
        absolute: bool = False,
    ) -> str:
        """Move the microscope stage in X, Y, and/or Z axes.

        Args:
            x: Displacement (if relative) or absolute coordinate in microsteps for X axis.
            y: Displacement (if relative) or absolute coordinate in microsteps for Y axis.
            z: Displacement (if relative) or absolute coordinate in microsteps for Z axis (focus).
            absolute: If False (default), move relative to current position. If True, move to absolute coordinates.
        """
        action = await api_client.stage.move(x=x, y=y, z=z, absolute=absolute, wait=True)
        pos = await api_client.stage.get_position()
        return f"Stage moved successfully. Current position: x={pos.x}, y={pos.y}, z={pos.z}. Action ID: {action.id}"

    @server.tool()
    async def zero_stage() -> str:
        """Reset current stage physical position coordinates to origin (0, 0, 0)."""
        action = await api_client.stage.zero(wait=True)
        return f"Stage position zeroed to (0, 0, 0). Action ID: {action.id}"

    @server.tool()
    async def get_stage_position() -> Dict[str, int]:
        """Get the current physical position of the stage in microsteps (x, y, z)."""
        pos = await api_client.stage.get_position()
        return {"x": pos.x, "y": pos.y, "z": pos.z}

    # =========================================================================
    # Tools: Camera & Captures
    # =========================================================================

    @server.tool()
    async def capture_image(
        filename: Optional[str] = None,
        tags: Optional[List[str]] = None,
        annotations: Optional[Dict[str, Any]] = None,
        bayer: bool = False,
    ) -> Dict[str, Any]:
        """Take a high-resolution image capture, save it to microscope storage, and download it locally.

        Args:
            filename: Target basename for the file (without extension).
            tags: List of tags to categorize the capture (e.g. ['sample', 'brightfield']).
            annotations: Key-value metadata dictionary to attach to the capture.
            bayer: Whether to include raw sensor bayer data.
        """
        action = await api_client.camera.capture(
            filename=filename,
            tags=tags or ["agent-capture"],
            annotations=annotations or {},
            bayer=bayer,
            wait=True,
        )
        local_path = None
        if action.output and isinstance(action.output, dict):
            cid = action.output.get("id")
            cname = action.output.get("name") or (f"{filename}.jpeg" if filename and not filename.endswith(".jpeg") else "capture.jpeg")
            if cid:
                try:
                    img_bytes = await api_client.captures.download(cid, cname)
                    save_dir = Path(api_client.settings.default_capture_dir).expanduser()
                    save_dir.mkdir(parents=True, exist_ok=True)
                    dest_file = save_dir / cname
                    dest_file.write_bytes(img_bytes)
                    local_path = str(dest_file.resolve())
                except Exception:
                    pass

        res = {
            "status": "completed",
            "action_id": action.id,
            "output": action.output,
        }
        if local_path:
            res["local_path"] = local_path
            res["saved_locally"] = True
        return res

    @server.tool()
    async def capture_ram_image() -> str:
        """Take a fast non-persistent image capture kept in RAM (not saved to SD storage)."""
        action = await api_client.camera.ram_capture(wait=True)
        return f"RAM capture completed successfully. Action ID: {action.id}"

    @server.tool()
    async def get_live_snapshot_info() -> Dict[str, Any]:
        """Fetch a live snapshot frame from the camera stream and return image metadata and size."""
        img_bytes = await api_client.camera.get_snapshot()
        return {
            "format": "jpeg",
            "size_bytes": len(img_bytes),
            "status": "acquired",
        }

    @server.tool()
    async def control_preview(start: bool, window: Optional[List[int]] = None) -> str:
        """Start or stop the onboard GPU preview display (HDMI screen).

        Args:
            start: True to start the preview, False to stop it.
            window: Optional preview window bounds [x, y, width, height].
        """
        if start:
            action = await api_client.camera.preview_start(window=window)
            return f"Preview started. Action ID: {action.id}"
        else:
            action = await api_client.camera.preview_stop()
            return f"Preview stopped. Action ID: {action.id}"

    # =========================================================================
    # Tools: Autofocus & Image Quality
    # =========================================================================

    @server.tool()
    async def run_autofocus(dz: int = 50) -> Dict[str, Any]:
        """Perform standard automated autofocus routine along the Z axis.

        Args:
            dz: Step size along Z axis during autofocus search (default 50 microsteps).
        """
        action = await api_client.autofocus.autofocus(dz=dz, wait=True)
        pos = await api_client.stage.get_position()
        return {
            "status": "completed",
            "action_id": action.id,
            "output": action.output,
            "final_position": {"x": pos.x, "y": pos.y, "z": pos.z},
        }

    @server.tool()
    async def run_fast_autofocus(dz: int = 50) -> Dict[str, Any]:
        """Perform fast down-up-down-up autofocus routine.

        Args:
            dz: Step size in Z axis during fast search.
        """
        action = await api_client.autofocus.fast_autofocus(dz=dz, wait=True)
        pos = await api_client.stage.get_position()
        return {
            "status": "completed",
            "action_id": action.id,
            "output": action.output,
            "final_position": {"x": pos.x, "y": pos.y, "z": pos.z},
        }

    @server.tool()
    async def measure_sharpness() -> Dict[str, Any]:
        """Measure the current focal sharpness metric from the camera stream without moving the stage."""
        return await api_client.autofocus.measure_sharpness()

    # =========================================================================
    # Tools: Camera-Stage Navigation
    # =========================================================================

    @server.tool()
    async def move_by_image_pixels(x_pixels: float, y_pixels: float) -> str:
        """Move the microscope stage so that the specimen translates by a given number of pixels in the camera view.

        Args:
            x_pixels: Pixel displacement along X axis in image frame.
            y_pixels: Pixel displacement along Y axis in image frame.
        """
        action = await api_client.mapping.move_in_image_coordinates(x=x_pixels, y=y_pixels, wait=True)
        pos = await api_client.stage.get_position()
        return f"Translated by ({x_pixels}, {y_pixels}) pixels. Stage now at: x={pos.x}, y={pos.y}, z={pos.z}."

    @server.tool()
    async def get_camera_stage_calibration() -> Dict[str, Any]:
        """Get the camera-to-stage calibration matrix and scaling parameters."""
        return await api_client.mapping.get_calibration()

    # =========================================================================
    # Tools: Scanning & Tiling
    # =========================================================================

    @server.tool()
    async def run_tile_scan(
        grid_x: int = 3,
        grid_y: int = 3,
        grid_z: int = 1,
        stride_x: int = 2000,
        stride_y: int = 1500,
        stride_z: int = 100,
        autofocus_dz: int = 50,
        fast_autofocus: bool = True,
        filename: str = "scan",
    ) -> Dict[str, Any]:
        """Run an automated multi-tile grid scan across the specimen, taking captures at each coordinate.

        Args:
            grid_x: Number of fields along X axis.
            grid_y: Number of fields along Y axis.
            grid_z: Number of Z focal slices per tile.
            stride_x: Motor microstep distance between X tiles.
            stride_y: Motor microstep distance between Y tiles.
            stride_z: Motor microstep distance between Z slices.
            autofocus_dz: Autofocus search range at each tile (set 0 to disable).
            fast_autofocus: Whether to use fast autofocus at each tile.
            filename: Base filename for generated tiles.
        """
        action = await api_client.scan.tile(
            grid=[grid_x, grid_y, grid_z],
            stride_size=[stride_x, stride_y, stride_z],
            autofocus_dz=autofocus_dz,
            fast_autofocus=fast_autofocus,
            filename=filename,
            wait=True,
        )
        return {
            "status": "completed",
            "action_id": action.id,
            "output": action.output,
        }

    # =========================================================================
    # Tools: Gallery & Storage
    # =========================================================================

    @server.tool()
    async def list_captures() -> List[Dict[str, Any]]:
        """List all image captures stored on the microscope device."""
        captures = await api_client.captures.list()
        return [c.model_dump() for c in captures]

    @server.tool()
    async def get_capture_details(capture_id: str) -> Dict[str, Any]:
        """Get metadata details of a specific image capture by UUID."""
        capture = await api_client.captures.get(capture_id)
        return capture.model_dump()

    @server.tool()
    async def delete_capture(capture_id: str) -> str:
        """Delete an image capture from microscope device storage."""
        await api_client.captures.delete(capture_id)
        return f"Capture {capture_id} deleted successfully."

    # =========================================================================
    # Tools: Instrument Status & Settings
    # =========================================================================

    @server.tool()
    async def get_microscope_state() -> Dict[str, Any]:
        """Retrieve full instrument state including stage position and camera condition."""
        return await api_client.system.get_state()

    @server.tool()
    async def get_microscope_settings() -> Dict[str, Any]:
        """Retrieve current microscope camera and motor configuration settings."""
        return await api_client.system.get_settings()

    @server.tool()
    async def update_microscope_settings(settings: Dict[str, Any]) -> Dict[str, Any]:
        """Update microscope settings (e.g. exposure, ISO, resolution)."""
        return await api_client.system.update_settings(settings)

    @server.tool()
    async def get_microscope_logs() -> str:
        """Fetch the recent system log buffer from the microscope Raspberry Pi."""
        return await api_client.system.get_logs()

    @server.tool()
    async def test_microscope_readiness() -> Dict[str, Any]:
        """Run a diagnostic self-test checking camera stream, stage actuation (±1000 steps), sharpness, and storage."""
        from openflexure_agent.client.readiness import run_microscope_readiness_check
        return await run_microscope_readiness_check(api_client)

    # =========================================================================
    # Resources
    # =========================================================================

    @server.resource("microscope://state")
    async def resource_microscope_state() -> str:
        """Microscope real-time hardware status and stage coordinates."""
        data = await api_client.system.get_state()
        return json.dumps(data, indent=2)

    @server.resource("microscope://settings")
    async def resource_microscope_settings() -> str:
        """Microscope hardware settings."""
        data = await api_client.system.get_settings()
        return json.dumps(data, indent=2)

    @server.resource("microscope://logs")
    async def resource_microscope_logs() -> str:
        """Recent microscope system log stream."""
        return await api_client.system.get_logs()

    # =========================================================================
    # Prompts
    # =========================================================================

    @server.prompt("find_and_capture_sample")
    def prompt_find_and_capture_sample(sample_name: str = "sample") -> str:
        """Instruction prompt for finding, focusing, and acquiring a specimen image."""
        return (
            f"You are operating an OpenFlexure microscope. Your goal is to inspect and acquire a high-quality "
            f"image of the specimen '{sample_name}'.\n"
            f"1. Check the current stage position and microscope state.\n"
            f"2. Measure current sharpness. If blurry, run autofocus (`run_autofocus` or `run_fast_autofocus`).\n"
            f"3. Verify sharpness has peaked.\n"
            f"4. Capture a full-resolution image tagged with '{sample_name}'.\n"
            f"5. Report the final capture details and stage coordinates to the user."
        )

    @server.prompt("grid_scan_area")
    def prompt_grid_scan_area(rows: int = 3, cols: int = 3, sample_name: str = "specimen") -> str:
        """Instruction prompt for performing a systematic grid scan."""
        return (
            f"You are performing an automated {rows}x{cols} tile scan of '{sample_name}'.\n"
            f"1. Check that the stage is at the starting top-left origin (or zero if necessary).\n"
            f"2. Run `run_tile_scan` with grid_x={cols}, grid_y={rows}, fast_autofocus=True, and filename='{sample_name}_scan'.\n"
            f"3. After scan completion, list the generated captures and confirm all tiles were recorded."
        )

    return server


# Global default instance for FastMCP CLI / runner
mcp_server = create_mcp_server()


if __name__ == "__main__":
    mcp_server.run()
