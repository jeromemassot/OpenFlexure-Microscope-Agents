"""Direct Google ADK Tool functions for OpenFlexure Microscope control."""

import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import httpx

from openflexure_agent.capture_catalog import (
    normalize_tags,
    record_capture_metadata,
    safe_capture_dest_path,
    sanitize_capture_filename,
)
from openflexure_agent.client.api_client import OpenFlexureAPIError, OpenFlexureClient
from openflexure_agent.config import get_settings


class OpenFlexureDirectTools:
    """Provides direct Python tool functions compatible with Google ADK Agents."""

    def __init__(self, client: Optional[OpenFlexureClient] = None):
        self._explicit_client = client is not None
        self._client = client or OpenFlexureClient()

    @property
    def client(self) -> OpenFlexureClient:
        """Return active OpenFlexureClient, automatically refreshing if .env hardware settings changed."""
        if not self._explicit_client:
            cfg = get_settings()
            cur_base = cfg.base_url.rstrip("/")
            if self._client.base_url != cur_base or self._client.settings.mock_mode != cfg.mock_mode:
                self._client = OpenFlexureClient(settings=cfg)
        return self._client

    @client.setter
    def client(self, value: OpenFlexureClient) -> None:
        self._client = value

    def _get_base_capture_dir(self) -> Path:
        """Resolve the configured base capture directory from settings (.env)."""
        cfg = get_settings()
        base_str = cfg.default_capture_dir or self.client.settings.default_capture_dir or "captures"
        save_dir = Path(base_str).expanduser()
        save_dir.mkdir(parents=True, exist_ok=True)
        return save_dir

    def _should_save_on_microscope(self) -> bool:
        """Return True if captures should also be retained on the microscope hardware storage."""
        cfg = get_settings()
        return bool(cfg.save_on_microscope)

    @staticmethod
    def _sanitize_folder_name(folder_name: str) -> str:
        """Sanitize a user-provided folder name into a safe relative subfolder name."""
        cleaned = re.sub(r'[<>:"/\\|?*]+', "_", folder_name.strip()).strip(". ")
        return cleaned or "tile_scan"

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
        """Take a high-resolution image capture and save it to the configured local capture folder (and on the microscope only if enabled in Settings).

        Args:
            filename: Target basename for the image (without extension).
            tags: List of tags to associate with the capture (e.g. ['sample', 'brightfield']).
            annotations: Metadata key-value dictionary to save with the capture.
            bayer: Whether to include raw sensor bayer data.
        """
        try:
            import time as _time

            keep_on_microscope = self._should_save_on_microscope()
            effective_tags = normalize_tags(tags)
            save_dir = self._get_base_capture_dir()
            stem, cname, dest_file = safe_capture_dest_path(
                save_dir,
                filename,
                default_stem=f"capture_{int(_time.time())}",
            )

            if not keep_on_microscope:
                # Capture directly in RAM without saving anything to the microscope SD card or gallery
                img_bytes = await self.client.camera.capture_to_memory(
                    bayer=bayer,
                    use_video_port=False,
                )
                dest_file.write_bytes(img_bytes)
                record_capture_metadata(save_dir, dest_file, tags=effective_tags, annotations=annotations)
                local_path = str(dest_file.resolve())
                return {
                    "status": "success",
                    "filename": cname,
                    "format": "jpeg",
                    "size_bytes": len(img_bytes),
                    "tags": effective_tags,
                    "annotations": annotations or {},
                    "local_path": local_path,
                    "saved_locally": True,
                    "visual_attached": True,
                }

            # When saving on microscope hardware is explicitly enabled in Settings:
            action = await self.client.camera.capture(
                filename=stem,
                tags=effective_tags,
                annotations=annotations or {},
                bayer=bayer,
                temporary=False,
                wait=True,
            )
            local_path = None
            output_meta = dict(action.output) if isinstance(action.output, dict) else action.output
            if isinstance(output_meta, dict):
                cid = output_meta.get("id")
                _, out_name, out_dest = safe_capture_dest_path(
                    save_dir,
                    output_meta.get("name") or cname,
                    default_stem=stem,
                )
                dl_link = None
                links = output_meta.get("links")
                if isinstance(links, dict):
                    dl_entry = links.get("download")
                    dl_link = dl_entry.get("href") if isinstance(dl_entry, dict) else dl_entry
                if cid:
                    try:
                        img_bytes = await self.client.captures.download(cid, out_name, download_url=dl_link)
                        out_dest.write_bytes(img_bytes)
                        out_tags = normalize_tags(output_meta.get("tags")) or effective_tags
                        record_capture_metadata(save_dir, out_dest, tags=out_tags, annotations=annotations)
                        local_path = str(out_dest.resolve())
                    except Exception:
                        pass

            res: Dict[str, Any] = {
                "status": "success",
                "action_id": action.id,
                "output": output_meta,
                "saved_on_microscope": True,
            }
            if local_path:
                res["local_path"] = local_path
                res["saved_locally"] = True
                res["visual_attached"] = True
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
        """Acquire a live JPEG snapshot frame from the camera stream and attach it for visual inspection."""
        try:
            img_bytes = await self.client.camera.get_snapshot()
            save_dir = self._get_base_capture_dir()
            dest_file = save_dir / "live_stream_snapshot.jpeg"
            dest_file.write_bytes(img_bytes)
            return {
                "format": "jpeg",
                "size_bytes": len(img_bytes),
                "status": "acquired",
                "local_path": str(dest_file.resolve()),
                "visual_attached": True,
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
        folder_name: str,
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
        """Run an automated multi-tile grid scan across the specimen and save all captured tile images locally into `<OPENFLEXURE_DEFAULT_CAPTURE_DIR>/<folder_name>/`.

        IMPORTANT: Before calling this tool, always ask the user for the `folder_name` where the tiles should be saved if they have not provided one yet.

        Args:
            folder_name: Name of the subfolder (inside the configured default capture directory) where all tile images from this scan will be saved.
            grid_x: Number of fields along X axis.
            grid_y: Number of fields along Y axis.
            grid_z: Number of Z slices.
            stride_x: Motor microstep distance between X tiles.
            stride_y: Motor microstep distance between Y tiles.
            stride_z: Motor microstep distance between Z slices.
            autofocus_dz: Autofocus search range at each tile.
            fast_autofocus: Use fast autofocus algorithm.
            filename: Base filename prefix for generated tiles.
        """
        try:
            safe_folder = self._sanitize_folder_name(folder_name)
            base_dir = self._get_base_capture_dir()
            scan_dir = base_dir / safe_folder
            scan_dir.mkdir(parents=True, exist_ok=True)

            # Record existing capture IDs before scan so we can also identify newly created captures on real hardware
            existing_ids = set()
            try:
                before_caps = await self.client.captures.list()
                existing_ids = {c.id for c in before_caps}
            except Exception:
                pass

            safe_prefix, _ = sanitize_capture_filename(filename, default_stem="scan")
            keep_on_microscope = self._should_save_on_microscope()
            action = await self.client.scan.tile(
                grid=[grid_x, grid_y, grid_z],
                stride_size=[stride_x, stride_y, stride_z],
                autofocus_dz=autofocus_dz,
                fast_autofocus=fast_autofocus,
                filename=safe_prefix,
                temporary=not keep_on_microscope,
                wait=True,
            )

            # Collect capture IDs produced by the tile scan
            capture_ids: List[str] = []
            if isinstance(action.output, dict) and isinstance(action.output.get("captures"), list):
                capture_ids = [str(cid) for cid in action.output["captures"]]

            all_caps_map = {}
            try:
                after_caps = await self.client.captures.list()
                all_caps_map = {c.id: c for c in after_caps}
                if not capture_ids:
                    capture_ids = [c.id for c in after_caps if c.id not in existing_ids]
            except Exception:
                pass

            saved_files: List[str] = []
            for idx, cid in enumerate(capture_ids):
                cap_meta = all_caps_map.get(cid)
                raw_tile_name = (cap_meta.name if cap_meta and cap_meta.name else None) or f"{safe_prefix}_tile_{idx}.jpeg"
                _, cname, dest_file = safe_capture_dest_path(
                    scan_dir,
                    raw_tile_name,
                    default_stem=f"{safe_prefix}_tile_{idx}",
                )
                dl_link = None
                if cap_meta and isinstance(cap_meta.links, dict):
                    dl_entry = cap_meta.links.get("download")
                    dl_link = dl_entry.get("href") if isinstance(dl_entry, dict) else dl_entry
                try:
                    img_bytes = await self.client.captures.download(cid, cname, download_url=dl_link)
                    dest_file.write_bytes(img_bytes)
                    tile_tags = normalize_tags((cap_meta.tags if cap_meta and cap_meta.tags else None) or ["tile-scan", safe_folder])
                    record_capture_metadata(base_dir, dest_file, tags=tile_tags)
                    saved_files.append(str(dest_file.resolve()))
                except Exception:
                    pass
                if not keep_on_microscope:
                    try:
                        await self.client.captures.delete(cid)
                    except Exception:
                        pass

            if not keep_on_microscope:
                # Ensure any remaining newly created captures from this scan are purged from the microscope
                try:
                    for c in await self.client.captures.list():
                        if c.id not in existing_ids:
                            try:
                                await self.client.captures.delete(c.id)
                            except Exception:
                                pass
                except Exception:
                    pass

                return {
                    "status": "success",
                    "total_tiles": grid_x * grid_y * grid_z,
                    "folder_name": safe_folder,
                    "local_folder": str(scan_dir.resolve()),
                    "saved_tiles_count": len(saved_files),
                    "saved_files": saved_files,
                    "saved_locally": len(saved_files) > 0,
                }

            return {
                "status": "success",
                "action_id": action.id,
                "output": action.output,
                "folder_name": safe_folder,
                "local_folder": str(scan_dir.resolve()),
                "saved_tiles_count": len(saved_files),
                "saved_files": saved_files,
                "saved_locally": len(saved_files) > 0,
                "saved_on_microscope": True,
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

    async def inspect_microscope_field(
        self,
        capture_id: Optional[str] = None,
        run_autofocus_first: bool = False,
    ) -> Dict[str, Any]:
        """Acquire or load the current microscope field of view along with stage telemetry and sharpness for histopathological and structural tissue inspection.

        Args:
            capture_id: Optional existing capture UUID to inspect. If omitted, acquires the current live camera snapshot frame.
            run_autofocus_first: If True, executes fast autofocus before acquiring the image to ensure cellular structures are sharp.
        """
        try:
            if run_autofocus_first:
                await self.client.autofocus.fast_autofocus(dz=50, wait=True)

            pos = await self.client.stage.get_position()
            try:
                sharp_data = await self.client.autofocus.measure_sharpness()
                sharpness = sharp_data.get("sharpness")
            except Exception:
                sharpness = None

            source = "live_snapshot"
            capture_meta: Optional[Dict[str, Any]] = None
            local_path: Optional[str] = None

            if capture_id:
                cap = await self.client.captures.get(capture_id)
                capture_meta = cap.model_dump()
                fname = cap.name or f"{capture_id}.jpeg"
                img_bytes = await self.client.captures.download(capture_id, fname)
                source = f"capture:{capture_id}"
            else:
                img_bytes = await self.client.camera.get_snapshot()

            save_dir = self._get_base_capture_dir()
            raw_dest_name = (capture_meta.get("name") if capture_meta else None) or "medical_inspection_fov.jpeg"
            _, _, dest_file = safe_capture_dest_path(
                save_dir,
                raw_dest_name,
                default_stem="medical_inspection_fov",
            )
            dest_file.write_bytes(img_bytes)
            local_path = str(dest_file.resolve())

            return {
                "status": "success",
                "source": source,
                "format": "jpeg",
                "size_bytes": len(img_bytes),
                "local_path": local_path,
                "position": {"x": pos.x, "y": pos.y, "z": pos.z},
                "sharpness": sharpness,
                "capture_metadata": capture_meta,
                "focus_quality": (
                    "optimal" if (sharpness is not None and sharpness >= 75.0)
                    else "moderate" if (sharpness is not None and sharpness >= 40.0)
                    else "suboptimal_or_unknown"
                ),
                "visual_attached": True,
                "message": "The live microscope frame has been attached as a visual image in this turn for direct pixel inspection.",
            }
        except Exception as e:
            return self._offline_error("inspect_microscope_field", e)

    async def segment_microscope_image(
        self,
        prompt: str,
        image_path: Optional[str] = None,
        capture_id: Optional[str] = None,
        threshold: Optional[float] = None,
        highlight_mode: str = "overlay",
    ) -> Dict[str, Any]:
        """Segment and count objects matching a text concept (e.g. 'blood cell', 'cell nucleus') using SAM 3.

        Acquires a fresh live camera snapshot if neither `image_path` nor `capture_id` is provided.
        Generates an in-memory annotated overlay preview (returns `preview_id` and attaches the image
        for visual inspection) WITHOUT saving to disk. Call `save_segmented_image(preview_id)` only
        if the user asks to save the segmented image.

        Args:
            prompt: Text description of the target object or structure to segment (e.g. 'blood cell', 'cell nucleus').
            image_path: Optional local capture path (relative to capture folder or absolute path inside it).
            capture_id: Optional existing capture UUID on the microscope.
            threshold: Optional detection confidence threshold (0.0 to 1.0, default from settings).
            highlight_mode: Visualization style: 'overlay' (fill + contour), 'contours' (outlines only), or 'masks' (filled masks).
        """
        try:
            from openflexure_agent.vision.segmentation import segment_image_source

            save_dir = self._get_base_capture_dir()
            return await segment_image_source(
                client=self.client,
                save_dir=save_dir,
                prompt=prompt,
                image_path=image_path,
                capture_id=capture_id,
                threshold=threshold,
                highlight_mode=highlight_mode,
            )
        except Exception as e:
            return self._offline_error("segment_microscope_image", e)

    async def save_segmented_image(
        self,
        preview_id: str,
        filename: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Save a previously generated segmentation preview (`preview_id`) to the local capture directory with the 'segmentation' tag.

        Args:
            preview_id: The `preview_id` returned by `segment_microscope_image`.
            filename: Optional target filename (without extension). Defaults to the suggested segmentation filename.
        """
        try:
            from openflexure_agent.vision.segmentation import save_preview_to_captures

            save_dir = self._get_base_capture_dir()
            return save_preview_to_captures(preview_id=preview_id, save_dir=save_dir, filename=filename)
        except Exception as e:
            return self._offline_error("save_segmented_image", e)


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
        tools.inspect_microscope_field,
        tools.segment_microscope_image,
        tools.save_segmented_image,
    ]
