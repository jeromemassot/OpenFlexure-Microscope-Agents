"""Tile scan client for multi-field automated specimen tiling."""

from typing import TYPE_CHECKING, Any, Dict, List, Optional

from openflexure_agent.client.models import ActionStatus, CaptureResize, TileScanArgs

if TYPE_CHECKING:
    from openflexure_agent.client.api_client import OpenFlexureClient


class ScanClient:
    """Controls automated tiling and scan extensions."""

    def __init__(self, client: "OpenFlexureClient"):
        self._client = client
        self._prefix = "/api/v2/extensions/org.openflexure.scan"

    async def tile(
        self,
        grid: Optional[List[int]] = None,
        stride_size: Optional[List[int]] = None,
        autofocus_dz: int = 50,
        fast_autofocus: bool = False,
        style: str = "raster",
        filename: str = "scan",
        tags: Optional[List[str]] = None,
        annotations: Optional[Dict[str, Any]] = None,
        bayer: bool = False,
        resize: Optional[CaptureResize] = None,
        temporary: bool = False,
        use_video_port: bool = False,
        namemode: str = "coordinates",
        wait: bool = True,
        timeout: Optional[float] = None,
    ) -> ActionStatus:
        """Run an automated grid tile scan with autofocus at each step.

        Args:
            grid: Number of tiles along [X, Y, Z], e.g. [3, 3, 1].
            stride_size: Motor step stride between tiles in [X, Y, Z], e.g. [2000, 1500, 100].
            autofocus_dz: Z scan range for autofocus.
            fast_autofocus: Use fast autofocus routine.
            style: Movement path style: 'raster' or 'snake'.
            filename: Base filename for generated tile captures.
            tags: Tags to associate with the captures.
            annotations: Custom metadata annotations dictionary.
            bayer: Include raw bayer data in captures.
            resize: Optional downscaling dimensions.
            temporary: Delete captures when system shuts down.
            use_video_port: Fast capture from video port.
            namemode: Filename numbering mode: 'coordinates' or 'index'.
            wait: Wait for the entire tile scan to finish before returning.
            timeout: Maximum allowed scan duration in seconds.
        """
        payload = TileScanArgs(
            grid=grid or [3, 3, 1],
            stride_size=stride_size or [2000, 1500, 100],
            autofocus_dz=autofocus_dz,
            fast_autofocus=fast_autofocus,
            style=style,
            filename=filename,
            tags=tags or ["scan"],
            annotations=annotations or {},
            bayer=bayer,
            resize=resize,
            temporary=temporary,
            use_video_port=use_video_port,
            namemode=namemode,
        ).model_dump(exclude_none=True)

        resp = await self._client.post(f"{self._prefix}/tile", json=payload)
        action = ActionStatus.model_validate(resp)
        if wait and action.status != "completed":
            return await self._client.wait_for_action(action.id, timeout=timeout)
        return action

    async def list_tile_actions(self) -> List[ActionStatus]:
        """List running and completed tile scan actions."""
        resp = await self._client.get(f"{self._prefix}/tile")
        return [ActionStatus.model_validate(item) for item in resp]
