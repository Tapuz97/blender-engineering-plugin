"""Windows integration check for the headless session monitor, using a disposable scene."""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
import time

from probe_live import ROOT, request, send


SCRIPTS = ROOT / "scripts"


@contextmanager
def connect(env):
    with subprocess.Popen(
        [sys.executable, str(SCRIPTS / "launch_blender_mcp.py")], env=env,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
    ) as process:
        try:
            info = request(process, 1, "initialize", {
                "protocolVersion": "2024-11-05", "capabilities": {},
                "clientInfo": {"name": "headless-regression", "version": "1"},
            })
            assert info["serverInfo"]["name"] == "blender-10x-mcp", info["serverInfo"]
            send(process, {"method": "notifications/initialized"})
            yield process
        finally:
            process.stdin.close()
            process.wait(timeout=20)


def execute(process, index, code):
    response = request(process, index, "tools/call", {
        "name": "execute_blender_code", "arguments": {"code": code},
    })
    data = response.get("structuredContent") or json.loads(response["content"][0]["text"])
    if response.get("isError") or data.get("status") != "ok":
        raise RuntimeError(data)
    return data["result"]


def manage(env, *args, check=True):
    return subprocess.run([sys.executable, str(SCRIPTS / "headless_session.py"), *args],
                          env=env, text=True, capture_output=True, check=check, timeout=85)


def remove_test_directory(directory):
    # An exiting monitor may briefly hold manager.lock for its final state check.
    deadline = time.monotonic() + 5
    while directory.exists():
        try:
            (directory / "manager.lock").unlink(missing_ok=True)
            directory.rmdir()
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.1)


def monitor_window(pid, dialog=False):
    """Only return a visible top-level window owned by this test's monitor PID."""
    windows = []
    user32 = ctypes.windll.user32

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def inspect(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(wintypes.HWND(hwnd)):
            window_class = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(wintypes.HWND(hwnd), window_class, len(window_class))
            if (window_class.value == "#32770") == dialog:
                windows.append(hwnd)
        return True

    user32.EnumWindows(inspect, 0)
    return windows[0] if windows else None


def close_window(pid):
    hwnd = monitor_window(pid)
    assert hwnd and ctypes.windll.user32.PostMessageW(wintypes.HWND(hwnd), 0x0010, 0, 0)


def answer_close_prompt(pid, button_id):
    """Answer only the test monitor's native confirmation."""
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        dialog = monitor_window(pid, dialog=True)
        if dialog:
            user32 = ctypes.windll.user32
            user32.GetDlgItem.restype = wintypes.HWND
            button = user32.GetDlgItem(wintypes.HWND(dialog), button_id)
            assert button and user32.PostMessageW(wintypes.HWND(button), 0x00F5, 0, 0)  # BM_CLICK
            return
        time.sleep(0.1)
    raise AssertionError("The monitor did not ask before discarding possible unsaved changes")


def wait_stopped(env, directory, port):
    deadline = time.monotonic() + 12
    while (directory / "session.json").exists() and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not (directory / "session.json").exists(), "The closed monitor left a session record"
    with socket.socket() as probe:
        probe.settimeout(1)
        assert probe.connect_ex(("127.0.0.1", port)) != 0, "The closed monitor left the bridge listening"
    assert json.loads(manage(env, "status").stdout)["status"] == "stopped"


def main():
    if os.name != "nt":
        sys.exit("This integration check verifies automatic Windows session monitor creation.")
    # Reserve an ephemeral port long enough to exclude existing listeners, and
    # skip any previously managed port. Use the installed runtime cache as-is.
    base = Path(os.environ.get("BLENDER_ENGINEERING_CACHE", Path(os.environ["LOCALAPPDATA"]) / "blender-engineering"))
    while True:
        with socket.socket() as candidate:
            candidate.bind(("127.0.0.1", 0))
            port = candidate.getsockname()[1]
        state_directory = base / f"headless-{port}"
        if not state_directory.exists():
            break
    env = dict(os.environ, BLENDER_ENGINEERING_MODE="headless", BLENDER_ENGINEERING_HEADLESS_PORT=str(port))
    revision_source = (SCRIPTS / "save_revision.py").read_text(encoding="utf-8-sig")
    with tempfile.TemporaryDirectory(prefix="blender-headless-regression-") as folder:
        revision = Path(folder) / "part-r01.blend"
        try:
            with connect(env) as first:
                info = execute(first, 2, """
import bpy, ctypes, os
k = ctypes.windll.kernel32
k.GetConsoleWindow.restype = ctypes.c_void_p
hwnd = k.GetConsoleWindow()
result = {"pid": os.getpid(), "background": bpy.app.background,
          "console_visible": bool(hwnd and ctypes.windll.user32.IsWindowVisible(ctypes.c_void_p(hwnd)))}
""")
                status = json.loads(manage(env, "status").stdout)
                assert status["status"] == "ready" and status["pid"] == info["pid"], (info, status)
                assert info["background"] and not info["console_visible"], info
                assert status["monitor"]["status"] == "open", status
                monitor_pid = status["monitor"]["pid"]
                hwnd = monitor_window(monitor_pid)
                assert hwnd, status
                user32 = ctypes.windll.user32
                user32.ShowWindow(wintypes.HWND(hwnd), 6)  # SW_MINIMIZE
                reused = json.loads(manage(env, "monitor").stdout)
                assert reused == status["monitor"], reused
                deadline = time.monotonic() + 5
                while user32.IsIconic(wintypes.HWND(hwnd)) and time.monotonic() < deadline:
                    time.sleep(0.1)
                assert not user32.IsIconic(wintypes.HWND(hwnd))
                execute(first, 3, """
import bpy
bpy.context.scene.unit_settings.system = "METRIC"
bpy.context.scene.unit_settings.scale_length = 1.0
bpy.ops.mesh.primitive_cube_add(size=0.025)
bpy.context.scene["headless_test_part"] = bpy.context.object.name
result = {"part": bpy.context.object.name}
""")

            refused = manage(env, "stop", check=False)
            assert refused.returncode and "discard" in (refused.stderr + refused.stdout).lower(), refused
            close_window(monitor_pid)
            answer_close_prompt(monitor_pid, 7)  # IDNO: keep worker and unsaved cube.
            with connect(env) as second:
                observed = execute(second, 2, """
import bpy, os
part = bpy.data.objects[bpy.context.scene["headless_test_part"]]
result = {"pid": os.getpid(), "size": part.dimensions.x}
""")
                assert observed["pid"] == info["pid"] and abs(observed["size"] - 0.025) < 1e-6, observed
                save_code = (
                    f"ns = {{}}\nexec(compile({revision_source!r}, 'save_revision.py', 'exec'), ns)\n"
                    f"result = ns['save_revision']({str(revision)!r}, 'headless-regression')"
                )
                saved = execute(second, 3, save_code)
                assert saved["status"] == "saved" and Path(saved["active_path"]) == revision, saved

            digest = hashlib.sha256(revision.read_bytes()).digest()
            with connect(env) as third:
                active = execute(third, 2, """
import bpy, os
part = bpy.data.objects[bpy.context.scene["headless_test_part"]]
result = {"pid": os.getpid(), "path": bpy.data.filepath, "size": part.dimensions.x}
""")
                assert active["pid"] == info["pid"] and Path(active["path"]) == revision, active
                assert abs(active["size"] - 0.025) < 1e-6, active
                assert execute(third, 3, save_code)["status"] == "saved"
                # A confirmed load of the published test revision is an explicit
                # clean checkpoint. It should allow an ordinary managed stop.
                execute(third, 4, f"import bpy\nbpy.ops.wm.open_mainfile(filepath={str(revision)!r})\nresult = {{}}")
            assert hashlib.sha256(revision.read_bytes()).digest() == digest
            assert set(revision.parent.iterdir()) == {revision}
            close_window(monitor_pid)
            wait_stopped(env, state_directory, port)  # A clean checkpoint closes without a dialog.

            # Close a second, disposable worker during an active modeling call.
            with connect(env) as fourth:
                execute(fourth, 2, "result = {}")
                dirty = json.loads(manage(env, "status").stdout)
                running = Path(folder) / 'test-operation-running'
                code = (f"import bpy, time\nfrom pathlib import Path\nPath({str(running)!r}).touch()\n"
                        "time.sleep(1.5)\nbpy.ops.mesh.primitive_cube_add()\nresult = {'finished': True}")
                with ThreadPoolExecutor(max_workers=1) as pool:
                    operation = pool.submit(execute, fourth, 3, code)
                    deadline = time.monotonic() + 5
                    while not running.exists() and time.monotonic() < deadline:
                        time.sleep(0.05)
                    assert running.is_file()
                    close_window(dirty['monitor']['pid'])
                    assert operation.result(timeout=6)['finished']
                answer_close_prompt(dirty['monitor']['pid'], 6)  # IDYES
                wait_stopped(env, state_directory, port)
        finally:
            manage(env, "stop", "--discard")
            remove_test_directory(state_directory)
    print(f"PASS: minimize, cancel/discard prompt, X closes clean worker; three clients on PID {info['pid']}; verified revision")


if __name__ == "__main__":
    main()
