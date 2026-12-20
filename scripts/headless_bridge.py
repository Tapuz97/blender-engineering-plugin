"""Run inside background Blender, serving the installed Blender Lab extension."""
import ast
import importlib
import json
import os
from pathlib import Path
import re
import signal
import sys
import time
import tomllib

import addon_utils
import bpy
from bpy.app.handlers import persistent

sys.path.insert(0, str(Path(__file__).resolve().parent))
from headless_session import file_lock, has_lease, write_json
from handoff_protocol import STATUS_CODE
from workspace_geometry import WorkspacePublisher


TOOL_ACTIVITY = {
    "get_objects_summary": "Inspect scene objects",
    "get_object_detail_summary": "Inspect object details",
    "get_blendfile_summary_path_info": "Check the active file",
    "get_blendfile_summary_datablocks": "Inspect project data",
    "get_blendfile_summary_missing_files": "Check for missing files",
    "get_blendfile_summary_of_linked_libraries": "Check linked libraries",
    "get_blendfile_summary_usage_guess": "Inspect the scene",
    "render_thumbnail_to_path": "Render a thumbnail",
    "render_viewport_to_path": "Render a viewport image",
}


def activity_label(code):
    prefix = "# Blender Engineering: "
    first = code.partition("\n")[0]
    if first.startswith(prefix):
        label = TOOL_ACTIVITY.get(first[len(prefix):].strip())
        if label:
            return label
    if len(code) > 160_000:
        return "Run a Blender script"
    try:
        body = ast.parse(code)
    except (ValueError, SyntaxError, RecursionError):
        return "Run a Blender script"
    # Describe known operations only. Never copy arbitrary code, results or
    # identifiers from the request into the activity view.
    labels = {"save_revision": "Save an editable revision", "inspect_mesh": "Measure the mesh",
              "check_fit": "Check part clearance", "verify_stl": "Verify the STL",
              "stl_import": "Import an STL", "stl_export": "Export an STL",
              "open_mainfile": "Open a Blender file", "save_as_mainfile": "Save a Blender file",
              "primitive_cube_add": "Add a cube", "primitive_cylinder_add": "Add a cylinder",
              "primitive_uv_sphere_add": "Add a sphere", "modifier_add": "Add a modifier"}
    activities = set()
    edits = 0
    for node in ast.walk(body):
        if isinstance(node, ast.Call):
            fn = node.func
            if isinstance(fn, ast.Attribute):
                if fn.attr in labels:
                    activities.add(labels[fn.attr])
                if (fn.attr.startswith(("primitive_", "modifier_", "extrude_", "boolean_"))
                        or fn.attr in ("transform_apply", "bevel", "resize", "translate", "rotate")):
                    edits += 1
            if isinstance(fn, ast.Subscript) and isinstance(fn.slice, ast.Constant):
                if isinstance(fn.slice.value, str) and fn.slice.value in labels:
                    activities.add(labels[fn.slice.value])
    if edits > 1:
        return "Model geometry"
    return activities.pop() if len(activities) == 1 else "Run a Blender script"


class SessionDisplay:
    """Write bounded, transient view state. Monitor failures must never fail a tool."""
    def __init__(self, base, token, port):
        self.base = base
        self.token = token
        self.port = port
        self.events = []
        self.status = "ready"
        self.requests = 0
        self.preview_key = None
        self.next_preview = 0
        self.preview_status = "hidden"
        self.preview_detail = ""
        self.preview_version = 0
        self.workspace = WorkspacePublisher(base, token)

    def marker(self, suffix):
        return self.base / f"{self.token}.{suffix}"

    def publish(self):
        try:
            write_json(self.marker("monitor.json"), {
                "pid": os.getpid(), "port": self.port, "file": bpy.data.filepath,
                "scene": bpy.context.scene.name, "events": self.events, "status": self.status,
                "requests": self.requests, "preview_status": self.preview_status,
                "preview_detail": self.preview_detail, "preview_version": self.preview_version,
            })
        except OSError:
            pass  # A transiently locked cache file can be updated on the next action.

    def event(self, text, kind="info", *, replace=False):
        entry = {"time": time.strftime("%H:%M:%S"), "text": text, "kind": kind}
        if replace and self.events:
            self.events[-1] = entry
        else:
            self.events.append(entry)
            del self.events[:-30]
        self.publish()

    def refresh_preview(self):
        try:
            enabled = self.marker("preview-enabled")
            key = (enabled.stat().st_mtime_ns, self.requests)
        except FileNotFoundError:
            if self.preview_status != "hidden":
                self.preview_key = None
                self.preview_status = "hidden"
                self.publish()
            return
        except OSError:
            return
        if key == self.preview_key or time.monotonic() < self.next_preview:
            return
        self.preview_key = key
        try:
            if not has_lease(self.base, self.token + ".monitor"):
                self.preview_status = "hidden"
                self.publish()
                return
        except OSError:
            return
        self.preview_status = "updating"
        self.publish()
        tmp = self.marker("preview.png.tmp")
        try:
            from scene_preview import render_preview
            dark = enabled.read_bytes() == b"dark"
            status, detail, image = render_preview(dark=dark)
            if image is not None and self.marker("preview-enabled").is_file():
                tmp.write_bytes(image)
                tmp.replace(self.marker("preview.png"))
                self.preview_version += 1
            self.preview_status, self.preview_detail = status, detail
        except OSError:
            self.preview_key = None  # Retry after a reader releases its handle.
            self.preview_status, self.preview_detail = "unavailable", "Preview is temporarily unavailable."
        except Exception:
            self.preview_status, self.preview_detail = "unavailable", "Could not preview this scene."
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            self.next_preview = time.monotonic() + 0.8
            self.publish()


def log(message):
    try:
        print(f"[{time.strftime('%H:%M:%S')}] {message}", flush=True)
    except OSError:
        pass  # A lost terminal or log reader must not interrupt scene work.


def configure_terminal_pipe():
    """Flush Blender's native C stdout/stderr at request boundaries on Windows."""
    if os.name != "nt" or not os.environ.get("BLENDER_ENGINEERING_TERMINAL_LOG"):
        return None
    for stream in (sys.stdout, sys.stderr):
        configure = getattr(stream, "reconfigure", None)
        if configure:
            try:
                configure(encoding="utf-8", errors="backslashreplace", line_buffering=True)
            except (ValueError, OSError):
                pass
    import ctypes
    try:
        crt = ctypes.CDLL("ucrtbase.dll")
        get_stream = crt.__acrt_iob_func
        get_stream.argtypes = [ctypes.c_uint]
        get_stream.restype = ctypes.c_void_p
        crt.fflush.argtypes = [ctypes.c_void_p]
        outputs = (get_stream(1), get_stream(2))
    except (OSError, AttributeError):
        return None

    def flush():
        for stream in outputs:
            crt.fflush(stream)

    flush()
    return flush


def installed_bridge():
    if not bpy.app.background:
        raise RuntimeError("Start this script in Blender background mode.")
    if not bpy.app.online_access:
        raise RuntimeError("Enable Allow Online Access in Blender Preferences for the MCP extension.")
    for repo in bpy.context.preferences.extensions.repos:
        manifest = Path(repo.directory) / "mcp" / "blender_manifest.toml"
        if not repo.enabled or not manifest.is_file():
            continue
        package = tomllib.loads(manifest.read_text(encoding="utf-8"))
        if (package.get("id"), package.get("maintainer")) != ("mcp", "Blender Lab"):
            continue
        name = f"bl_ext.{repo.module}.mcp"
        # A GUI can have the extension enabled while a new background process
        # starts with only the default add-ons. Enable it for this process.
        if addon_utils.enable(name, default_set=False) is None:
            raise RuntimeError(f"Blender could not enable its installed extension {name}.")
        return importlib.import_module(name + ".mcp_to_blender_server")
    raise RuntimeError("Install the Blender Lab MCP extension ZIP in an enabled Blender extension repository.")


def final_checkpoint(code):
    """Recognize a final save/load with no subsequent user code that can edit."""
    try:
        body = ast.parse(code).body
    except (SyntaxError, ValueError, RecursionError):
        return None
    # An optional constant result dictionary after the operation is harmless.
    if body and isinstance(body[-1], ast.Assign):
        stmt = body[-1]
        if (len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name)
                and stmt.targets[0].id == "result" and isinstance(stmt.value, ast.Dict)):
            try:
                ast.literal_eval(stmt.value)
            except (ValueError, TypeError, RecursionError):
                pass
            else:
                body.pop()
    # A callback from an earlier operator in the same request cannot prove
    # a later save succeeded. Trust only a standalone checkpoint command.
    if body and isinstance(body[0], ast.Import) and ast.unparse(body[0]) == "import bpy":
        body.pop(0)
    if len(body) != 1 or not isinstance(body[0], ast.Expr):
        return None
    call = body[0].value
    if not isinstance(call, ast.Call):
        return None
    # Require the canonical public Blender operator spelling and literal
    # arguments. A save to a copy leaves the active scene unsaved.
    if any(k.arg is None or not isinstance(k.value, ast.Constant) for k in call.keywords):
        return None
    if call.args or any(k.arg == "copy" and k.value.value is not False for k in call.keywords):
        return None
    return {
        "bpy.ops.wm.save_mainfile": "save",
        "bpy.ops.wm.save_as_mainfile": "save",
        "bpy.ops.wm.open_mainfile": "load",
    }.get(ast.unparse(call.func) if isinstance(call.func, ast.Attribute) else "")


def serve(base, token):
    def marker(suffix):
        return base / f"{token}.{suffix}"

    port = int(os.environ["BLENDER_MCP_PORT"])
    if not 1 <= port <= 65535:
        raise ValueError("Headless port must be an integer from 1 through 65535.")
    flush_terminal = configure_terminal_pipe()
    bridge = installed_bridge()
    # The pinned upstream verbose flag dumps entire scripts and result data.
    # Trace the execution boundary instead, without retaining their contents.
    bridge.use_log = False
    execute = bridge._execute_code
    requests = 0
    possible_edits = False
    checkpoint = None
    def disk_checkpoint():
        if bpy.data.filepath:
            try:
                info = Path(bpy.data.filepath).stat()
                return (bpy.data.filepath, info.st_size, info.st_mtime_ns)
            except OSError:
                pass
        return None

    disk_stamp = disk_checkpoint()
    interrupted = False
    display = SessionDisplay(base, token, port)

    @persistent
    def saved(*_):
        nonlocal checkpoint
        checkpoint = "save"

    @persistent
    def loaded(*_):
        nonlocal checkpoint
        checkpoint = "load"

    def traced_execute(code, strict_json):
        nonlocal requests, possible_edits, checkpoint, disk_stamp
        if code == STATUS_CODE:
            clean = bool(disk_stamp and not possible_edits and not bpy.data.is_dirty
                         and disk_stamp == disk_checkpoint())
            return execute(STATUS_CODE + f"\nresult.update(clean={clean!r}, generation={requests})", strict_json)
        requests += 1
        possible_edits = True
        checkpoint = None
        start = time.monotonic()
        display.requests = requests
        display.status = "working"
        label = activity_label(code)
        display.event(label)
        log(f"Request {requests} started · {label}")
        status = "error"
        try:
            response = execute(code, strict_json)
            status = "deferred requests unsupported" if response.check_fn else response.response.get("status", "error")
            if status == "error":
                # Blender Lab supplies a traceback. Log its final exception line,
                # leaving the submitted code and result payload out of the stream.
                detail = response.response.get("message", "").strip().splitlines()
                if detail:
                    log(detail[-1][:600])
            if status == "ok" and checkpoint and checkpoint == final_checkpoint(code):
                possible_edits = False
                disk_stamp = disk_checkpoint()
            return response
        finally:
            if flush_terminal:
                flush_terminal()
            elapsed = time.monotonic() - start
            display.status = "ready"
            if status == "ok":
                display.event(f"{label} · {elapsed:.2f}s", "success", replace=True)
            else:
                display.event(f"{label} · failed", "error", replace=True)
            log(f"Request {requests} finished ({status}, {elapsed:.2f}s)")

    def interrupt(*_):
        nonlocal interrupted
        interrupted = True

    if os.name == "nt":
        # The Lab listener requests SO_REUSEADDR. On Windows this lets a
        # second live listener bind the same address, splitting MCP requests
        # between scenes. Substitute the exclusive option for this bind only.
        from types import SimpleNamespace
        socket_module = bridge.socket
        options = SimpleNamespace(**vars(socket_module))
        options.SO_REUSEADDR = socket_module.SO_EXCLUSIVEADDRUSE
        bridge.socket = options
        try:
            bridge.start("127.0.0.1", port)
        finally:
            bridge.socket = socket_module
    else:
        bridge.start("127.0.0.1", port)
    original_signal = signal.getsignal(signal.SIGINT)
    try:
        signal.signal(signal.SIGINT, interrupt)
        bridge._execute_code = traced_execute
        bpy.app.handlers.save_post.append(saved)
        bpy.app.handlers.load_post.append(loaded)
        if os.name == "nt":
            from ctypes import windll
            windll.kernel32.SetConsoleTitleW(f"Blender Engineering | Headless | 127.0.0.1:{port}")
        scene = bpy.data.filepath or "(untitled)"
        log(f"Blender {bpy.app.version_string} ready on 127.0.0.1:{port} | PID {os.getpid()} | {scene}")
        log("Waiting for MCP requests.")
        display.event("Connected to Blender", "success")
        managed = os.environ.get("BLENDER_ENGINEERING_TERMINAL_LOG") == "1"
        write_json(marker("ready"), {"pid": os.getpid(), "port": port, "file": bpy.data.filepath, "workspace_protocol": 1,
                                     "monitor_protocol": 2, "terminal_mode": "managed" if managed else "foreground"})
        last_activity = time.monotonic()
        while bridge.is_running():
            stop = marker("stop")
            if interrupted or stop.exists():
                discard = False
                if stop.exists():
                    discard = json.loads(stop.read_text(encoding="utf-8")).get("discard") is True
                    stop.unlink()
                if discard or not (possible_edits or bpy.data.is_dirty):
                    break
                reason = ("Possible unsaved changes. Save the active file, or run "
                          "stop --discard to close this headless session.")
                log(reason)
                display.event("Session kept open · possible unsaved changes", "info")
                write_json(marker("refused"), {"reason": reason})
                interrupted = False
            if bridge.poll_blocking(timeout=0.5):
                last_activity = time.monotonic()
            elif time.monotonic() - last_activity >= 30:
                log(f"Listening | {requests} requests handled | {bpy.data.filepath or '(untitled)'}")
                last_activity = time.monotonic()
            display.refresh_preview()
            display.workspace.refresh(requests)
    finally:
        display.workspace.clear()
        display.status = "stopped"
        display.event("Session stopped")
        for suffix in ("preview.png", "preview-enabled"):
            try:
                marker(suffix).unlink(missing_ok=True)
            except OSError:
                pass
        marker("ready").unlink(missing_ok=True)
        signal.signal(signal.SIGINT, signal.SIG_DFL if original_signal is None else original_signal)
        bridge._execute_code = execute
        for handlers, handler in ((bpy.app.handlers.save_post, saved), (bpy.app.handlers.load_post, loaded)):
            if handler in handlers:
                handlers.remove(handler)
        bridge.stop()
        log("Headless Blender stopped.")


if __name__ == "__main__":
    session_dir = Path(os.environ["BLENDER_ENGINEERING_SESSION_DIR"])
    session_token = os.environ["BLENDER_ENGINEERING_SESSION_TOKEN"]
    if not re.fullmatch(r"[0-9a-f]{32}", session_token):
        raise ValueError("Invalid headless session token.")
    with file_lock(session_dir / f"{session_token}.lease"):
        try:
            serve(session_dir, session_token)
        except Exception as error:
            write_json(session_dir / f"{session_token}.error", {"reason": str(error)})
            raise
