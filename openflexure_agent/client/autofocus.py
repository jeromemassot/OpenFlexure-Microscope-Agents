"""Autofocus client for OpenFlexure autofocus routines and sharpness analysis."""

from typing import TYPE_CHECKING, Any, Dict, List, Optional, Union

from openflexure_agent.client.models import (
    ActionStatus,
    AutofocusInput,
    FastAutofocusInput,
    FastUpDownUpAutofocusInput,
    MoveAndMeasureInput,
    SettlingTimeInput,
)

if TYPE_CHECKING:
    from openflexure_agent.client.api_client import OpenFlexureClient


class AutofocusClient:
    """Controls OpenFlexure autofocus extensions and image sharpness measurement."""

    def __init__(self, client: "OpenFlexureClient"):
        self._client = client
        self._prefix = "/api/v2/extensions/org.openflexure.autofocus"

    async def autofocus(
        self,
        dz: Union[List[int], int] = 50,
        wait: bool = True,
        timeout: Optional[float] = None,
    ) -> ActionStatus:
        """Run standard autofocus routine."""
        if isinstance(dz, (int, float)):
            step = int(dz)
            dz_val = list(range(-step * 3, step * 4, step))
        else:
            dz_val = dz
        payload = AutofocusInput(dz=dz_val).model_dump()
        resp = await self._client.post(f"{self._prefix}/autofocus", json=payload)
        action = ActionStatus.model_validate(resp)
        if wait and action.status != "completed":
            return await self._client.wait_for_action(action.id, timeout=timeout)
        return action

    async def fast_autofocus(
        self,
        dz: int = 50,
        wait: bool = True,
        timeout: Optional[float] = None,
    ) -> ActionStatus:
        """Run fast down-up-down-up autofocus routine."""
        payload = FastAutofocusInput(dz=dz).model_dump()
        resp = await self._client.post(f"{self._prefix}/fast_autofocus", json=payload)
        action = ActionStatus.model_validate(resp)
        if wait and action.status != "completed":
            return await self._client.wait_for_action(action.id, timeout=timeout)
        return action

    async def fast_up_down_up_autofocus(
        self,
        dz: int = 50,
        backlash: int = 20,
        initial_move_up: int = 100,
        target_z: Optional[int] = None,
        wait: bool = True,
        timeout: Optional[float] = None,
    ) -> ActionStatus:
        """Run fast up-down-up autofocus routine with closed-loop feedback."""
        payload = FastUpDownUpAutofocusInput(
            dz=dz,
            backlash=backlash,
            initial_move_up=initial_move_up,
            target_z=target_z,
        ).model_dump(exclude_none=True)
        resp = await self._client.post(f"{self._prefix}/fast_up_down_up_autofocus", json=payload)
        action = ActionStatus.model_validate(resp)
        if wait and action.status != "completed":
            return await self._client.wait_for_action(action.id, timeout=timeout)
        return action

    async def measure_sharpness(self) -> Dict[str, Any]:
        """Measure current sharpness score directly from live MJPEG camera stream."""
        return await self._client.post(f"{self._prefix}/measure_sharpness")

    async def move_and_measure(
        self,
        dz: int = 50,
        wait: bool = True,
    ) -> ActionStatus:
        """Move stage in Z and measure dynamic sharpness during the move."""
        payload = MoveAndMeasureInput(dz=dz).model_dump()
        resp = await self._client.post(f"{self._prefix}/move_and_measure", json=payload)
        action = ActionStatus.model_validate(resp)
        if wait and action.status != "completed":
            return await self._client.wait_for_action(action.id)
        return action

    async def measure_settling_time(
        self,
        delay: float = 0.5,
        dz: int = 50,
        wait: bool = True,
    ) -> ActionStatus:
        """Perform a Z move and monitor sharpness settling time."""
        payload = SettlingTimeInput(delay=delay, dz=dz).model_dump()
        resp = await self._client.post(f"{self._prefix}/measure_settling_time", json=payload)
        action = ActionStatus.model_validate(resp)
        if wait and action.status != "completed":
            return await self._client.wait_for_action(action.id)
        return action
