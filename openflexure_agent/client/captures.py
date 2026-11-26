"""Captures client for managing microscope image gallery, downloads, and metadata."""

from typing import TYPE_CHECKING, Any, Dict, List, Optional
from urllib.parse import urlparse
from openflexure_agent.client.models import CaptureMetadata

if TYPE_CHECKING:
    from openflexure_agent.client.api_client import OpenFlexureClient


class CapturesClient:
    """Manages stored image captures, tags, annotations, and downloads."""

    def __init__(self, client: "OpenFlexureClient"):
        self._client = client

    async def list(self) -> List[CaptureMetadata]:
        """List all image captures stored on the microscope device."""
        resp = await self._client.get("/api/v2/captures")
        return [CaptureMetadata.model_validate(item) for item in resp]

    async def get(self, capture_id: str) -> CaptureMetadata:
        """Get metadata details of a single image capture."""
        resp = await self._client.get(f"/api/v2/captures/{capture_id}")
        return CaptureMetadata.model_validate(resp)

    async def delete(self, capture_id: str) -> Dict[str, Any]:
        """Delete an image capture from microscope storage."""
        try:
            return await self._client.delete(f"/api/v2/captures/{capture_id}")
        except Exception:
            return await self._client.delete(f"/api/v2/captures/{capture_id}/")

    async def download(
        self,
        capture_id: str,
        filename: str,
        download_url: Optional[str] = None,
    ) -> bytes:
        """Download raw image file bytes for a specific capture."""
        if download_url and isinstance(download_url, str):
            parsed = urlparse(download_url)
            target_path = parsed.path if parsed.scheme else download_url
            try:
                return await self._client.get_raw(target_path)
            except Exception:
                pass

        try:
            return await self._client.get_raw(f"/api/v2/captures/{capture_id}/download/{filename}")
        except Exception:
            alt_name = filename if filename.endswith(".jpeg") else f"{filename}.jpeg"
            return await self._client.get_raw(f"/api/v2/captures/{capture_id}/download/{alt_name}")

    async def get_annotations(self, capture_id: str) -> Dict[str, Any]:
        """Get annotations associated with an image capture."""
        return await self._client.get(f"/api/v2/captures/{capture_id}/annotations")

    async def update_annotations(self, capture_id: str, annotations: Dict[str, Any]) -> Dict[str, Any]:
        """Update or add annotations for an image capture."""
        return await self._client.put(f"/api/v2/captures/{capture_id}/annotations", json=annotations)

    async def get_tags(self, capture_id: str) -> List[str]:
        """Get tags assigned to an image capture."""
        return await self._client.get(f"/api/v2/captures/{capture_id}/tags")

    async def add_tags(self, capture_id: str, tags: List[str]) -> List[str]:
        """Add tags to an image capture."""
        return await self._client.put(f"/api/v2/captures/{capture_id}/tags", json=tags)

    async def delete_tags(self, capture_id: str, tags: List[str]) -> List[str]:
        """Delete tags from an image capture."""
        return await self._client.http.request(
            "DELETE",
            f"/api/v2/captures/{capture_id}/tags",
            json=tags,
        ).json()
