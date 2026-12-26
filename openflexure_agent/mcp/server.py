"""Model Context Protocol (MCP) Server for OpenFlexure Microscope."""

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer

from openflexure_agent.capture_catalog import (
    normalize_tags,
    record_capture_metadata,
    safe_capture_dest_path,
    sanitize_capture_filename,
)
from openflexure_agent.client.api_client import OpenFlexureClient
from openflexure_agent.config import get_settings


def _get_base_capture_dir(api_client: OpenFlexureClient) -> Path:
    """Resolve the configured base capture directory from settings (.env)."""
    cfg = get_settings()
    base_str = cfg.default_capture_dir or api_client.settings.default_capture_dir or "captures"
    save_dir = Path(base_str).expanduser()
    save_dir.mkdir(parents=True, exist_ok=True)
    return save_dir


def _should_save_on_microscope() -> bool:
    """Return True if captures should also be retained on the microscope hardware storage."""
    cfg = get_settings()
    return bool(cfg.save_on_microscope)


def _sanitize_folder_name(folder_name: str) -> str:
    """Sanitize a user-provided folder name into a safe relative subfolder name."""
    cleaned = re.sub(r'[<>:"/\\|?*]+', "_", folder_name.strip()).strip(". ")
    return cleaned or "tile_scan"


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
        """Take a high-resolution image capture and save it to the configured local capture folder (and on the microscope only if enabled in Settings).

        Args:
            filename: Target basename for the file (without extension).
            tags: List of tags to categorize the capture (e.g. ['sample', 'brightfield']).
            annotations: Key-value metadata dictionary to attach to the capture.
            bayer: Whether to include raw sensor bayer data.
        """
        import time as _time

        keep_on_microscope = _should_save_on_microscope()
        effective_tags = normalize_tags(tags)
        save_dir = _get_base_capture_dir(api_client)
        stem, cname, dest_file = safe_capture_dest_path(
            save_dir,
            filename,
            default_stem=f"capture_{int(_time.time())}",
        )

        if not keep_on_microscope:
            img_bytes = await api_client.camera.capture_to_memory(
                bayer=bayer,
                use_video_port=False,
            )
            dest_file.write_bytes(img_bytes)
            record_capture_metadata(save_dir, dest_file, tags=effective_tags, annotations=annotations)
            local_path = str(dest_file.resolve())
            return {
                "status": "completed",
                "filename": cname,
                "format": "jpeg",
                "size_bytes": len(img_bytes),
                "tags": effective_tags,
                "annotations": annotations or {},
                "local_path": local_path,
                "saved_locally": True,
                "visual_attached": True,
            }

        action = await api_client.camera.capture(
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
                    img_bytes = await api_client.captures.download(cid, out_name, download_url=dl_link)
                    out_dest.write_bytes(img_bytes)
                    out_tags = normalize_tags(output_meta.get("tags")) or effective_tags
                    record_capture_metadata(save_dir, out_dest, tags=out_tags, annotations=annotations)
                    local_path = str(out_dest.resolve())
                except Exception:
                    pass

        res: Dict[str, Any] = {
            "status": "completed",
            "action_id": action.id,
            "output": output_meta,
            "saved_on_microscope": True,
        }
        if local_path:
            res["local_path"] = local_path
            res["saved_locally"] = True
            res["visual_attached"] = True
        return res

    @server.tool()
    async def capture_ram_image() -> str:
        """Take a fast non-persistent image capture kept in RAM (not saved to SD storage)."""
        action = await api_client.camera.ram_capture(wait=True)
        return f"RAM capture completed successfully. Action ID: {action.id}"

    @server.tool()
    async def get_live_snapshot_info() -> Dict[str, Any]:
        """Fetch a live snapshot frame from the camera stream and return image metadata, size, and visual frame."""
        img_bytes = await api_client.camera.get_snapshot()
        save_dir = _get_base_capture_dir(api_client)
        dest_file = save_dir / "live_stream_snapshot.jpeg"
        dest_file.write_bytes(img_bytes)
        return {
            "format": "jpeg",
            "size_bytes": len(img_bytes),
            "status": "acquired",
            "local_path": str(dest_file.resolve()),
            "visual_attached": True,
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
        await api_client.mapping.move_in_image_coordinates(x=x_pixels, y=y_pixels, wait=True)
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
            grid_z: Number of Z focal slices per tile.
            stride_x: Motor microstep distance between X tiles.
            stride_y: Motor microstep distance between Y tiles.
            stride_z: Motor microstep distance between Z slices.
            autofocus_dz: Autofocus search range at each tile (set 0 to disable).
            fast_autofocus: Whether to use fast autofocus at each tile.
            filename: Base filename prefix for generated tiles.
        """
        safe_folder = _sanitize_folder_name(folder_name)
        base_dir = _get_base_capture_dir(api_client)
        scan_dir = base_dir / safe_folder
        scan_dir.mkdir(parents=True, exist_ok=True)

        existing_ids = set()
        try:
            before_caps = await api_client.captures.list()
            existing_ids = {c.id for c in before_caps}
        except Exception:
            pass

        safe_prefix, _ = sanitize_capture_filename(filename, default_stem="scan")
        keep_on_microscope = _should_save_on_microscope()
        action = await api_client.scan.tile(
            grid=[grid_x, grid_y, grid_z],
            stride_size=[stride_x, stride_y, stride_z],
            autofocus_dz=autofocus_dz,
            fast_autofocus=fast_autofocus,
            filename=safe_prefix,
            temporary=not keep_on_microscope,
            wait=True,
        )

        capture_ids: List[str] = []
        if isinstance(action.output, dict) and isinstance(action.output.get("captures"), list):
            capture_ids = [str(cid) for cid in action.output["captures"]]

        all_caps_map = {}
        try:
            after_caps = await api_client.captures.list()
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
                img_bytes = await api_client.captures.download(cid, cname, download_url=dl_link)
                dest_file.write_bytes(img_bytes)
                tile_tags = normalize_tags((cap_meta.tags if cap_meta and cap_meta.tags else None) or ["tile-scan", safe_folder])
                record_capture_metadata(base_dir, dest_file, tags=tile_tags)
                saved_files.append(str(dest_file.resolve()))
            except Exception:
                pass
            if not keep_on_microscope:
                try:
                    await api_client.captures.delete(cid)
                except Exception:
                    pass

        if not keep_on_microscope:
            try:
                for c in await api_client.captures.list():
                    if c.id not in existing_ids:
                        try:
                            await api_client.captures.delete(c.id)
                        except Exception:
                            pass
            except Exception:
                pass

            return {
                "status": "completed",
                "total_tiles": grid_x * grid_y * grid_z,
                "folder_name": safe_folder,
                "local_folder": str(scan_dir.resolve()),
                "saved_tiles_count": len(saved_files),
                "saved_files": saved_files,
                "saved_locally": len(saved_files) > 0,
            }

        return {
            "status": "completed",
            "action_id": action.id,
            "output": action.output,
            "folder_name": safe_folder,
            "local_folder": str(scan_dir.resolve()),
            "saved_tiles_count": len(saved_files),
            "saved_files": saved_files,
            "saved_locally": len(saved_files) > 0,
            "saved_on_microscope": True,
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

    @server.tool()
    async def inspect_microscope_field(
        capture_id: Optional[str] = None,
        run_autofocus_first: bool = False,
    ) -> Dict[str, Any]:
        """Acquire or load the current microscope field of view with stage coordinates and focal sharpness for histological structure identification and tissue classification.

        Args:
            capture_id: Optional existing capture UUID to inspect. If omitted, acquires the current live camera snapshot frame.
            run_autofocus_first: If True, runs fast autofocus before acquiring the image.
        """
        if run_autofocus_first:
            await api_client.autofocus.fast_autofocus(dz=50, wait=True)

        pos = await api_client.stage.get_position()
        try:
            sharp_data = await api_client.autofocus.measure_sharpness()
            sharpness = sharp_data.get("sharpness")
        except Exception:
            sharpness = None

        source = "live_snapshot"
        capture_meta: Optional[Dict[str, Any]] = None
        if capture_id:
            cap = await api_client.captures.get(capture_id)
            capture_meta = cap.model_dump()
            fname = cap.name or f"{capture_id}.jpeg"
            img_bytes = await api_client.captures.download(capture_id, fname)
            source = f"capture:{capture_id}"
        else:
            img_bytes = await api_client.camera.get_snapshot()

        save_dir = _get_base_capture_dir(api_client)
        raw_dest_name = (capture_meta.get("name") if capture_meta else None) or "medical_inspection_fov.jpeg"
        _, _, dest_file = safe_capture_dest_path(
            save_dir,
            raw_dest_name,
            default_stem="medical_inspection_fov",
        )
        dest_file.write_bytes(img_bytes)

        return {
            "status": "completed",
            "source": source,
            "format": "jpeg",
            "size_bytes": len(img_bytes),
            "local_path": str(dest_file.resolve()),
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

    @server.tool()
    async def segment_microscope_image(
        prompt: str,
        image_path: Optional[str] = None,
        capture_id: Optional[str] = None,
        threshold: Optional[float] = None,
        highlight_mode: str = "overlay",
    ) -> Dict[str, Any]:
        """Segment and count objects matching a text concept (e.g. 'blood cell', 'cell nucleus') using SAM 3.

        Acquires a fresh live camera snapshot if neither `image_path` nor `capture_id` is provided.
        Generates an in-memory annotated overlay preview (`preview_id`) WITHOUT saving to disk.
        Call `save_segmented_image(preview_id)` only if the user asks to save the segmented image.

        Args:
            prompt: Text description of the target object or structure to segment (e.g. 'blood cell', 'cell nucleus').
            image_path: Optional local capture path (relative to capture folder or absolute path inside it).
            capture_id: Optional existing capture UUID on the microscope.
            threshold: Optional detection confidence threshold (0.0 to 1.0).
            highlight_mode: Visualization style: 'overlay', 'contours', or 'masks'.
        """
        from openflexure_agent.vision.segmentation import segment_image_source

        save_dir = _get_base_capture_dir(api_client)
        return await segment_image_source(
            client=api_client,
            save_dir=save_dir,
            prompt=prompt,
            image_path=image_path,
            capture_id=capture_id,
            threshold=threshold,
            highlight_mode=highlight_mode,
        )

    @server.tool()
    async def save_segmented_image(
        preview_id: str,
        filename: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Save a previously generated segmentation preview (`preview_id`) to the local capture directory with the 'segmentation' tag.

        Args:
            preview_id: The `preview_id` returned by `segment_microscope_image`.
            filename: Optional target filename (without extension).
        """
        from openflexure_agent.vision.segmentation import save_preview_to_captures

        save_dir = _get_base_capture_dir(api_client)
        return save_preview_to_captures(preview_id=preview_id, save_dir=save_dir, filename=filename)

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
    def prompt_grid_scan_area(rows: int = 3, cols: int = 3, sample_name: str = "specimen", folder_name: str = "") -> str:
        """Instruction prompt for performing a systematic grid scan."""
        folder_instruction = (
            f"Use folder_name='{folder_name}'."
            if folder_name
            else "First ask the user for the name of the folder where the scan tiles should be saved (inside the configured default capture directory) before invoking `run_tile_scan`."
        )
        return (
            f"You are performing an automated {rows}x{cols} tile scan of '{sample_name}'.\n"
            f"1. {folder_instruction}\n"
            f"2. Check that the stage is at the starting top-left origin (or zero if necessary).\n"
            f"3. Run `run_tile_scan` with folder_name=<chosen_folder>, grid_x={cols}, grid_y={rows}, fast_autofocus=True, and filename='{sample_name}_scan'.\n"
            f"4. After scan completion, report the local folder path and all downloaded tile files to the user."
        )

    @server.prompt("classify_sample_tissue")
    def prompt_classify_sample_tissue(stain_type: str = "H&E", clinical_context: str = "general histology") -> str:
        """Instruction prompt for medical assistant morphological description, structure identification, and tissue classification."""
        return (
            f"You are acting as the OpenFlexure Medical & Histopathology Assistant examining a microscope specimen "
            f"(Stain: {stain_type}, Context: {clinical_context}).\n"
            f"1. Acquire and inspect the current field of view using `inspect_microscope_field` (set `run_autofocus_first=True` if focal sharpness is low).\n"
            f"2. Describe what is visible through the microscope (optical quality, staining characteristics, overall architecture).\n"
            f"3. Identify specific cellular and histological structures (e.g., epithelial layers, nuclei, lumen, glands, stroma, extracellular matrix, vessels, or specialized cells).\n"
            f"4. Propose a primary tissue classification (epithelial, connective, muscular, or nervous tissue, plus organ/subtype candidate) with supporting morphological rationale and differential classifications."
        )

    return server


# Global default instance for FastMCP CLI / runner
mcp_server = create_mcp_server()


if __name__ == "__main__":
    mcp_server.run(transport="stdio")
