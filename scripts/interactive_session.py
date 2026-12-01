"""Inspect the local Blender UI bridge and open a visible Blender when needed."""
import json
import os
from pathlib import Path
import shlex
import socket
import subprocess
import sys
import time


def ui_pids():
    """Include starting UI processes, exclude Blender background/CLI workers."""
    if os.name == 'nt':
        command = ("$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false); "
                   "$p=@(Get-CimInstance Win32_Process -Filter \"Name='blender.exe'\" | "
                   "Select-Object ProcessId,CommandLine); ConvertTo-Json -Compress -InputObject $p")
        result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', command],
                                capture_output=True, check=True, timeout=8, creationflags=subprocess.CREATE_NO_WINDOW)
        records = [(p['ProcessId'], p['CommandLine'] or '') for p in json.loads(result.stdout)]
    else:
        result = subprocess.run(['ps', '-A', '-o', 'pid=', '-o', 'comm='], capture_output=True,
                                text=True, check=True, timeout=5)
        records = []
        for row in result.stdout.splitlines():
            pid, executable = row.strip().split(None, 1)
            if Path(executable).name.lower() == 'blender':
                args = subprocess.run(['ps', '-ww', '-p', pid, '-o', 'args='], capture_output=True,
                                      text=True, timeout=5)
                if args.returncode == 0:
                    records.append((int(pid), args.stdout))
    background = {'-b', '--background', '-c', '--command'}
    return [pid for pid, args in records if not background.intersection(shlex.split(args, posix=False))]


def bridge_request(host, port, code, *, timeout=3):
    packet = json.dumps({'type': 'execute', 'strict_json': True, 'code': code}).encode() + b'\0'
    with socket.create_connection((host, port), timeout=2) as connection:
        connection.sendall(packet)
        buf = bytearray()
        deadline = time.monotonic() + timeout
        while b'\0' not in buf and len(buf) < 65536:
            connection.settimeout(max(0.01, deadline - time.monotonic()))
            chunk = connection.recv(4096)
            if not chunk or time.monotonic() > deadline:
                break
            buf.extend(chunk)
    data = json.loads(buf.partition(b'\0')[0])
    if not isinstance(data, dict):
        raise ValueError('Unexpected Blender bridge response.')
    if data.get('status') != 'ok':
        raise ValueError(data.get('message') or 'Blender refused the bridge request.')
    if 'result' not in data:
        raise ValueError('Missing Blender bridge result.')
    return data['result']


def bridge_status(host, port):
    info = {'mode': 'interactive', 'host': host, 'port': port}
    if host not in ('127.0.0.1', 'localhost'):
        return dict(info, status='needs_attention', detail='Open Blender on the configured host. '
                    'The local startup tool supports localhost and 127.0.0.1.')
    # A closed Windows loopback port can take several seconds to reject a
    # connection. Probe availability with an exclusive bind before connecting.
    from headless_session import check_port
    try:
        check_port(port)
    except RuntimeError:
        pass
    else:
        return dict(info, status='offline')
    code = ("import bpy, os\nresult = {'pid': os.getpid(), 'background': bpy.app.background, "
            "'file': bpy.data.filepath, 'version': bpy.app.version_string, "
            "'scene': bpy.context.scene.name, 'dirty': bpy.data.is_dirty}")
    try:
        result = bridge_request('127.0.0.1', port, code)
        if (type(result['pid']) is not int
                or type(result['background']) is not bool or not isinstance(result['file'], str)
                or not isinstance(result['version'], str) or not isinstance(result['scene'], str)
                or type(result['dirty']) is not bool):
            raise ValueError('Unexpected Blender response')
    except ConnectionRefusedError:
        return dict(info, status='offline')
    except (OSError, ValueError, TypeError, KeyError):
        return dict(info, status='needs_attention', detail='Port is occupied or Blender is busy. '
                    'Wait for the current operation, then check the bridge and configured port.')
    if result['background']:
        return dict(info, status='needs_attention', detail='A background Blender owns the interactive port.')
    return dict(info, status='ready', **result)


def interactive_status(base, *, endpoint=None):
    from launch_blender_mcp import read_settings
    settings = read_settings(base)
    host, port = endpoint or (os.environ.get('BLENDER_MCP_HOST', '127.0.0.1'),
                              int(os.environ.get('BLENDER_MCP_PORT', settings.get('port', 9876))))
    if not 1 <= port <= 65535:
        raise ValueError('The interactive port must be between 1 and 65535.')
    info = bridge_status(host, port)
    if info['status'] == 'ready' and os.name == 'nt':
        from interactive_monitor import current_monitor
        info['monitor'] = current_monitor(base, port, info['pid'])
    if info['status'] != 'offline':
        return info
    try:
        pids = ui_pids()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        return dict(info, status='needs_attention', detail=f'Could not identify existing Blender windows: {error}. '
                    'Open Blender manually if it is closed.')
    if pids:
        detail = (f'Use the existing Blender window. In Edit > Preferences > System enable Allow Online Access. '
                  f'In Add-ons expand MCP (Blender Lab), set Host 127.0.0.1 and Port {port}, and click '
                  'Start MCP Bridge Server. If MCP is missing, install the Blender Lab extension ZIP first.')
        state_path = base / f'interactive-{port}-error.json'
        if state_path.is_file():
            failure = json.loads(state_path.read_text(encoding='utf-8'))
            if failure.get('pid') in pids:
                detail = f"{failure['reason']} {detail}"
        return dict(info, status='needs_attention', pids=pids, detail=detail)
    return info


def ensure_interactive_monitor(base, host, port, *, identified=None, show=False):
    from interactive_monitor import ensure_interactive_monitor as attach
    return attach(base, host, port, identified=identified, show=show)


def show_interactive_monitor(base, *, endpoint=None):
    info = interactive_status(base, endpoint=endpoint)
    if info['status'] != 'ready':
        raise RuntimeError(info.get('detail', 'Start the interactive Blender bridge first.'))
    return ensure_interactive_monitor(base, info['host'], info['port'], identified=info, show=True)


def with_monitor(base, info):
    if os.name == 'nt' and info['status'] == 'ready':
        info['monitor'] = ensure_interactive_monitor(base, info['host'], info['port'], identified=info)
    return info


def reveal_window(pid):
    """Restore a minimized Blender UI belonging to the verified bridge process."""
    if os.name != 'nt':
        return
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    windows = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    @callback_type
    def find(hwnd, _):
        owner_pid = wintypes.DWORD()
        hwnd = wintypes.HWND(hwnd)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner_pid))
        if owner_pid.value == pid and user32.IsWindowVisible(hwnd):
            name = ctypes.create_unicode_buffer(128)
            user32.GetClassNameW(hwnd, name, len(name))
            if name.value.startswith('GHOST_WindowClass'):
                windows.append(hwnd)
                return False
        return True

    user32.EnumWindows(find, 0)
    if windows:
        hwnd = windows[0]
        if user32.IsIconic(hwnd):
            user32.ShowWindowAsync(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)


def launch_interactive(base, port, blend=None):
    from headless_session import launch_windowless
    from launch_blender_mcp import blender_executable, read_settings
    executable = blender_executable(read_settings(base))
    if not executable:
        raise RuntimeError('Locate Blender and set blender_path in settings.json, or open Blender manually.')
    env = dict(os.environ, BLENDER_ENGINEERING_UI_PORT=str(port), BLENDER_ENGINEERING_UI_CACHE=str(base),
               BLENDER_ENGINEERING_UI_PYTHON=sys.executable)
    (base / f'interactive-{port}-error.json').unlink(missing_ok=True)
    args = [str(executable)]
    if blend is not None:
        args.append(str(blend))
    args.extend(['--python', str(Path(__file__).resolve())])
    if os.name == 'nt':
        # Hide the child console; Blender still creates its GUI normally.
        return launch_windowless(args, env)
    return subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            close_fds=True, env=env, start_new_session=True)


def open_interactive(base):
    from headless_session import file_lock
    with file_lock(base / 'interactive.lock', timeout=20):
        info = interactive_status(base)
        if info['status'] != 'offline':
            return with_monitor(base, info)
        port = info['port']
        state_path = base / f'interactive-{port}-error.json'
        child = launch_interactive(base, port)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if child.poll() is not None:
                raise RuntimeError(f'Blender exited during startup (code {child.returncode}).')
            if state_path.exists():
                return interactive_status(base)
            result = bridge_status(info['host'], port)
            if result['status'] == 'ready' and result['pid'] == child.pid:
                return with_monitor(base, result)
            time.sleep(0.25)
        return dict(info, status='starting', pid=child.pid,
                    detail='Blender has opened. Check session status after startup finishes.')


def lab_server():
    import bpy
    import importlib
    import tomllib
    for repo in bpy.context.preferences.extensions.repos:
        manifest = Path(repo.directory) / 'mcp' / 'blender_manifest.toml'
        if repo.enabled and manifest.is_file():
            data = tomllib.loads(manifest.read_text(encoding='utf-8'))
            if (data.get('id'), data.get('maintainer')) == ('mcp', 'Blender Lab'):
                name = f'bl_ext.{repo.module}.mcp'
                return importlib.import_module(name + '.mcp_to_blender_server')
    raise RuntimeError('The official Blender Lab MCP extension was not found in an enabled repository.')


def start_bridge_in_blender(port):
    """Use the installed extension's UI event loop without saving preferences."""
    import bpy
    import importlib
    if bpy.app.background or not bpy.app.online_access:
        raise RuntimeError('The interactive bridge needs a Blender window and Allow Online Access.')
    server = lab_server()
    if server.is_running():
        if server._state.sock.getsockname()[1] != port:
            raise RuntimeError('This Blender already has a bridge on another port.')
        return
    ui = importlib.import_module(server.__package__ + '.execute_interactive')
    if os.name == 'nt':
        from types import SimpleNamespace
        # Match headless startup: Windows SO_REUSEADDR would permit multiple
        # Blender processes to receive connections on the same port.
        original = server.socket
        options = SimpleNamespace(**vars(original))
        options.SO_REUSEADDR = original.SO_EXCLUSIVEADDRUSE
        server.socket = options
        try:
            server.start('127.0.0.1', port)
        finally:
            server.socket = original
    else:
        server.start('127.0.0.1', port)
    bpy.app.timers.register(ui.run, first_interval=0.05, persistent=True)


if __name__ == '__main__' and sys.argv[1:2] == ['--attach-monitor']:
    # The UI may take longer than the tool's startup wait. Attach from the
    # host Python after Blender starts servicing its official timer.
    base, port = Path(sys.argv[2]), int(sys.argv[3])
    info = bridge_status('127.0.0.1', port)
    if info.get('pid') == int(sys.argv[4]):
        ensure_interactive_monitor(base, '127.0.0.1', port, identified=info)
elif __name__ == '__main__':
    port = int(os.environ['BLENDER_ENGINEERING_UI_PORT'])
    try:
        start_bridge_in_blender(port)
        python = os.environ.get('BLENDER_ENGINEERING_UI_PYTHON')
        if os.name == 'nt' and python:
            import bpy
            command = [python, str(Path(__file__).resolve()), '--attach-monitor',
                       os.environ['BLENDER_ENGINEERING_UI_CACHE'], str(port), str(os.getpid())]

            def launch_monitor():
                subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, close_fds=True,
                                 creationflags=subprocess.CREATE_NO_WINDOW)
                return None

            bpy.app.timers.register(launch_monitor, first_interval=0.1)
    except Exception as error:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from headless_session import write_json
        path = Path(os.environ['BLENDER_ENGINEERING_UI_CACHE']) / f'interactive-{port}-error.json'
        write_json(path, {'pid': os.getpid(), 'reason': str(error)})
