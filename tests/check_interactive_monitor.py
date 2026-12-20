"""Windows integration check for the interactive bridge and monitor, in a private Blender profile."""
from contextlib import contextmanager
import ctypes
import hashlib
from ctypes import wintypes
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from check_headless import SCRIPTS, close_window, connect, execute, monitor_window
from check_offline import call, control_data, reserve_port

sys.path.insert(0, str(SCRIPTS))
from headless_session import process_alive
from interactive_session import bridge_status, ui_pids
from launch_blender_mcp import blender_executable, cache_directory, read_settings


def wait_for(description, probe, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = probe()
        if value:
            return value
        time.sleep(0.1)
    raise AssertionError(f"Timed out waiting for {description}")


def prepare_profile(folder, executable):
    profile = folder / "profile"
    temp = folder / "temp"
    temp.mkdir()
    scripts = profile / "scripts"
    startup = scripts / "startup"
    startup.mkdir(parents=True)
    # This fixture lets the test inspect and quit a private UI even after its MCP listener stops.
    (startup / "interactive_monitor_fixture.py").write_text(f"""
import bpy, json, os
from pathlib import Path
work = Path({str(folder)!r})
def poll():
    if (work / 'quit').exists():
        bpy.ops.wm.quit_blender()
        return None
    if (work / 'inspect').exists():
        receipt = work / f'scene-{{os.getpid()}}.json'
        if not receipt.exists():
            scene = bpy.context.scene
            data = dict(pid=os.getpid(), scene=scene.name, windows=len(bpy.context.window_manager.windows),
                        object='Unsaved monitor fixture' in scene.objects, dirty=bpy.data.is_dirty)
            tmp = receipt.with_suffix('.tmp')
            tmp.write_text(json.dumps(data))
            tmp.replace(receipt)
    return 0.1
def register():
    if not bpy.app.background:
        (work / f'ui-{{os.getpid()}}.pid').touch()
        bpy.app.timers.register(poll, persistent=True)
def unregister():
    if bpy.app.timers.is_registered(poll):
        bpy.app.timers.unregister(poll)
""", encoding="utf-8")
    env = dict(os.environ, TMP=str(temp), TEMP=str(temp), TMPDIR=str(temp), BLENDER_USER_SCRIPTS=str(scripts),
               BLENDER_USER_RESOURCES=str(profile), BLENDER_USER_CONFIG=str(profile / "config"),
               BLENDER_USER_EXTENSIONS=str(profile / "extensions"), BLENDER_ENGINEERING_CACHE=str(folder / "cache"),
               BLENDER_PATH=executable, BLENDER_MCP_HOST="127.0.0.1")
    env.pop("BLENDER_ENGINEERING_MODE", None)
    # A factory-startup background process can identify the version without opening a user's scene.
    version = subprocess.check_output([executable, "--version"], env=env, text=True).splitlines()[0].split()[1]
    source = Path(os.environ["APPDATA"]) / "Blender Foundation" / "Blender" / ".".join(version.split(".")[:2])
    extensions = list((source / "extensions").glob("*/mcp/blender_manifest.toml"))
    assert extensions, "Install the Blender Lab extension in this Blender version before running this check"
    shutil.copytree(extensions[0].parent, profile / "extensions/user_default/mcp",
                    ignore=shutil.ignore_patterns("__pycache__"))
    code = (f"import bpy; from pathlib import Path; assert Path(bpy.utils.user_resource('CONFIG')).resolve()"
            f".is_relative_to(Path({str(profile)!r})); bpy.context.preferences.system.use_online_access=True; "
            f"bpy.context.preferences.filepaths.temporary_directory={str(temp)!r}; "
            "assert 'FINISHED' in bpy.ops.wm.save_userpref()")
    subprocess.run([executable, "--background", "--factory-startup", "--python-exit-code", "1",
                    "--python-expr", code], env=env, check=True, timeout=45)
    return env


def start(client):
    result = control_data(call(client, 40, "start_blender_session", {"mode": "interactive"}))
    assert result["status"] in ("ready", "starting"), result
    if result["status"] == "starting":
        wait_for("the test UI bridge", lambda: bridge_status("127.0.0.1", result["port"])["status"] == "ready")
        result = control_data(call(client, 41, "start_blender_session", {"mode": "interactive"}))
    assert result["active_mode"] == "interactive" and result["monitor"]["status"] == "open", result
    return result


def fixture_code(folder):
    return f"""
import bpy, os, hashlib
from pathlib import Path
import json
work = Path({str(folder)!r})
assert Path(bpy.utils.user_resource('CONFIG')).resolve().is_relative_to(work / 'profile')
bpy.ops.wm.save_as_mainfile(filepath=str(work / "baseline.blend"), check_existing=False)
digest = hashlib.sha256((work / "baseline.blend").read_bytes()).hexdigest()
scene = bpy.context.scene
scene.name = "Interactive monitor test"
bpy.ops.mesh.primitive_cube_add()
bpy.context.object.name = 'Unsaved monitor fixture'
result = dict(pid=os.getpid(), background=bpy.app.background, scene=scene.name, digest=digest, dirty=bpy.data.is_dirty)
"""


def check_session(client, folder, env):
    info = start(client)
    port, pid = info["port"], info["pid"]
    monitor_pid = info["monitor"]["pid"]
    hwnd = wait_for("monitor window", lambda: monitor_window(monitor_pid))
    state = Path(env["BLENDER_ENGINEERING_CACHE"]) / f"interactive-{port}"
    token = json.loads((state / "session.json").read_text())["token"]
    enabled = state / f"{token}.preview-enabled"
    png = state / f"{token}.preview.png"
    assert not enabled.exists() and not png.exists()
    actual = execute(client, 3, fixture_code(folder))
    assert actual["pid"] == pid and actual["background"] is False and actual["scene"] == "Interactive monitor test", actual

    user32 = ctypes.windll.user32
    ui_hwnd = wait_for("Blender window", lambda: monitor_window(pid))
    user32.ShowWindow(wintypes.HWND(ui_hwnd), 6)
    wait_for("minimized Blender window", lambda: user32.IsIconic(wintypes.HWND(ui_hwnd)))
    selected = start(client)
    assert selected["pid"] == pid
    wait_for("restored Blender window", lambda: not user32.IsIconic(wintypes.HWND(ui_hwnd)))
    with connect(env) as second:
        again = start(second)
        assert (again["pid"], again["monitor"]["pid"]) == (pid, monitor_pid)
    user32.ShowWindow(wintypes.HWND(hwnd), 6)
    wait_for("minimized monitor", lambda: user32.IsIconic(wintypes.HWND(hwnd)))
    control_data(call(client, 4, "show_blender_monitor", {}))
    wait_for("restored monitor", lambda: not user32.IsIconic(wintypes.HWND(hwnd)))

    log = state / f"{token}.activity.log"
    wait_for("actual MCP request in the activity log", lambda: log.exists() and "execute_blender_code" in
             log.read_text(encoding="utf-8", errors="replace"))
    assert not enabled.exists() and not png.exists()
    assert not (state / f"{token}.workspace-enabled").exists(), "Verbose logs subscribed to geometry"
    # Exercise the static fallback on the same listener without another MCP call.
    enabled.write_text("light", encoding="ascii")
    wait_for("geometry preview", lambda: png.exists() and png.stat().st_size > 200)
    assert png.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    close_window(monitor_pid)
    wait_for("closed monitor process", lambda: not process_alive(monitor_pid))
    wait_for("stopped UI listener", lambda: bridge_status("127.0.0.1", port)["status"] == "offline")
    (folder / "inspect").touch()
    snapshot = folder / f"scene-{pid}.json"
    wait_for("scene after disconnect", snapshot.is_file)
    after = json.loads(snapshot.read_text())
    assert after["pid"] == pid and after["scene"] == "Interactive monitor test", after
    assert after["windows"] >= 1 and after["object"] and after["dirty"] == actual["dirty"], after
    # Programmatic changes may leave Blender's dirty flag clear. The new object and unchanged saved bytes prove
    # the unsaved scene survived the disconnect.
    assert hashlib.sha256((folder / "baseline.blend").read_bytes()).hexdigest() == actual["digest"]
    return pid


@contextmanager
def private_profile():
    # WebView2 utility processes can release profile and temp files after the
    # host window exits. Retry cleanup only for this test's private directory.
    temporary = tempfile.TemporaryDirectory(prefix="blender-interactive-monitor-")
    try:
        yield temporary.name
    finally:
        deadline = time.monotonic() + 90
        while True:
            try:
                temporary.cleanup()
                break
            except OSError as error:
                if getattr(error, "winerror", 0) not in (5, 32, 145) or time.monotonic() >= deadline:
                    raise
                time.sleep(0.5)


@contextmanager
def private_session(executable):
    with private_profile() as temporary:
        folder = Path(temporary)
        env = prepare_profile(folder, executable)
        with reserve_port() as ui, reserve_port() as headless:
            env.update(BLENDER_MCP_PORT=str(ui.getsockname()[1]),
                       BLENDER_ENGINEERING_HEADLESS_PORT=str(headless.getsockname()[1]))
        try:
            yield folder, env
        finally:
            # Only UI processes that loaded this fresh temporary profile register a receipt or respond to quit.
            monitors = []
            for ready in (folder / "cache").glob("interactive-*/*.monitor-ready"):
                try:
                    monitors.append(json.loads(ready.read_text())["pid"])
                except FileNotFoundError:
                    pass  # The detached monitor is already closing.
            (folder / "quit").touch()
            for receipt in folder.glob("ui-*.pid"):
                private_pid = int(receipt.stem.removeprefix("ui-"))
                wait_for("disposable Blender shutdown", lambda: not process_alive(private_pid))
            for monitor_pid in monitors:
                wait_for("disposable monitor shutdown", lambda: not process_alive(monitor_pid))


def main():
    if os.name != "nt":
        sys.exit("This check exercises the Windows monitor.")
    executable = blender_executable(read_settings(cache_directory()))
    if not executable:
        sys.exit("Configure the Blender executable before running this check.")
    # Avoid involving any other UI in the normal no-window launch. The attach scenario is always isolated.
    scenarios = ["attach"] if ui_pids() else ["launch", "attach"]
    for scenario in scenarios:
        with private_session(executable) as (folder, env):
            child = None
            try:
                if scenario == "attach":
                    port = int(env["BLENDER_MCP_PORT"])
                    setup = (f"import sys; sys.path.insert(0, {str(SCRIPTS)!r}); "
                             f"from interactive_session import start_bridge_in_blender; start_bridge_in_blender({port})")
                    child = subprocess.Popen([executable, "--python-expr", setup], env=env,
                                             stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
                    wait_for("independently started UI bridge",
                             lambda: bridge_status("127.0.0.1", port).get("pid") == child.pid, 35)
                with connect(env) as client:
                    pid = check_session(client, folder, env)
                    assert child is None or child.pid == pid
            finally:
                if child is not None:
                    (folder / "quit").touch()
                    try:
                        child.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        child.terminate()
                        child.wait(timeout=12)
        print(f"PASS {scenario}: one monitor, preview off/on, logs, restore, bridge close preserves UI and unsaved object")


if __name__ == "__main__":
    main()
