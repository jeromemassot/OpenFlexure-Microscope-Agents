"""System client for microscope status, settings, logs, and action management."""

from typing import TYPE_CHECKING, Any, Dict, List, Optional

from openflexure_agent.client.models import ActionStatus

if TYPE_CHECKING:
    from openflexure_agent.client.api_client import OpenFlexureClient


class SystemClient:
    """Provides access to device configuration, settings, logs, and action tasks."""

    def __init__(self, client: "OpenFlexureClient"):
        self._client = client

    async def get_thing_description(self) -> Dict[str, Any]:
        """Retrieve W3C Web of Things Thing Description for the microscope."""
        return await self._client.get("/api/v2/")

    async def get_state(self, route: Optional[str] = None) -> Dict[str, Any]:
        """Show current read-only state of the microscope (or a nested section)."""
        path = f"/api/v2/instrument/state/{route}" if route else "/api/v2/instrument/state"
        return await self._client.get(path)

    async def get_configuration(self, route: Optional[str] = None) -> Dict[str, Any]:
        """Show current read-only configuration parameters."""
        path = f"/api/v2/instrument/configuration/{route}" if route else "/api/v2/instrument/configuration"
        return await self._client.get(path)

    async def get_settings(self, route: Optional[str] = None) -> Dict[str, Any]:
        """Retrieve current microscope settings (camera gain, exposure, resolution, etc.)."""
        path = f"/api/v2/instrument/settings/{route}" if route else "/api/v2/instrument/settings"
        return await self._client.get(path)

    async def update_settings(self, settings: Dict[str, Any], route: Optional[str] = None) -> Dict[str, Any]:
        """Update microscope settings."""
        path = f"/api/v2/instrument/settings/{route}" if route else "/api/v2/instrument/settings"
        return await self._client.put(path, json=settings)

    async def get_logs(self) -> str:
        """Fetch the most recent 1MB log buffer from the microscope system."""
        try:
            return (await self._client.get("/api/v2/log")).get("log", "")
        except Exception:
            return (await self._client.get_raw("/api/v2/log")).decode("utf-8", errors="replace")

    async def list_extensions(self) -> List[Dict[str, Any]]:
        """List all active extensions enabled on the microscope server."""
        return await self._client.get("/api/v2/extensions")

    async def list_actions(self) -> List[ActionStatus]:
        """List all recent and active Action tasks."""
        resp = await self._client.get("/api/v2/actions")
        return [ActionStatus.model_validate(a) for a in resp]

    async def get_action(self, task_id: str) -> ActionStatus:
        """Get the current progress and status of a specific Action task."""
        resp = await self._client.get(f"/api/v2/actions/{task_id}")
        return ActionStatus.model_validate(resp)

    async def cancel_action(self, task_id: str) -> ActionStatus:
        """Cancel a running or pending Action task."""
        resp = await self._client.delete(f"/api/v2/actions/{task_id}")
        return ActionStatus.model_validate(resp)
