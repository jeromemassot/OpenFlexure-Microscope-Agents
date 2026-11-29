"""ZipBuilder client for batch packaging and downloading captures."""

from typing import TYPE_CHECKING, Any, Dict, List, Optional

from openflexure_agent.client.models import ActionStatus, ZipObject

if TYPE_CHECKING:
    from openflexure_agent.client.api_client import OpenFlexureClient


class ZipBuilderClient:
    """Creates and downloads compressed zip archives of captures."""

    def __init__(self, client: "OpenFlexureClient"):
        self._client = client
        self._prefix = "/api/v2/extensions/org.openflexure.zipbuilder"

    async def build(
        self,
        captures: Optional[List[str]] = None,
        wait: bool = True,
        timeout: Optional[float] = None,
    ) -> ActionStatus:
        """Build a zip file containing specified captures (or all if none specified)."""
        payload = {"captures": captures} if captures else {}
        resp = await self._client.post(f"{self._prefix}/build", json=payload)
        action = ActionStatus.model_validate(resp)
        if wait and action.status != "completed":
            return await self._client.wait_for_action(action.id, timeout=timeout)
        return action

    async def list_zips(self) -> List[ZipObject]:
        """List all zip archive sessions currently available on the device."""
        resp = await self._client.get(f"{self._prefix}/get")
        return [ZipObject.model_validate(z) for z in resp]

    async def download_zip(self, session_id: str) -> bytes:
        """Download a zip archive by session ID."""
        return await self._client.get_raw(f"{self._prefix}/get/{session_id}")

    async def delete_zip(self, session_id: str) -> Dict[str, Any]:
        """Delete a zip archive by session ID."""
        return await self._client.delete(f"{self._prefix}/get/{session_id}")
