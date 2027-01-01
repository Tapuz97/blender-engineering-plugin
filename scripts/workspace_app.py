"""Local 3D workspace shared by MCP Apps hosts and the loopback browser viewer."""
from base64 import b64encode
import os
from pathlib import Path
from threading import RLock, Thread
import time
from typing import Literal

from headless_session import file_lock, has_lease, process_alive, read_json, read_session, write_json
from interactive_activity import read_activity
from worker_log import read_terminal_log


HTML = Path(__file__).resolve().parents[1] / "app" / "dist" / "index.html"
RESOURCE = "ui://blender-engineering/workspace.html"
PANEL_TITLE = "Blender Engineering"


class _WorkspaceReader:
    """Read one selected route under a lock without calling Blender for each frame."""

    def __init__(self, route, *, identity=None, legacy=None):
        self._route = route
        self._identity = identity
        self._legacy = legacy
        self._lock = RLock()
        self._summary = {}
        self._token = None

    def state(self, since="", view="preview"):
        if view not in ("logs", "preview", "split"):
            raise ValueError("Unknown workspace view.")
        with self._lock:
            mode = "headless"
            try:
                mode, directory, port = self._route()
                offline = {"status": "offline", "mode": mode}
                session = read_session(directory)
                if (not session or session["port"] != port or session.get("mode", "headless") != mode
                        or (self._identity and (session["token"], session["pid"]) != self._identity)
                        or not process_alive(session["pid"])):
                    return offline
                token = session["token"]
                if mode == "headless" and not has_lease(directory, token):
                    return offline
                try:
                    ready = read_json(directory / f"{token}.ready")
                except FileNotFoundError:
                    return offline
                if (ready["pid"], ready["port"]) != (session["pid"], port):
                    return offline
                if token != self._token:
                    self._token = token
                    self._summary = {}
                if view == "logs":
                    # Do not renew the geometry subscription or pull mesh data.
                    data = {"status": "ready", "mode": mode}
                    try:
                        info = read_json(directory / f"{token}.monitor.json")
                    except FileNotFoundError:
                        info = self._summary
                    for key in ("scene", "file"):
                        if key in info:
                            data[key] = info[key]
                else:
                    data = self._preview(directory, session, mode, ready, since)
                if view in ("logs", "split"):
                    reader = read_activity if mode == "interactive" else read_terminal_log
                    data["logs"] = reader(directory, token)
                return data
            except (KeyError, OSError, RuntimeError, ValueError) as error:
                return {"status": "error", "mode": mode, "detail": str(error)}

    def _preview(self, directory, session, mode, ready, since):
        token = session["token"]
        if ready.get("workspace_protocol"):
            (directory / f"{token}.workspace-enabled").touch()
        elif mode == "headless" and self._legacy:
            self._legacy(directory, session)
        else:
            return {"status": "error", "mode": mode,
                    "detail": "Reconnect the Blender bridge with the updated plugin."}
        try:
            revision = (directory / f"{token}.workspace-revision").read_text(encoding="ascii").strip()
            if since == revision and self._summary.get("revision") == revision:
                return self._summary.copy()
            frame = read_json(directory / f"{token}.workspace.json")
        except FileNotFoundError:
            return {"status": "starting", "mode": mode}
        if frame["revision"] != revision:
            return {"status": "starting", "mode": mode}
        frame["mode"] = mode
        self._summary = {key: value for key, value in frame.items() if key != "objects"}
        return frame


class MonitorWorkspace(_WorkspaceReader):
    """Read only the pinned worker. The native monitor cannot select or launch a session."""

    def __init__(self, directory, token, pid, port, interactive):
        mode = "interactive" if interactive else "headless"
        super().__init__(lambda: (mode, Path(directory), port), identity=(token, pid))


class Workspace(_WorkspaceReader):
    def __init__(self, control):
        super().__init__(control.workspace_route, legacy=self._refresh_legacy)
        self.control = control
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
        from interactive_session import bridge_request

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
    from mcp.types import CallToolResult, Icon, ToolAnnotations
    from workspace_browser import Browser

    # Keep the original mark first for hosts that only display the first icon.
    assets = Path(__file__).resolve().parents[1] / "assets"
    panel_icons = [
        Icon(src="data:image/png;base64," + b64encode((assets / filename).read_bytes()).decode("ascii"),
             mimeType="image/png", sizes=["180x180"], theme=theme)
        for theme, filename in (("dark", "workspace-icon.png"), ("light", "workspace-icon-light.png"))
    ]
    workspace = Workspace(control)
    browser = Browser(workspace, HTML)
    read_only = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
    local_action = ToolAnnotations(destructiveHint=False, openWorldHint=False)
    app_only = {"ui": {"visibility": ["app"]}}

    @server.resource(RESOURCE, name=PANEL_TITLE, title=PANEL_TITLE, icons=panel_icons,
                     mime_type="text/html;profile=mcp-app",
                     meta={"ui": {"prefersBorder": False, "preferredDisplayMode": "fullscreen",
                                  "csp": {"connectDomains": [], "resourceDomains": []}}})
    def workspace_html() -> str:
        return HTML.read_text(encoding="utf-8")

    @server.tool(title=PANEL_TITLE, icons=panel_icons,
                 annotations=ToolAnnotations(title=PANEL_TITLE, readOnlyHint=True, openWorldHint=False),
                 meta={"ui": {"resourceUri": RESOURCE},
                       "openai/ui": {"entrypoints": [{"type": "thread"}]}})
    def open_blender_workspace() -> str:
        """Show the live local 3D workspace. Use the browser tool in terminal clients."""
        return "Blender Engineering ready. If no panel appears, use open_blender_workspace_in_browser."

    @server.tool(title="Open Blender workspace in browser", annotations=local_action)
    def open_blender_workspace_in_browser() -> str:
        """Open the same local 3D view in the default browser for clients without embedded MCP Apps."""
        browser.open()
        return "Opened the local Blender workspace in your browser."

    @server.tool(annotations=read_only, meta=app_only)
    def blender_workspace_state(since: str = "",
                                view: Literal["logs", "preview", "split"] = "preview") -> CallToolResult:
        """Read private local logs, preview geometry, or both for the viewer."""
        return CallToolResult(content=[], _meta={"workspace": workspace.state(since, view)})

    @server.tool(annotations=local_action, meta=app_only)
    def blender_workspace_mode(mode: Literal["headless", "interactive"]) -> CallToolResult:
        """Start or select the requested local session from the viewer."""
        return CallToolResult(content=[], _meta={"workspace": workspace.select(mode)})
