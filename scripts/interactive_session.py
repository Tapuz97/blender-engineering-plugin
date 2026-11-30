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
            "'file': bpy.data.filepath, 'version': bpy.app.version_string}")
    packet = json.dumps({'type': 'execute', 'strict_json': True, 'code': code}).encode() + b'\0'
    try:
        connection = socket.create_connection(('127.0.0.1', port), timeout=2)
    except ConnectionRefusedError:
        return dict(info, status='offline')
    except OSError as error:
        return dict(info, status='needs_attention', detail=f'Could not reach this endpoint: {error}')
    try:
        with connection:
            connection.sendall(packet)
            buf = bytearray()
            deadline = time.monotonic() + 3
            while b'\0' not in buf and len(buf) < 65536:
                connection.settimeout(max(0.01, deadline - time.monotonic()))
                chunk = connection.recv(4096)
                if not chunk or time.monotonic() > deadline:
                    break
                buf.extend(chunk)
        data = json.loads(buf.partition(b'\0')[0])
        result = data['result']
        if (data['status'] != 'ok' or type(result['pid']) is not int
                or type(result['background']) is not bool or not isinstance(result['file'], str)
                or not isinstance(result['version'], str)):
            raise ValueError('Unexpected Blender response')
    except (OSError, ValueError, TypeError, KeyError):
        return dict(info, status='needs_attention', detail='Port is occupied or Blender is busy. '
                    'Wait for the current operation, then check the bridge and configured port.')
    if result['background']:
        return dict(info, status='needs_attention', detail='A background Blender owns the interactive port.')
    return dict(info, status='ready', pid=result['pid'], file=result['file'], version=result['version'])


def interactive_status(base):
    from launch_blender_mcp import read_settings
    settings = read_settings(base)
    port = int(os.environ.get('BLENDER_MCP_PORT', settings.get('port', 9876)))
    if not 1 <= port <= 65535:
        raise ValueError('The interactive port must be between 1 and 65535.')
    info = bridge_status(os.environ.get('BLENDER_MCP_HOST', '127.0.0.1'), port)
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


def open_interactive(base):
    from headless_session import file_lock, job_kills_children
    from launch_blender_mcp import blender_executable, read_settings
    with file_lock(base / 'interactive.lock', timeout=20):
        info = interactive_status(base)
        if info['status'] != 'offline':
            return info
        executable = blender_executable(read_settings(base))
        if not executable:
            raise RuntimeError('Locate Blender and set blender_path in settings.json, or open Blender manually.')
        port = info['port']
        env = dict(os.environ, BLENDER_ENGINEERING_UI_PORT=str(port), BLENDER_ENGINEERING_UI_CACHE=str(base))
        state_path = base / f'interactive-{port}-error.json'
        state_path.unlink(missing_ok=True)
        args = [str(executable), '--python', str(Path(__file__).resolve())]
        options = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       close_fds=True, env=env)
        if os.name == 'nt':
            flags = subprocess.CREATE_NO_WINDOW
            try:
                child = subprocess.Popen(args, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **options)
            except PermissionError:
                if job_kills_children():
                    raise RuntimeError('This client closes child processes on exit. Open Blender from the Start menu.')
                child = subprocess.Popen(args, creationflags=flags, **options)
        else:
            child = subprocess.Popen(args, start_new_session=True, **options)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if child.poll() is not None:
                raise RuntimeError(f'Blender exited during startup (code {child.returncode}).')
            if state_path.exists():
                return interactive_status(base)
            result = bridge_status(info['host'], port)
            if result['status'] == 'ready':
                return result
            time.sleep(0.25)
        return dict(info, status='starting', pid=child.pid,
                    detail='Blender has opened. Check session status after startup finishes.')


def start_bridge_in_blender(port):
    """Use the installed extension's own UI event loop without saving preferences."""
    import bpy
    import importlib
    import tomllib
    if bpy.app.background or not bpy.app.online_access:
        raise RuntimeError('The interactive bridge needs a Blender window and Allow Online Access.')
    for repo in bpy.context.preferences.extensions.repos:
        manifest = Path(repo.directory) / 'mcp' / 'blender_manifest.toml'
        if repo.enabled and manifest.is_file():
            data = tomllib.loads(manifest.read_text(encoding='utf-8'))
            if (data.get('id'), data.get('maintainer')) == ('mcp', 'Blender Lab'):
                name = f'bl_ext.{repo.module}.mcp'
                server = importlib.import_module(name + '.mcp_to_blender_server')
                if not server.is_running():
                    ui = importlib.import_module(name + '.execute_interactive')
                    server.start('127.0.0.1', port)
                    bpy.app.timers.register(ui.run, first_interval=0.05, persistent=True)
                return
    raise RuntimeError('The official Blender Lab MCP extension was not found in an enabled repository.')


if __name__ == '__main__':
    port = int(os.environ['BLENDER_ENGINEERING_UI_PORT'])
    try:
        start_bridge_in_blender(port)
    except Exception as error:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from headless_session import write_json
        path = Path(os.environ['BLENDER_ENGINEERING_UI_CACHE']) / f'interactive-{port}-error.json'
        write_json(path, {'pid': os.getpid(), 'reason': str(error)})
