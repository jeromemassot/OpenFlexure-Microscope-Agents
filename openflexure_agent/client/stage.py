"""Stage client for OpenFlexure stage positioning and configuration."""

from typing import TYPE_CHECKING, Any, Dict, Optional

from openflexure_agent.client.models import ActionStatus, MoveStageInput, StageGeometry, StagePosition

if TYPE_CHECKING:
    from openflexure_agent.client.api_client import OpenFlexureClient


class StageClient:
    """Controls the microscope 3-axis stage (x, y, z)."""

    def __init__(self, client: "OpenFlexureClient"):
        self._client = client

    async def move(
        self,
        x: Optional[int] = None,
        y: Optional[int] = None,
        z: Optional[int] = None,
        absolute: bool = False,
        wait: bool = True,
        timeout: Optional[float] = None,
    ) -> ActionStatus:
        """Move stage in X, Y, and/or Z.

        Args:
            x: Displacement (relative) or coordinate (absolute) in microsteps.
            y: Displacement (relative) or coordinate (absolute) in microsteps.
            z: Displacement (relative) or coordinate (absolute) in microsteps.
            absolute: True for absolute coordinate move, False for relative displacement.
            wait: If True, waits until the movement finishes on hardware before returning.
            timeout: Custom timeout in seconds if wait is True.
        """
        payload = MoveStageInput(x=x, y=y, z=z, absolute=absolute).model_dump(exclude_none=True)
        resp = await self._client.post("/api/v2/actions/stage/move/", json=payload)
        action = ActionStatus.model_validate(resp)
        if wait and action.status != "completed":
            return await self._client.wait_for_action(action.id, timeout=timeout)
        return action

    async def move_rel(
        self,
        x: Optional[int] = None,
        y: Optional[int] = None,
        z: Optional[int] = None,
        wait: bool = True,
    ) -> ActionStatus:
        """Convenience method for relative stage movement."""
        return await self.move(x=x, y=y, z=z, absolute=False, wait=wait)

    async def move_abs(
        self,
        x: Optional[int] = None,
        y: Optional[int] = None,
        z: Optional[int] = None,
        wait: bool = True,
    ) -> ActionStatus:
        """Convenience method for absolute stage movement."""
        return await self.move(x=x, y=y, z=z, absolute=True, wait=wait)

    async def zero(self, wait: bool = True) -> ActionStatus:
        """Reset current stage coordinates to (0, 0, 0)."""
        resp = await self._client.post("/api/v2/actions/stage/zero/", json={})
        action = ActionStatus.model_validate(resp)
        if wait and action.status != "completed":
            return await self._client.wait_for_action(action.id)
        return action

    async def get_position(self) -> StagePosition:
        """Retrieve current stage position coordinates (x, y, z)."""
        state = await self._client.get("/api/v2/instrument/state/stage")
        pos = state.get("position", {})
        return StagePosition(
            x=pos.get("x", 0),
            y=pos.get("y", 0),
            z=pos.get("z", 0),
        )

    async def get_geometry(self) -> Dict[str, Any]:
        """Get the stage geometry and board parameters."""
        return await self._client.get("/api/v2/instrument/stage/type")

    async def set_geometry(self, stage_type: str) -> Dict[str, Any]:
        """Update stage geometry type (e.g. sangaboard)."""
        payload = StageGeometry(type=stage_type).model_dump()
        return await self._client.put("/api/v2/instrument/stage/type", json=payload)
