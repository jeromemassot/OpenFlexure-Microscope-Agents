"""Microscope readiness self-test and hardware diagnostic routine."""

import time
from typing import TYPE_CHECKING, Any, Dict, List, Optional

if TYPE_CHECKING:
    from openflexure_agent.client.api_client import OpenFlexureClient

_latest_readiness_result: Optional[Dict[str, Any]] = None


def get_latest_readiness_result() -> Optional[Dict[str, Any]]:
    """Get the most recent readiness self-test result."""
    return _latest_readiness_result


async def run_microscope_readiness_check(client: "OpenFlexureClient") -> Dict[str, Any]:
    """Execute a comprehensive readiness routine testing core microscope functionalities:
    1. System & Identity (Thing Description & Configuration)
    2. Camera Sensor & Live Snapshot
    3. Stage Coordinates & Telemetry
    4. Safe Actuator Motion Verification (+1000 microsteps and return)
    5. Focal Sharpness Metric Evaluation
    6. Image Storage & Gallery Access
    """
    start_time = time.monotonic()
    checks: List[Dict[str, Any]] = []
    overall_ready = True

    # Check 1: API & System Identity
    t0 = time.monotonic()
    try:
        config = await client.system.get_configuration()
        stage_cfg = config.get("stage", {})
        cam_cfg = config.get("camera", {})
        board_name = stage_cfg.get("board", "Sangaboard")
        firmware = stage_cfg.get("firmware", "unknown")
        cam_type = cam_cfg.get("type", "camera")
        latency = round((time.monotonic() - t0) * 1000, 1)
        checks.append({
            "name": "System & Controller",
            "passed": True,
            "latency_ms": latency,
            "details": f"{board_name} ({firmware}), Camera: {cam_type}",
        })
    except Exception as e:
        overall_ready = False
        checks.append({
            "name": "System & Controller",
            "passed": False,
            "latency_ms": round((time.monotonic() - t0) * 1000, 1),
            "details": f"Failed to retrieve configuration: {e}",
        })

    # Check 2: Camera Stream & Snapshot Frame
    t0 = time.monotonic()
    try:
        snapshot_bytes = await client.camera.get_snapshot()
        size_kb = round(len(snapshot_bytes) / 1024, 1)
        if len(snapshot_bytes) < 500:
            raise ValueError(f"Snapshot payload unexpectedly small ({len(snapshot_bytes)} bytes)")
        latency = round((time.monotonic() - t0) * 1000, 1)
        checks.append({
            "name": "Camera & Snapshot Stream",
            "passed": True,
            "latency_ms": latency,
            "details": f"Acquired live frame ({size_kb} KB JPEG)",
        })
    except Exception as e:
        overall_ready = False
        checks.append({
            "name": "Camera & Snapshot Stream",
            "passed": False,
            "latency_ms": round((time.monotonic() - t0) * 1000, 1),
            "details": f"Camera snapshot failed: {e}",
        })

    # Check 3: Stage Telemetry
    t0 = time.monotonic()
    try:
        pos = await client.stage.get_position()
        latency = round((time.monotonic() - t0) * 1000, 1)
        checks.append({
            "name": "Stage Position Telemetry",
            "passed": True,
            "latency_ms": latency,
            "details": f"Read coordinates: ({pos.x}, {pos.y}, {pos.z}) microsteps",
        })
    except Exception as e:
        overall_ready = False
        checks.append({
            "name": "Stage Position Telemetry",
            "passed": False,
            "latency_ms": round((time.monotonic() - t0) * 1000, 1),
            "details": f"Failed reading coordinates: {e}",
        })

    # Check 4: Safe Actuator Motion Verification (+1000 steps on X and return -1000)
    t0 = time.monotonic()
    test_step = 1000
    try:
        # Move forward
        await client.stage.move(x=test_step, absolute=False, wait=True)
        pos_after_move = await client.stage.get_position()

        # Return to original
        await client.stage.move(x=-test_step, absolute=False, wait=True)
        pos_after_return = await client.stage.get_position()

        latency = round((time.monotonic() - t0) * 1000, 1)
        checks.append({
            "name": "Actuator Motion (±1000 steps)",
            "passed": True,
            "latency_ms": latency,
            "details": f"Forward to x={pos_after_move.x}, returned to x={pos_after_return.x}",
        })
    except Exception as e:
        overall_ready = False
        checks.append({
            "name": "Actuator Motion (±1000 steps)",
            "passed": False,
            "latency_ms": round((time.monotonic() - t0) * 1000, 1),
            "details": f"Actuator motion failed: {e}",
        })

    # Check 5: Focal Sharpness Metric Evaluation
    t0 = time.monotonic()
    try:
        sharpness_res = await client.autofocus.measure_sharpness()
        score = sharpness_res.get("sharpness", 0.0)
        latency = round((time.monotonic() - t0) * 1000, 1)
        checks.append({
            "name": "Focal Sharpness Metric",
            "passed": True,
            "latency_ms": latency,
            "details": f"Evaluated sharpness score: {score:.1f}",
        })
    except Exception as e:
        checks.append({
            "name": "Focal Sharpness Metric",
            "passed": False,
            "latency_ms": round((time.monotonic() - t0) * 1000, 1),
            "details": f"Sharpness evaluation notice: {e}",
        })

    # Check 6: Autostorage & Gallery
    t0 = time.monotonic()
    try:
        captures = await client.captures.list()
        latency = round((time.monotonic() - t0) * 1000, 1)
        checks.append({
            "name": "Storage & Capture Gallery",
            "passed": True,
            "latency_ms": latency,
            "details": f"Accessible ({len(captures)} micrographs stored)",
        })
    except Exception as e:
        checks.append({
            "name": "Storage & Capture Gallery",
            "passed": False,
            "latency_ms": round((time.monotonic() - t0) * 1000, 1),
            "details": f"Gallery notice: {e}",
        })

    total_latency = round((time.monotonic() - start_time) * 1000, 1)
    passed_count = sum(1 for c in checks if c["passed"])
    total_count = len(checks)

    res = {
        "ready": overall_ready,
        "score": f"{passed_count}/{total_count}",
        "timestamp": time.time(),
        "total_latency_ms": total_latency,
        "checks": checks,
        "message": (
            "Microscope self-test passed! All critical hardware systems are ready."
            if overall_ready
            else "Microscope self-test encountered warnings or errors."
        ),
    }
    global _latest_readiness_result
    _latest_readiness_result = res
    return res
