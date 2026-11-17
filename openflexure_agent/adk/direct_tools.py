"""Direct Google ADK Tool functions for OpenFlexure Microscope control."""

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
import httpx
from openflexure_agent.client.api_client import OpenFlexureAPIError, OpenFlexureClient


class OpenFlexureDirectTools:
    """Provides direct Python tool functions compatible with Google ADK Agents."""

    def __init__(self, client: Optional[OpenFlexureClient] = None):
        self.client = client or OpenFlexureClient()

    def _handle_error(self, tool_name: str, err: Exception) -> Dict[str, Any]:
        """Graceful error response returned to the LLM agent.

        Distinguishes between true connectivity failures (hardware offline/unreachable)
        and operational errors (e.g. action failures, validation errors) when the microscope is online.
        """
        is_conn = (
            isinstance(err, (httpx.ConnectError, httpx.ConnectTimeout, httpx.NetworkError))
            or (err.__cause__ and isinstance(err.__cause__, (httpx.ConnectError, httpx.ConnectTimeout, httpx.NetworkError)))
            or (isinstance(err, OpenFlexureAPIError) and "Connection error" in str(err))
        )
        if is_conn:
            return {
                "status": "hardware_offline",
                "tool": tool_name,
                "error": f"Microscope hardware is currently offline or unreachable at {self.client.base_url} ({str(err)}).",
                "message": (
                    "Hardware is not connected. Inform the user gracefully. "
                    "You can continue answering questions, planning protocols, or suggest enabling Mock Mode in Settings."
                ),
            }
        return {
            "status": "error",
            "tool": tool_name,
            "error": f"Tool '{tool_name}' failed during execution: {str(err)}",
            "message": f"Action failed: {str(err)}. The microscope is online, but the action did not complete successfully.",
        }

    def _offline_error(self, tool_name: str, err: Exception) -> Dict[str, Any]:
        """Backward-compatible error handler."""
        return self._handle_error(tool_name, err)

    # --- Stage Tools ---

    async def move_stage(
        self,
        x: Optional[int] = None,
        y: Optional[int] = None,
        z: Optional[int] = None,
        absolute: bool = False,
    ) -> Dict[str, Any]:
        """Move the microscope stage in X, Y, and/or Z axes.

        Args:
            x: Displacement (if relative) or absolute coordinate in microsteps for X axis.
            y: Displacement (if relative) or absolute coordinate in microsteps for Y axis.
            z: Displacement (if relative) or absolute coordinate in microsteps for Z axis.
            absolute: If False (default), move relative to current position. If True, move to absolute coordinates.
        """
        try:
            action = await self.client.stage.move(x=x, y=y, z=z, absolute=absolute, wait=True)
            pos = await self.client.stage.get_position()
            return {
                "status": "success",
                "action_id": action.id,
                "position": {"x": pos.x, "y": pos.y, "z": pos.z},
            }
        except Exception as e:
            return self._offline_error("move_stage", e)

    async def zero_stage(self) -> Dict[str, Any]:
        """Reset current stage coordinates to origin (0, 0, 0)."""
        try:
            action = await self.client.stage.zero(wait=True)
            return {"status": "success", "action_id": action.id, "position": {"x": 0, "y": 0, "z": 0}}
        except Exception as e:
            return self._offline_error("zero_stage", e)

    async def get_stage_position(self) -> Dict[str, Any]:
        """Get current stage coordinates (x, y, z) in microsteps."""
        try:
            pos = await self.client.stage.get_position()
            return {"status": "success", "x": pos.x, "y": pos.y, "z": pos.z}
        except Exception as e:
            return self._offline_error("get_stage_position", e)

    # --- Camera & Imaging Tools ---

    async def capture_image(
        self,
        filename: Optional[str] = None,
        tags: Optional[List[str]] = None,
        annotations: Optional[Dict[str, Any]] = None,
        bayer: bool = False,
    ) -> Dict[str, Any]:
        """Take a high-resolution image capture, save it to microscope storage, and download it locally.

        Args:
            filename: Target basename for the image (without extension).
            tags: List of tags to associate with the capture (e.g. ['sample', 'brightfield']).
            annotations: Metadata key-value dictionary to save with the capture.
            bayer: Whether to include raw sensor bayer data.
        """
        try:
            action = await self.client.camera.capture(
                filename=filename,
                tags=tags or ["adk-agent"],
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
                        img_bytes = await self.client.captures.download(cid, cname)
                        save_dir = Path(self.client.settings.default_capture_dir).expanduser()
                        save_dir.mkdir(parents=True, exist_ok=True)
                        dest_file = save_dir / cname
                        dest_file.write_bytes(img_bytes)
                        local_path = str(dest_file.resolve())
                    except Exception:
                        pass

            res = {
                "status": "success",
                "action_id": action.id,
                "output": action.output,
            }
            if local_path:
                res["local_path"] = local_path
                res["saved_locally"] = True
            return res
        except Exception as e:
            return self._offline_error("capture_image", e)

    async def capture_ram_image(self) -> Dict[str, Any]:
        """Take a non-persistent image capture held in RAM without writing to SD storage."""
        try:
            action = await self.client.camera.ram_capture(wait=True)
            return {"status": "success", "action_id": action.id}
        except Exception as e:
            return self._offline_error("capture_ram_image", e)

    async def get_live_snapshot(self) -> Dict[str, Any]:
        """Acquire a live JPEG snapshot frame from the camera stream."""
        try:
            img_bytes = await self.client.camera.get_snapshot()
            return {
                "format": "jpeg",
                "size_bytes": len(img_bytes),
                "status": "acquired",
            }
        except Exception as e:
            return self._offline_error("get_live_snapshot", e)

    # --- Autofocus Tools ---

    async def run_autofocus(self, dz: int = 50) -> Dict[str, Any]:
        """Perform standard automated autofocus routine along the Z axis.

        Args:
            dz: Step size along Z axis during autofocus search.
        """
        try:
            action = await self.client.autofocus.autofocus(dz=dz, wait=True)
            pos = await self.client.stage.get_position()
            return {
                "status": "success",
                "action_id": action.id,
                "output": action.output,
                "final_position": {"x": pos.x, "y": pos.y, "z": pos.z},
            }
        except Exception as e:
            return self._offline_error("run_autofocus", e)

    async def run_fast_autofocus(self, dz: int = 50) -> Dict[str, Any]:
        """Perform fast down-up-down-up autofocus routine.

        Args:
            dz: Step size in Z axis.
        """
        try:
            action = await self.client.autofocus.fast_autofocus(dz=dz, wait=True)
            pos = await self.client.stage.get_position()
            return {
                "status": "success",
                "action_id": action.id,
                "output": action.output,
                "final_position": {"x": pos.x, "y": pos.y, "z": pos.z},
            }
        except Exception as e:
            return self._offline_error("run_fast_autofocus", e)

    async def measure_sharpness(self) -> Dict[str, Any]:
        """Measure current sharpness score directly from camera stream without moving stage."""
        try:
            return await self.client.autofocus.measure_sharpness()
        except Exception as e:
            return self._offline_error("measure_sharpness", e)

    # --- Navigation Tools ---

    async def move_by_image_pixels(self, x_pixels: float, y_pixels: float) -> Dict[str, Any]:
        """Move the stage so the specimen shifts by (x_pixels, y_pixels) in camera image coordinates.

        Args:
            x_pixels: Pixel shift along X axis.
            y_pixels: Pixel shift along Y axis.
        """
        try:
            action = await self.client.mapping.move_in_image_coordinates(x=x_pixels, y=y_pixels, wait=True)
            pos = await self.client.stage.get_position()
            return {
                "status": "success",
                "action_id": action.id,
                "position": {"x": pos.x, "y": pos.y, "z": pos.z},
            }
        except Exception as e:
            return self._offline_error("move_by_image_pixels", e)

    # --- Scan Tools ---

    async def run_tile_scan(
        self,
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
        """Run an automated multi-tile grid scan across the specimen.

        Args:
            grid_x: Number of fields along X axis.
            grid_y: Number of fields along Y axis.
            grid_z: Number of Z slices.
            stride_x: Motor microstep distance between X tiles.
            stride_y: Motor microstep distance between Y tiles.
            stride_z: Motor microstep distance between Z slices.
            autofocus_dz: Autofocus search range at each tile.
            fast_autofocus: Use fast autofocus algorithm.
            filename: Base filename for generated tiles.
        """
        try:
            action = await self.client.scan.tile(
                grid=[grid_x, grid_y, grid_z],
                stride_size=[stride_x, stride_y, stride_z],
                autofocus_dz=autofocus_dz,
                fast_autofocus=fast_autofocus,
                filename=filename,
                wait=True,
            )
            return {
                "status": "success",
                "action_id": action.id,
                "output": action.output,
            }
        except Exception as e:
            return self._offline_error("run_tile_scan", e)

    # --- Gallery & System Tools ---

    async def list_captures(self) -> List[Dict[str, Any]]:
        """List all image captures stored on the microscope device."""
        try:
            captures = await self.client.captures.list()
            return [c.model_dump() for c in captures]
        except Exception as e:
            return [self._offline_error("list_captures", e)]

    async def get_microscope_state(self) -> Dict[str, Any]:
        """Retrieve full instrument status and current stage coordinates."""
        try:
            return await self.client.system.get_state()
        except Exception as e:
            return self._offline_error("get_microscope_state", e)

    async def get_microscope_logs(self) -> str:
        """Fetch the recent system log messages from the microscope."""
        try:
            return await self.client.system.get_logs()
        except Exception as e:
            return f"Microscope offline: {str(e)}"

    async def test_microscope_readiness(self) -> Dict[str, Any]:
        """Run a comprehensive diagnostic self-test checking camera, stage actuation (±1000 steps), sharpness, and storage."""
        try:
            from openflexure_agent.client.readiness import run_microscope_readiness_check
            return await run_microscope_readiness_check(self.client)
        except Exception as e:
            return self._offline_error("test_microscope_readiness", e)


def get_all_direct_tools(client: Optional[OpenFlexureClient] = None) -> List[Callable]:
    """Get all direct Python tool functions ready to pass into Google ADK Agent(tools=[...])."""
    tools = OpenFlexureDirectTools(client=client)
    return [
        tools.move_stage,
        tools.zero_stage,
        tools.get_stage_position,
        tools.capture_image,
        tools.capture_ram_image,
        tools.get_live_snapshot,
        tools.run_autofocus,
        tools.run_fast_autofocus,
        tools.measure_sharpness,
        tools.move_by_image_pixels,
        tools.run_tile_scan,
        tools.list_captures,
        tools.get_microscope_state,
        tools.get_microscope_logs,
        tools.test_microscope_readiness,
    ]
