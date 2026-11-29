"""Storage client for autostorage location configuration."""

from typing import TYPE_CHECKING, Any, Dict, List

if TYPE_CHECKING:
    from openflexure_agent.client.api_client import OpenFlexureClient


class StorageClient:
    """Manages microscope autostorage paths and storage target locations."""

    def __init__(self, client: "OpenFlexureClient"):
        self._client = client
        self._prefix = "/api/v2/extensions/org.openflexure.autostorage"

    async def list_locations(self) -> List[Dict[str, Any]]:
        """List all available storage locations on the device (internal SD, USB drives, etc.)."""
        return await self._client.get(f"{self._prefix}/list-locations")

    async def get_current_location(self) -> Dict[str, Any]:
        """Get the current active storage location for captures."""
        return await self._client.get(f"{self._prefix}/location")

    async def set_location(self, location_id: str) -> Dict[str, Any]:
        """Set active capture storage location by location ID."""
        return await self._client.post(f"{self._prefix}/location", json={"location": location_id})

    async def set_location_from_title(self, title: str) -> Dict[str, Any]:
        """Set storage directory naming pattern from sample/experiment title."""
        return await self._client.post(f"{self._prefix}/location-from-title", json={"title": title})
