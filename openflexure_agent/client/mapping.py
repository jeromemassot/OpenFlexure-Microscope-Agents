"""Camera-stage mapping client for pixel coordinate navigation and calibration."""

from typing import TYPE_CHECKING, Any, Dict, List, Optional

from openflexure_agent.client.models import (
    ActionStatus,
    Calibrate1DInput,
    ImageCoordinateMoveInput,
    SpiralScanInput,
)

if TYPE_CHECKING:
    from openflexure_agent.client.api_client import OpenFlexureClient


class MappingClient:
    """Handles camera-stage coordinate calibration and pixel-space navigation."""

    def __init__(self, client: "OpenFlexureClient"):
        self._client = client
        self._prefix = "/api/v2/extensions/org.openflexure.camera-stage-mapping"

    async def get_calibration(self) -> Dict[str, Any]:
        """Get the current camera-stage calibration matrix and pixel resolution."""
        return await self._client.get(f"{self._prefix}/get_calibration")

    async def calibrate_xy(self, wait: bool = True, timeout: Optional[float] = None) -> ActionStatus:
        """Calibrate both stage axes (X, Y) against the camera field of view."""
        resp = await self._client.post(f"{self._prefix}/calibrate_xy", json={})
        action = ActionStatus.model_validate(resp)
        if wait and action.status != "completed":
            return await self._client.wait_for_action(action.id, timeout=timeout)
        return action

    async def calibrate_1d(
        self,
        direction: List[float],
        wait: bool = True,
        timeout: Optional[float] = None,
    ) -> ActionStatus:
        """Calibrate one axis of the microscope stage against the camera."""
        payload = Calibrate1DInput(direction=direction).model_dump()
        resp = await self._client.post(f"{self._prefix}/calibrate_1d", json=payload)
        action = ActionStatus.model_validate(resp)
        if wait and action.status != "completed":
            return await self._client.wait_for_action(action.id, timeout=timeout)
        return action

    async def move_in_image_coordinates(
        self,
        x: float,
        y: float,
        wait: bool = True,
    ) -> ActionStatus:
        """Move the stage so that the specimen translates by (x, y) pixels in the camera view."""
        payload = ImageCoordinateMoveInput(x=x, y=y).model_dump()
        resp = await self._client.post(f"{self._prefix}/move_in_image_coordinates", json=payload)
        action = ActionStatus.model_validate(resp)
        if wait and action.status != "completed":
            return await self._client.wait_for_action(action.id)
        return action

    async def closed_loop_move_in_image_coordinates(
        self,
        x: float,
        y: float,
        wait: bool = True,
        timeout: Optional[float] = None,
    ) -> ActionStatus:
        """Move stage in image coordinates with closed-loop optical feedback verification."""
        payload = ImageCoordinateMoveInput(x=x, y=y).model_dump()
        resp = await self._client.post(f"{self._prefix}/closed_loop_move_in_image_coordinates", json=payload)
        action = ActionStatus.model_validate(resp)
        if wait and action.status != "completed":
            return await self._client.wait_for_action(action.id, timeout=timeout)
        return action

    async def test_closed_loop_spiral_scan(
        self,
        N: int = 5,
        x_step: float = 100.0,
        y_step: float = 100.0,
        wait: bool = True,
    ) -> ActionStatus:
        """Run a test closed-loop spiral scan in camera pixel coordinates."""
        payload = SpiralScanInput(N=N, x_step=x_step, y_step=y_step).model_dump()
        resp = await self._client.post(f"{self._prefix}/test_closed_loop_spiral_scan", json=payload)
        action = ActionStatus.model_validate(resp)
        if wait and action.status != "completed":
            return await self._client.wait_for_action(action.id)
        return action
