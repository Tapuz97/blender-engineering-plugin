"""Open the chosen project in a verified Blender window without replacing another scene."""
import os
from pathlib import Path
import socket
import time

from headless_session import file_lock, process_alive, read_json, write_json
from interactive_session import bridge_status, interactive_status, launch_interactive, with_monitor
from launch_blender_mcp import read_settings


def _same_file(info, source):
    if info.get("status") != "ready" or not info.get("file"):
        return False
    try:
        return source.samefile(info["file"])
    except OSError:
        return False


def _available_port(excluded):
    while True:
        with socket.socket() as probe:
            if os.name == "nt":
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        if port not in excluded:
            return port


def _verify_launched(base, entry, source, child=None):
    pid, port = entry["pid"], entry["port"]
    deadline = time.monotonic() + 30
    while True:
        if not process_alive(pid):
            code = child.poll() if child else None
            raise RuntimeError(f"Blender exited while opening {source.name}" +
                               (f" (code {code})." if code is not None else "."))
        info = bridge_status("127.0.0.1", port)
        if info["status"] == "ready":
            if info["pid"] != pid:
                raise RuntimeError(f"Another Blender process answered on port {port}.")
            if not _same_file(info, source):
                raise RuntimeError(f"Blender opened {info['file'] or '(untitled)'}; expected {source}.")
            return info
        error_path = base / f"interactive-{port}-error.json"
        if error_path.is_file():
            error = read_json(error_path)
            if error.get("pid") == pid:
                raise RuntimeError(error["reason"])
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Blender PID {pid} is still opening {source.name}. Retry the same request.")
        time.sleep(0.2)


def open_display_file(base, source, *, identified=None, fresh=False):
    """Reuse a visible named project, or open the exact saved input in a separate Blender.

    A headless handoff sets fresh=True: a same-path UI may have independent edits.
    Serialize file launches and coalesce retries while a particular file is still opening.
    """
    source = Path(source).expanduser()
    if not source.is_absolute():
        raise ValueError("Pass the absolute path of an existing .blend file.")
    source = source.resolve(strict=True)
    if source.suffix.lower() != ".blend" or not source.is_file():
        raise ValueError("Expected an existing .blend file.")
    if os.environ.get("BLENDER_MCP_HOST", "127.0.0.1") not in ("127.0.0.1", "localhost"):
        raise ValueError("Opening a local project window requires a local Blender bridge.")
    registry = base / "display-windows.json"
    with file_lock(base / "interactive.lock", timeout=55):
        entries = read_json(registry) if registry.exists() else []
        living = [e for e in entries if process_alive(e["pid"])]
        if len(living) < len(entries):
            write_json(registry, living)
        if not fresh and identified and identified.get("status") == "ready":
            info = bridge_status(identified["host"], identified["port"])
            if info.get("pid") == identified.get("pid") and _same_file(info, source):
                return dict(with_monitor(base, info), launched=False)
        for entry in reversed(living):
            if Path(entry["file"]) != source:
                continue
            if entry["pending"]:
                info = _verify_launched(base, entry, source)
                entry["pending"] = False
                write_json(registry, living)
                return dict(with_monitor(base, info), launched=False)
            if not fresh:
                info = bridge_status("127.0.0.1", entry["port"])
                if info.get("pid") == entry["pid"] and _same_file(info, source):
                    return dict(with_monitor(base, info), launched=False)
        default = interactive_status(base)
        if not fresh and _same_file(default, source):
            return dict(with_monitor(base, default), launched=False)
        port = default["port"]
        if default["status"] != "offline" or any(e["port"] == port for e in living):
            settings = read_settings(base)
            headless = int(os.environ.get("BLENDER_ENGINEERING_HEADLESS_PORT", settings.get("headless_port", 9877)))
            port = _available_port({port, headless, *(e["port"] for e in living)})
        child = launch_interactive(base, port, source)
        entry = {"pid": child.pid, "port": port, "file": str(source), "pending": True}
        living.append(entry)
        write_json(registry, living)
        info = _verify_launched(base, entry, source, child)
        entry["pending"] = False
        write_json(registry, living)
        return dict(with_monitor(base, info), launched=True)
