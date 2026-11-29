"""Base HTTP API client for OpenFlexure Microscope."""

import asyncio
import time
from typing import Any, Dict, Optional

import httpx

from openflexure_agent.client.models import ActionStatus
from openflexure_agent.config import Settings, get_settings


class OpenFlexureAPIError(Exception):
    """Exception raised when an OpenFlexure API request fails."""

    def __init__(self, message: str, status_code: Optional[int] = None, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.status_code = status_code
        self.details = details or {}


class ActionTimeoutError(OpenFlexureAPIError):
    """Raised when an action takes longer than the allowed timeout."""


class ActionExecutionError(OpenFlexureAPIError):
    """Raised when an action finishes with an error status."""


_shared_mock_app = None


def get_shared_mock_app():
    global _shared_mock_app
    if _shared_mock_app is None:
        from openflexure_agent.mock.mock_server import create_mock_app
        _shared_mock_app = create_mock_app()
    return _shared_mock_app


class OpenFlexureClient:
    """HTTP API Client for interacting with the OpenFlexure Microscope server."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        timeout: Optional[float] = None,
        action_timeout: Optional[float] = None,
        poll_interval: Optional[float] = None,
        settings: Optional[Settings] = None,
    ):
        self.settings = settings or get_settings()
        self.base_url = (base_url or self.settings.base_url).rstrip("/")
        self.timeout = timeout or self.settings.timeout_seconds
        self.action_timeout = action_timeout or self.settings.action_timeout_seconds
        self.poll_interval = poll_interval or self.settings.action_poll_interval_seconds

        # HTTP client instances
        self._async_client: Optional[httpx.AsyncClient] = None
        self._sync_client: Optional[httpx.Client] = None

        # Subsystems initialized lazily
        from openflexure_agent.client.autofocus import AutofocusClient
        from openflexure_agent.client.camera import CameraClient
        from openflexure_agent.client.captures import CapturesClient
        from openflexure_agent.client.mapping import MappingClient
        from openflexure_agent.client.scan import ScanClient
        from openflexure_agent.client.stage import StageClient
        from openflexure_agent.client.storage import StorageClient
        from openflexure_agent.client.system import SystemClient
        from openflexure_agent.client.zipbuilder import ZipBuilderClient

        self.stage = StageClient(self)
        self.camera = CameraClient(self)
        self.autofocus = AutofocusClient(self)
        self.mapping = MappingClient(self)
        self.scan = ScanClient(self)
        self.captures = CapturesClient(self)
        self.storage = StorageClient(self)
        self.zipbuilder = ZipBuilderClient(self)
        self.system = SystemClient(self)

    @property
    def http(self) -> httpx.AsyncClient:
        """Get or initialize async httpx client."""
        if self._async_client is None or self._async_client.is_closed:
            if self.settings.mock_mode:
                self._async_client = httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=get_shared_mock_app()),
                    base_url="http://test",
                    timeout=httpx.Timeout(self.timeout, connect=5.0),
                    headers={"Accept": "application/json"},
                    follow_redirects=True,
                )
            else:
                self._async_client = httpx.AsyncClient(
                    base_url=self.base_url,
                    timeout=httpx.Timeout(self.timeout, connect=5.0),
                    headers={"Accept": "application/json"},
                    follow_redirects=True,
                )
        return self._async_client

    @property
    def sync_http(self) -> httpx.Client:
        """Get or initialize sync httpx client."""
        if self._sync_client is None or self._sync_client.is_closed:
            self._sync_client = httpx.Client(
                base_url=self.base_url,
                timeout=httpx.Timeout(self.timeout, connect=5.0),
                headers={"Accept": "application/json"},
                follow_redirects=True,
            )
        return self._sync_client

    async def aclose(self) -> None:
        """Close async client resources."""
        if self._async_client is not None and not self._async_client.is_closed:
            await self._async_client.aclose()

    def close(self) -> None:
        """Close sync client resources."""
        if self._sync_client is not None and not self._sync_client.is_closed:
            self._sync_client.close()

    async def __aenter__(self) -> "OpenFlexureClient":
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.aclose()

    # --- HTTP primitives ---

    async def get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Any:
        """Execute async GET request."""
        try:
            resp = await self.http.get(path, params=params)
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as e:
            raise OpenFlexureAPIError(
                f"HTTP {e.response.status_code} error on GET {path}: {e.response.text}",
                status_code=e.response.status_code,
            ) from e
        except httpx.RequestError as e:
            raise OpenFlexureAPIError(f"Connection error on GET {path}: {str(e)}") from e

    async def get_raw(self, path: str, params: Optional[Dict[str, Any]] = None) -> bytes:
        """Execute async GET returning raw bytes (e.g. for images/zips)."""
        try:
            resp = await self.http.get(
                path,
                params=params,
                headers={
                    "Accept": "image/jpeg, application/octet-stream, */*",
                    "Cache-Control": "no-cache, no-store, must-revalidate",
                    "Pragma": "no-cache",
                },
            )
            resp.raise_for_status()
            return resp.content
        except httpx.HTTPStatusError as e:
            raise OpenFlexureAPIError(
                f"HTTP {e.response.status_code} error on GET {path}: {e.response.text}",
                status_code=e.response.status_code,
            ) from e
        except httpx.RequestError as e:
            raise OpenFlexureAPIError(f"Connection error on GET {path}: {str(e)}") from e

    async def post(self, path: str, json: Optional[Dict[str, Any]] = None) -> Any:
        """Execute async POST request."""
        try:
            resp = await self.http.post(path, json=json or {})
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as e:
            raise OpenFlexureAPIError(
                f"HTTP {e.response.status_code} error on POST {path}: {e.response.text}",
                status_code=e.response.status_code,
            ) from e
        except httpx.RequestError as e:
            raise OpenFlexureAPIError(f"Connection error on POST {path}: {str(e)}") from e

    async def put(self, path: str, json: Optional[Dict[str, Any]] = None) -> Any:
        """Execute async PUT request."""
        try:
            resp = await self.http.put(path, json=json or {})
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as e:
            raise OpenFlexureAPIError(
                f"HTTP {e.response.status_code} error on PUT {path}: {e.response.text}",
                status_code=e.response.status_code,
            ) from e
        except httpx.RequestError as e:
            raise OpenFlexureAPIError(f"Connection error on PUT {path}: {str(e)}") from e

    async def delete(self, path: str, json: Optional[Any] = None) -> Any:
        """Execute async DELETE request."""
        try:
            if json is not None:
                resp = await self.http.request("DELETE", path, json=json)
            else:
                resp = await self.http.delete(path)
            resp.raise_for_status()
            if resp.content:
                try:
                    return resp.json()
                except ValueError:
                    return {"status": "deleted"}
            return {"status": "deleted"}
        except httpx.HTTPStatusError as e:
            raise OpenFlexureAPIError(
                f"HTTP {e.response.status_code} error on DELETE {path}: {e.response.text}",
                status_code=e.response.status_code,
            ) from e
        except httpx.RequestError as e:
            raise OpenFlexureAPIError(f"Connection error on DELETE {path}: {str(e)}") from e

    # --- Asynchronous Action Tracking ---

    async def wait_for_action(
        self,
        task_id: str,
        timeout: Optional[float] = None,
        poll_interval: Optional[float] = None,
    ) -> ActionStatus:
        """Poll /api/v2/actions/{task_id} until it completes, errors, or times out."""
        max_timeout = timeout or self.action_timeout
        interval = poll_interval or self.poll_interval
        start_time = time.monotonic()

        while True:
            data = await self.get(f"/api/v2/actions/{task_id}")
            action = ActionStatus.model_validate(data)

            if action.status == "completed":
                return action
            elif action.status in ("error", "cancelled"):
                raise ActionExecutionError(
                    f"Action {task_id} failed with status '{action.status}'. Log: {action.log}",
                    details={"action": action.model_dump()},
                )

            if time.monotonic() - start_time > max_timeout:
                raise ActionTimeoutError(
                    f"Action {task_id} timed out after {max_timeout:.1f}s (last status: {action.status})"
                )

            await asyncio.sleep(interval)
