"""Camera client for OpenFlexure imaging, captures, and streaming."""

from typing import TYPE_CHECKING, Any, Dict, List, Optional
from openflexure_agent.client.models import (
    ActionStatus,
    BasicCaptureArgs,
    CaptureResize,
    FullCaptureArgs,
    GPUPreviewInput,
)

if TYPE_CHECKING:
    from openflexure_agent.client.api_client import OpenFlexureClient


class CameraClient:
    """Controls the microscope camera, captures, and preview."""

    def __init__(self, client: "OpenFlexureClient"):
        self._client = client

    async def capture(
        self,
        filename: Optional[str] = None,
        tags: Optional[List[str]] = None,
        annotations: Optional[Dict[str, Any]] = None,
        bayer: bool = False,
        resize: Optional[CaptureResize] = None,
        temporary: bool = False,
        use_video_port: bool = False,
        wait: bool = True,
        timeout: Optional[float] = None,
    ) -> ActionStatus:
        """Create a full resolution image capture saved to microscope storage.

        Args:
            filename: Target file basename (without extension).
            tags: List of tags to categorize the capture.
            annotations: Key-value metadata dictionary.
            bayer: Whether to include raw bayer data.
            resize: Optional downscaling dimensions.
            temporary: Delete capture when microscope powers down.
            use_video_port: Grab fast frame from video port.
            wait: Wait for capture action to complete before returning.
            timeout: Maximum wait time in seconds.
        """
        payload = FullCaptureArgs(
            filename=filename,
            tags=tags or [],
            annotations=annotations or {},
            bayer=bayer,
            resize=resize,
            temporary=temporary,
            use_video_port=use_video_port,
        ).model_dump(exclude_none=True)

        resp = await self._client.post("/api/v2/actions/camera/capture/", json=payload)
        action = ActionStatus.model_validate(resp)
        if wait and action.status != "completed":
            return await self._client.wait_for_action(action.id, timeout=timeout)
        return action

    async def ram_capture(
        self,
        bayer: bool = False,
        resize: Optional[CaptureResize] = None,
        use_video_port: bool = False,
        wait: bool = True,
    ) -> ActionStatus:
        """Take a non-persistent RAM capture (fast, not saved to disk)."""
        payload = BasicCaptureArgs(
            bayer=bayer,
            resize=resize,
            use_video_port=use_video_port,
        ).model_dump(exclude_none=True)

        resp = await self._client.post("/api/v2/actions/camera/ram-capture/", json=payload)
        action = ActionStatus.model_validate(resp)
        if wait and action.status != "completed":
            return await self._client.wait_for_action(action.id)
        return action

    async def get_snapshot(self) -> bytes:
        """Acquire a live JPEG image snapshot from the camera stream (with MJPEG stream fallback)."""
        try:
            data = await self._client.get_raw("/api/v2/streams/snapshot")
            if data:
                return data
        except Exception:
            pass
        return await self.get_mjpeg_frame()

    async def get_mjpeg_frame(self, max_bytes: int = 2_000_000) -> bytes:
        """Extract a single live JPEG frame directly from the multipart/x-mixed-replace MJPEG stream (/api/v2/streams/mjpeg)."""
        from openflexure_agent.client.api_client import OpenFlexureAPIError

        buf = bytearray()
        try:
            async with self._client.http.stream("GET", "/api/v2/streams/mjpeg") as resp:
                resp.raise_for_status()
                async for chunk in resp.aiter_bytes(chunk_size=16384):
                    buf.extend(chunk)
                    soi = buf.find(b"\xff\xd8")
                    if soi != -1:
                        eoi = buf.find(b"\xff\xd9", soi + 2)
                        if eoi != -1:
                            return bytes(buf[soi : eoi + 2])
                    if len(buf) >= max_bytes:
                        break
        except Exception as e:
            raise OpenFlexureAPIError(f"Failed to read live MJPEG stream frame: {e}") from e

        raise OpenFlexureAPIError("No complete JPEG frame found in MJPEG stream.")

    async def preview_start(self, window: Optional[List[int]] = None) -> ActionStatus:
        """Start the onboard GPU hardware preview (e.g. HDMI display)."""
        payload = GPUPreviewInput(window=window).model_dump(exclude_none=True)
        resp = await self._client.post("/api/v2/actions/camera/preview/start", json=payload)
        return ActionStatus.model_validate(resp)

    async def preview_stop(self) -> ActionStatus:
        """Stop the onboard GPU hardware preview."""
        resp = await self._client.post("/api/v2/actions/camera/preview/stop", json={})
        return ActionStatus.model_validate(resp)

    async def get_lens_shading_table(self) -> bytes:
        """Get the lens shading table (LST) image data."""
        return await self._client.get_raw("/api/v2/instrument/camera/lst")
