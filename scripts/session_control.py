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
        self._headless_pid = None
        self._lock = RLock()

    def _configuration(self):
        settings = self._settings if self._settings is not None else read_settings(self.base)
        mode = os.environ.get("BLENDER_ENGINEERING_MODE", settings.get("mode", "headless"))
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
                if self._mode == "interactive":
                    self._ensure_interactive_monitor(*self._endpoint)
                return self._endpoint
            settings, configured = self._configuration()
            if configured == "headless":
                session = self._start_headless(settings)
                self._endpoint = ("127.0.0.1", session["port"])
                self._mode = "headless"
                self._headless_pid = session["pid"]
                return self._endpoint
            host = os.environ.get("BLENDER_MCP_HOST", "localhost")
            port = int(os.environ.get("BLENDER_MCP_PORT", settings.get("port", 9876)))
            if not 1 <= port <= 65535:
                raise ValueError("Interactive Blender port must be from 1 through 65535")
            if os.name == "nt" and host in ("127.0.0.1", "localhost"):
                session = self.start_blender_session(mode="interactive")
                if session["status"] != "ready":
                    raise ConnectionError(session.get("detail", "The interactive Blender bridge is not ready."))
            return host, port

    def _ensure_interactive_monitor(self, host, port):
        if os.name == "nt" and host in ("127.0.0.1", "localhost"):
            from interactive_session import ensure_interactive_monitor
            ensure_interactive_monitor(self.base, host, port)

    def workspace_route(self):
        """Inspect the selected local route without launching Blender or polling its socket."""
        with self._lock:
            settings, configured = self._configuration()
            mode = self._mode or configured
            if self._endpoint:
                host, port = self._endpoint
            elif mode == "headless":
                host = "127.0.0.1"
                port = int(os.environ.get("BLENDER_ENGINEERING_HEADLESS_PORT", settings.get("headless_port", 9877)))
            else:
                host = os.environ.get("BLENDER_MCP_HOST", "localhost")
                port = int(os.environ.get("BLENDER_MCP_PORT", settings.get("port", 9876)))
            if host not in ("localhost", "127.0.0.1") or not 1 <= port <= 65535:
                raise ValueError("The 3D workspace requires a local Blender session.")
            return mode, self.base / f"{mode}-{port}", port

    def select_workspace_mode(self, mode):
        """A new viewer can adopt a live worker, but must never silently replace it."""
        with self._lock:
            if self._mode is None and mode == "interactive":
                current, _, port = self.workspace_route()
                if current == "headless":
                    worker = session_status(self.base, port)
                    if worker["status"] == "ready":
                        self._mode = "headless"
                        self._endpoint = ("127.0.0.1", port)
                        self._headless_pid = worker["pid"]
                    elif worker["status"] == "starting":
                        raise RuntimeError("Wait for headless Blender to finish starting.")
            return self.start_blender_session(mode)

    def get_blender_session_status(self) -> dict:
        """Inspect the active modeling route, interactive Blender bridge, and managed headless worker even when Blender is offline."""
        from interactive_session import interactive_status

        settings, configured = self._configuration()
        with self._lock:
            active = self._mode or configured
            ui_endpoint = self._endpoint if self._mode == "interactive" else None
        try:
            _, port = headless_options(self.base, settings)
            headless = session_status(self.base, port)
        except (OSError, ValueError, RuntimeError) as error:
            headless = {"status": "unavailable", "reason": str(error)}
        try:
            interactive = interactive_status(self.base, endpoint=ui_endpoint)
        except (OSError, ValueError, RuntimeError) as error:
            interactive = {"status": "unavailable", "reason": str(error)}
        return {"configured_mode": configured, "active_mode": active,
                "interactive": interactive, "headless": headless}

    def show_blender_monitor(self) -> dict:
        """Restore the Windows monitor for this client's active Blender mode."""
        from headless_session import show_monitor
        from interactive_session import show_interactive_monitor

        settings, configured = self._configuration()
        with self._lock:
            if (self._mode or configured) == "interactive":
                return show_interactive_monitor(self.base, endpoint=self._endpoint)
        _, port = headless_options(self.base, settings)
        return show_monitor(self.base, port)

    def start_blender_session(self, mode: Literal["configured", "interactive", "headless"] = "configured",
                              blend_file: str | None = None, use_open_window: bool = False) -> dict:
        """Start or reuse Blender (headless by default). Interactive shows this client's working model in Blender's UI. Pass blend_file for a specific saved project, or use_open_window=true to work in the existing UI scene instead. These options apply to interactive mode."""
        from interactive_session import open_interactive, interactive_status, reveal_window, with_monitor

        with self._lock:
            settings, configured = self._configuration()
            requested = configured if mode == "configured" else mode
            if (blend_file is not None or use_open_window) and requested != "interactive":
                raise ValueError("blend_file and use_open_window require interactive mode.")
            if blend_file is not None and use_open_window:
                raise ValueError("Choose a saved blend_file or the existing UI scene.")
            if requested == "headless":
                data = self._start_headless(settings)
                self._endpoint = ("127.0.0.1", data["port"])
                self._mode = requested
                self._headless_pid = data["pid"]
            elif requested == "interactive":
                transferring = self._mode == "headless" and not use_open_window
                if blend_file is not None:
                    from interactive_handoff import open_display_file
                    current = (interactive_status(self.base, endpoint=self._endpoint)
                               if self._mode == "interactive" else None)
                    data = open_display_file(self.base, blend_file, identified=current)
                elif transferring:
                    from scene_handoff import transfer
                    worker = session_status(self.base, self._endpoint[1])
                    if worker.get("status") != "ready" or worker.get("pid") != self._headless_pid:
                        raise RuntimeError("The selected headless worker changed or stopped. Specify the saved "
                                           "blend_file to display or select the intended headless worker again.")
                    data = transfer(self.base, worker)
                elif self._mode == "interactive" and not use_open_window:
                    data = with_monitor(self.base, interactive_status(self.base, endpoint=self._endpoint))
                else:
                    data = open_interactive(self.base)
                # A known Blender window may be waiting for manual bridge activation.
                # A foreign listener or unverifiable response cannot select a route.
                pending_ui = (not transferring and blend_file is None and
                              (data["status"] == "starting" or
                               (data["status"] == "needs_attention" and (data.get("pid") or data.get("pids")))))
                if data["status"] == "ready" or pending_ui:
                    self._endpoint = (data["host"], data["port"])
                    self._mode = requested
                if data["status"] == "ready":
                    reveal_window(data["pid"])
            else:
                raise ValueError("Expected configured, interactive or headless mode")
            return {**data, "mode": requested, "configured_mode": configured,
                    "active_mode": self._mode or configured}
