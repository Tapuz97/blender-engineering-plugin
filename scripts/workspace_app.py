"""Local 3D workspace shared by MCP Apps hosts and the loopback browser viewer."""
import os
from pathlib import Path
from threading import RLock, Thread
import time
from typing import Literal

from headless_session import file_lock, has_lease, process_alive, read_json, read_session, write_json
from interactive_session import bridge_request


HTML = Path(__file__).resolve().parents[1] / "app" / "dist" / "index.html"
RESOURCE = "ui://blender-engineering/workspace.html"


class Workspace:
    def __init__(self, control):
        self.control = control
        self._lock = RLock()
        self._summary = {}
        self._legacy_token = None

    def select(self, mode):
        if mode not in ("headless", "interactive"):
            raise ValueError("Select headless or interactive.")
        if mode == "interactive" and os.name != "nt":
            return {"status": "error", "mode": mode,
                    "detail": "Interactive workspace monitoring requires Windows. Use the headless worker here."}
        with self._lock:
            try:
                current = self.control.workspace_route()[0]
                info = self.control.select_workspace_mode(mode)
                if info["status"] != "ready":
                    return {"status": "error", "mode": current,
                            "detail": info.get("detail", "Blender is still starting. Try again.")}
                return {"status": "starting", "mode": mode}
            except (OSError, ValueError, RuntimeError) as error:
                return {"status": "error", "mode": mode, "detail": str(error)}

    def state(self, since=""):
        with self._lock:
            mode = "headless"
            try:
                mode, directory, port = self.control.workspace_route()
                session = read_session(directory)
                if not session or session["port"] != port or not process_alive(session["pid"]):
                    return {"status": "offline", "mode": mode}
                token = session["token"]
                if mode == "headless" and not has_lease(directory, token):
                    return {"status": "offline", "mode": mode}
                if mode == "interactive" and not (directory / f"{token}.ready").exists():
                    return {"status": "offline", "mode": mode}
                ready = read_json(directory / f"{token}.ready")
                if (ready["pid"], ready["port"]) != (session["pid"], port):
                    return {"status": "offline", "mode": mode}
                if not ready.get("workspace_protocol"):
                    if mode != "headless":
                        return {"status": "error", "mode": mode,
                                "detail": "Reconnect the Blender UI bridge with the updated plugin."}
                    self._refresh_legacy(directory, session)
                else:
                    (directory / f"{token}.workspace-enabled").touch()
                revision = (directory / f"{token}.workspace-revision").read_text(encoding="ascii").strip()
                if (since == revision and self._summary.get("revision") == revision
                        and self._summary.get("mode") == mode):
                    return dict(self._summary, mode=mode)
                frame = read_json(directory / f"{token}.workspace.json")
                if frame["revision"] != revision:
                    return {"status": "starting", "mode": mode}
                frame["mode"] = mode
                # Only the current frame is read, and geometry never goes into model-visible content.
                self._summary = {key: value for key, value in frame.items() if key != "objects"}
                return frame
            except FileNotFoundError:
                return {"status": "starting", "mode": mode}
            except (KeyError, OSError, RuntimeError, ValueError) as error:
                return {"status": "error", "mode": mode, "detail": str(error)}

    def _refresh_legacy(self, directory, session):
        """Read a pre-0.7 worker in place without closing a potentially unsaved project."""
        token = session["token"]
        # Older workers count the local extraction as a request. Share the
        # receipt so two open clients never trigger one another indefinitely.
        with file_lock(directory / "manager.lock", timeout=30):
            if read_session(directory) != session:
                raise RuntimeError("The Blender session changed. Reconnect the viewer.")
            (directory / f"{token}.workspace-enabled").touch()
            if self._legacy_token != token:
                Thread(target=_expire_legacy, args=(directory, token), daemon=True).start()
                self._legacy_token = token
            info = read_json(directory / f"{token}.monitor.json")
            receipt = directory / f"{token}.workspace-legacy"
            if info["status"] != "ready":
                return
            if (receipt.exists() and read_json(receipt) == info["requests"]
                    and (directory / f"{token}.workspace.json").exists()
                    and (directory / f"{token}.workspace-revision").exists()):
                return
            self._legacy_frame(directory, session, info)
            write_json(receipt, info["requests"] + 1)

    @staticmethod
    def _legacy_frame(directory, session, info):
        token = session["token"]
        script = Path(__file__).with_name("workspace_geometry.py").resolve()
        code = (
            "import os, runpy, bpy\nfrom pathlib import Path\n"
            f"if os.getpid() != {session['pid']} or not bpy.app.background or "
            f"os.environ.get('BLENDER_ENGINEERING_SESSION_TOKEN') != {token!r}:\n"
            "    raise RuntimeError('The Blender worker changed.')\n"
            f"publisher = runpy.run_path({str(script)!r})['WorkspacePublisher']\n"
            f"publisher(Path({str(directory)!r}), {token!r}).refresh({info['requests']})\n"
            "result = {}"
        )
        bridge_request("127.0.0.1", session["port"], code, timeout=25)


def _expire_legacy(directory, token):
    marker = directory / f"{token}.workspace-enabled"
    while directory.exists():
        time.sleep(15)
        try:
            with file_lock(directory / "manager.lock"):
                alive = has_lease(directory, token)
                if not alive or (marker.exists() and time.time() - marker.stat().st_mtime > 15):
                    (directory / f"{token}.workspace.json").unlink(missing_ok=True)
                    for suffix in ("legacy", "revision", "enabled"):
                        (directory / f"{token}.workspace-{suffix}").unlink(missing_ok=True)
                if not alive:
                    return
        except OSError:
            continue


def register_workspace(server, control):
    from mcp.types import CallToolResult, ToolAnnotations
    from workspace_browser import Browser

    workspace = Workspace(control)
    browser = Browser(workspace, HTML)
    read_only = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
    local_action = ToolAnnotations(destructiveHint=False, openWorldHint=False)
    app_only = {"ui": {"visibility": ["app"]}}

    @server.resource(RESOURCE, name="Blender workspace", mime_type="text/html;profile=mcp-app",
                     meta={"ui": {"prefersBorder": False, "preferredDisplayMode": "fullscreen",
                                  "csp": {"connectDomains": [], "resourceDomains": []}}})
    def workspace_html() -> str:
        return HTML.read_text(encoding="utf-8")

    @server.tool(title="Blender workspace", annotations=read_only,
                 meta={"ui": {"resourceUri": RESOURCE},
                       "openai/ui": {"entrypoints": [{"type": "thread"}]}})
    def open_blender_workspace() -> str:
        """Show the live local 3D workspace. Use the browser tool in terminal clients."""
        return "Blender workspace ready. If no panel appears, use open_blender_workspace_in_browser."

    @server.tool(title="Open Blender workspace in browser", annotations=local_action)
    def open_blender_workspace_in_browser() -> str:
        """Open the same local 3D view in the default browser for clients without embedded MCP Apps."""
        browser.open()
        return "Opened the local Blender workspace in your browser."

    @server.tool(annotations=read_only, meta=app_only)
    def blender_workspace_state(since: str = "") -> CallToolResult:
        """Read the current workspace revision for the viewer."""
        return CallToolResult(content=[], _meta={"workspace": workspace.state(since)})

    @server.tool(annotations=local_action, meta=app_only)
    def blender_workspace_mode(mode: Literal["headless", "interactive"]) -> CallToolResult:
        """Start or select the requested local session from the viewer."""
        return CallToolResult(content=[], _meta={"workspace": workspace.select(mode)})
