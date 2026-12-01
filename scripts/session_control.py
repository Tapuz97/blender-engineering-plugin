"""Select the live Blender endpoint for a single modeling MCP connection."""
import os
from threading import RLock
from typing import Literal

from headless_session import ensure_session, session_status
from launch_blender_mcp import headless_options, read_settings


class SessionControl:
    def __init__(self, base, settings=None):
        self.base = base
        self._settings = settings
        self._mode = None
        self._endpoint = None
        self._lock = RLock()

    def _configuration(self):
        settings = self._settings if self._settings is not None else read_settings(self.base)
        mode = os.environ.get("BLENDER_ENGINEERING_MODE", settings.get("mode", "interactive"))
        if mode not in ("interactive", "headless"):
            raise ValueError("Set mode to interactive or headless in the Blender Engineering settings")
        return settings, mode

    def _start_headless(self, settings):
        try:
            executable, port = headless_options(self.base, settings)
            return {"status": "ready", **ensure_session(executable, port, self.base)}
        except (OSError, ValueError, RuntimeError) as error:
            raise RuntimeError(
                f"Headless Blender could not start: {error}\n"
                "Check get_blender_session_status and wait for a successful start before using scene tools. "
                "If a Blender window is acceptable, call start_blender_session with mode='interactive'."
            ) from error

    def connection_params(self) -> tuple[str, int]:
        """Resolve the active route on a live call. Tool discovery never starts Blender."""
        with self._lock:
            if self._endpoint is not None:
                return self._endpoint
            settings, configured = self._configuration()
            if configured == "headless":
                session = self._start_headless(settings)
                self._endpoint = ("127.0.0.1", session["port"])
                self._mode = "headless"
                return self._endpoint
            host = os.environ.get("BLENDER_MCP_HOST", "localhost")
            port = int(os.environ.get("BLENDER_MCP_PORT", settings.get("port", 9876)))
            if not 1 <= port <= 65535:
                raise ValueError("Interactive Blender port must be from 1 through 65535")
            return host, port

    def get_blender_session_status(self) -> dict:
        """Inspect the active modeling route, interactive Blender bridge, and managed headless worker even when Blender is offline."""
        from interactive_session import interactive_status

        settings, configured = self._configuration()
        with self._lock:
            active = self._mode or configured
        try:
            _, port = headless_options(self.base, settings)
            headless = session_status(self.base, port)
        except (OSError, ValueError, RuntimeError) as error:
            headless = {"status": "unavailable", "reason": str(error)}
        try:
            interactive = interactive_status(self.base)
        except (OSError, ValueError, RuntimeError) as error:
            interactive = {"status": "unavailable", "reason": str(error)}
        return {"configured_mode": configured, "active_mode": active,
                "interactive": interactive, "headless": headless}

    def show_blender_monitor(self) -> dict:
        """Show the terminal logs and optional live preview for the running Windows headless session."""
        from headless_session import show_monitor

        settings, _ = self._configuration()
        _, port = headless_options(self.base, settings)
        return show_monitor(self.base, port)

    def start_blender_session(self, mode: Literal["configured", "interactive", "headless"] = "configured") -> dict:
        """Start or reuse Blender and route this client's live modeling tools to it. Use interactive to open Blender when headless startup fails or a Blender window is needed."""
        from interactive_session import open_interactive

        with self._lock:
            settings, configured = self._configuration()
            requested = configured if mode == "configured" else mode
            if requested == "headless":
                data = self._start_headless(settings)
                self._endpoint = ("127.0.0.1", data["port"])
                self._mode = requested
            elif requested == "interactive":
                data = open_interactive(self.base)
                # A known Blender window may be waiting for manual bridge activation.
                # A foreign listener or unverifiable response cannot select a route.
                if (data["status"] in ("ready", "starting")
                        or (data["status"] == "needs_attention" and (data.get("pid") or data.get("pids")))):
                    self._endpoint = (data["host"], data["port"])
                    self._mode = requested
            else:
                raise ValueError("Expected configured, interactive or headless mode")
            return {**data, "mode": requested, "configured_mode": configured,
                    "active_mode": self._mode or configured}
