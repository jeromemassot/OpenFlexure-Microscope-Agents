"""Subprocess manager for running and monitoring the OpenFlexure MCP Server."""

import asyncio
import os
import subprocess
import sys
import threading
import time
from typing import Any, Dict, List, Optional
from openflexure_agent.config import get_settings


class MCPServerManager:
    """Manages the lifecycle of an OpenFlexure MCP server process."""

    def __init__(self):
        self._process: Optional[subprocess.Popen] = None
        self._transport: str = "sse"
        self._port: int = 8000
        self._start_time: Optional[float] = None
        self._logs: List[str] = []
        self._lock = threading.Lock()
        self._log_thread: Optional[threading.Thread] = None

    @property
    def is_running(self) -> bool:
        if self._process is None:
            return False
        return self._process.poll() is None

    def start(self, transport: str = "sse", port: int = 8000, mock_mode: Optional[bool] = None) -> Dict[str, Any]:
        """Start the MCP server process."""
        with self._lock:
            if self.is_running:
                return {
                    "status": "already_running",
                    "pid": self._process.pid,
                    "transport": self._transport,
                    "port": self._port,
                }

            self._logs.clear()
            self._transport = transport
            self._port = port

            settings = get_settings()
            env = os.environ.copy()
            if mock_mode is not None:
                env["OPENFLEXURE_MOCK_MODE"] = "true" if mock_mode else "false"

            cmd = [
                sys.executable,
                "-m",
                "openflexure_agent.mcp.server",
            ]

            # Pass transport and port args if running as CLI
            if transport in ("sse", "streamable-http"):
                # Using our cli arguments
                cmd = [
                    sys.executable,
                    "-c",
                    (
                        f"from openflexure_agent.mcp.server import mcp_server; "
                        f"mcp_server.run(transport='{transport}', port={port})"
                    ),
                ]

            self._append_log(f"Starting MCP Server on transport={transport}, port={port}...")

            try:
                self._process = subprocess.Popen(
                    cmd,
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                )
                self._start_time = time.time()

                # Start background log reader
                def _reader():
                    if self._process and self._process.stdout:
                        for line in iter(self._process.stdout.readline, ""):
                            if line:
                                self._append_log(line.rstrip())
                        self._process.stdout.close()

                self._log_thread = threading.Thread(target=_reader, daemon=True)
                self._log_thread.start()

                # Give it a brief moment to check if it crashed immediately
                time.sleep(0.3)
                if not self.is_running:
                    return {
                        "status": "error",
                        "message": "MCP Server process failed to start. Check logs.",
                        "logs": self._logs[-10:],
                    }

                self._append_log(f"MCP Server started successfully (PID: {self._process.pid})")
                return {
                    "status": "started",
                    "pid": self._process.pid,
                    "transport": self._transport,
                    "port": self._port,
                }
            except Exception as e:
                self._append_log(f"Failed to launch MCP server: {str(e)}")
                return {"status": "error", "message": str(e)}

    def stop(self) -> Dict[str, Any]:
        """Stop the MCP server process."""
        with self._lock:
            if not self.is_running:
                return {"status": "stopped", "message": "Server was not running"}

            self._append_log(f"Stopping MCP Server (PID: {self._process.pid})...")
            try:
                self._process.terminate()
                try:
                    self._process.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    self._process.kill()
                    self._process.wait(timeout=1.0)
                self._append_log("MCP Server stopped.")
                return {"status": "stopped"}
            except Exception as e:
                self._append_log(f"Error terminating MCP server: {str(e)}")
                return {"status": "error", "message": str(e)}

    def get_status(self) -> Dict[str, Any]:
        """Get current status of the MCP server."""
        running = self.is_running
        uptime = (time.time() - self._start_time) if (running and self._start_time) else 0.0
        return {
            "running": running,
            "pid": self._process.pid if running else None,
            "transport": self._transport,
            "port": self._port,
            "uptime_seconds": round(uptime, 1),
            "logs": self._logs[-50:],
        }

    def _append_log(self, msg: str) -> None:
        timestamp = time.strftime("%H:%M:%S")
        self._logs.append(f"[{timestamp}] {msg}")
        if len(self._logs) > 300:
            self._logs = self._logs[-300:]


# Global singleton
_mcp_manager_instance = MCPServerManager()


def get_mcp_manager() -> MCPServerManager:
    return _mcp_manager_instance
