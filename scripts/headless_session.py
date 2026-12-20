"""Manage one persistent background Blender per cache and port."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import uuid


BRIDGE = Path(__file__).resolve().with_name('headless_bridge.py')
MONITOR = BRIDGE.with_name('session_monitor.py')
START_TIMEOUT = 60


@contextmanager
def file_lock(path, timeout=0):
    """Hold an OS lock, automatically released even if the owner crashes."""
    with path.open('a+b') as stream:
        if not stream.tell():
            stream.write(b'\0')
            stream.flush()
        stream.seek(0)
        if os.name == 'nt':
            import msvcrt
        else:
            import fcntl
        deadline = time.monotonic() + timeout
        while True:
            try:
                if os.name == 'nt':
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except (BlockingIOError, PermissionError):
                if time.monotonic() >= deadline:
                    raise TimeoutError(f'Another process holds {path.name}') from None
                time.sleep(0.1)
        yield


def write_json(path, data):
    stage = path.with_name(f'{path.name}.{uuid.uuid4().hex}.tmp')
    try:
        stage.write_text(json.dumps(data), encoding='utf-8')
        stage.replace(path)
    finally:
        stage.unlink(missing_ok=True)


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def process_alive(pid):
    if os.name == 'nt':
        # os.kill(pid, 0) terminates a process on Windows.
        import _winapi
        try:
            handle = _winapi.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        except PermissionError:
            return True
        except OSError as error:
            if error.winerror == 87:  # ERROR_INVALID_PARAMETER for a dead PID
                return False
            raise
        try:
            return _winapi.WaitForSingleObject(handle, 0) == _winapi.WAIT_TIMEOUT
        finally:
            _winapi.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def has_lease(directory, token):
    lease = directory / f'{token}.lease'
    if lease.exists():
        try:
            with file_lock(lease):
                pass
        except TimeoutError:
            return True
    return False


def session_directory(base, port):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('Invalid headless port')
    path = Path(base) / f'headless-{port}'
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def read_session(directory):
    path = directory / 'session.json'
    if not path.is_file():
        return None
    state = read_json(path)
    token, pid = state['token'], state['pid']
    if uuid.UUID(hex=token).hex != token or type(pid) is not int or pid <= 0:
        raise ValueError(f'Invalid session record in {path}')
    return state


def forget(directory, state):
    token = state['token']
    # Both desktop and log collector release their leases after the worker exits.
    deadline = time.monotonic() + 5
    while has_lease(directory, token + '.monitor') or has_lease(directory, token + '.terminal'):
        if time.monotonic() >= deadline:
            raise RuntimeError('Blender stopped. Its monitor or log collector is still closing; retry shortly.')
        time.sleep(0.1)
    for suffix in ('ready', 'stop', 'refused', 'error', 'lease', 'monitor.json',
                   'monitor.lease', 'monitor-ready', 'show-monitor', 'preview.png', 'preview.png.tmp',
                   'preview-enabled', 'preview-hidden', 'terminal.lease', 'terminal.0', 'terminal.1',
                   'workspace-enabled', 'workspace.json', 'workspace-revision', 'workspace-revision.tmp',
                   'workspace.json.tmp', 'workspace-legacy'):
        (directory / f'{token}.{suffix}').unlink(missing_ok=True)
    (directory / 'session.json').unlink(missing_ok=True)


def cleanup_stopped_monitor(directory, token):
    """Collect a closed monitor's own finished worker after dropping the monitor lease."""
    try:
        with file_lock(directory / 'manager.lock', timeout=1):
            state = read_session(directory)
            if state and state['token'] == token and not process_alive(state['pid']):
                forget(directory, state)
    except TimeoutError:
        # Another controller owns startup or shutdown and collects the old state.
        pass


def state_of(directory, state):
    if not state:
        return 'stopped'
    token = state['token']
    if has_lease(directory, token):
        return 'ready' if (directory / f'{token}.ready').is_file() else 'starting'
    if not (directory / f'{token}.ready').is_file() and process_alive(state['pid']):
        return 'starting'
    return 'stopped'


def check_port(port):
    with socket.socket() as probe:
        if os.name == 'nt':
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            probe.bind(('127.0.0.1', port))
        except OSError as error:
            raise RuntimeError(f'Headless port {port} is unavailable. Choose a separate unused port.') from error


def job_kills_children():
    """Inspect the immediate Windows host job after it rejects breakaway."""
    import ctypes
    from ctypes import wintypes

    # JOBOBJECT_BASIC_LIMIT_INFORMATION from winnt.h.
    class BasicJobLimits(ctypes.Structure):
        _fields_ = [('process_time', ctypes.c_int64), ('job_time', ctypes.c_int64),
                    ('flags', wintypes.DWORD), ('working_set_min', ctypes.c_size_t),
                    ('working_set_max', ctypes.c_size_t), ('process_limit', wintypes.DWORD),
                    ('affinity', ctypes.c_size_t), ('priority', wintypes.DWORD),
                    ('scheduling_class', wintypes.DWORD)]

    limits = BasicJobLimits()
    query = ctypes.windll.kernel32.QueryInformationJobObject
    query.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                      ctypes.POINTER(wintypes.DWORD)]
    query.restype = wintypes.BOOL
    return bool(query(None, 2, ctypes.byref(limits), ctypes.sizeof(limits), None) and limits.flags & 0x2000)


class EarlyBlenderExit(RuntimeError):
    """A newly launched worker exited before reporting its startup result."""


def startup_log_tail(directory, token):
    from worker_log import read_terminal_log

    # The process may exit before its detached pipe reader has drained the last bytes.
    deadline = time.monotonic() + 1
    while time.monotonic() < deadline and has_lease(directory, token + '.terminal'):
        time.sleep(0.05)
    log = read_terminal_log(directory, token).rstrip()
    return '\n'.join(log.splitlines()[-6:])[-1200:]


def wait_ready(directory, state, child=None):
    token = state['token']
    ready = directory / f'{token}.ready'
    error = directory / f'{token}.error'
    deadline = time.monotonic() + START_TIMEOUT
    while True:
        if error.exists():
            raise RuntimeError(read_json(error)['reason'])
        if ready.exists() and has_lease(directory, token):
            data = read_json(ready)
            if data['pid'] != state['pid'] or data['port'] != state['port']:
                raise RuntimeError('Unexpected Blender bridge identity')
            return data
        exit_code = child.poll() if child is not None else None
        dead = exit_code is not None if child is not None else not process_alive(state['pid'])
        if dead:
            tail = startup_log_tail(directory, token)
            if error.exists():
                raise RuntimeError(read_json(error)['reason'])
            if ready.exists():
                raise RuntimeError('Background Blender stopped after signaling bridge readiness.')
            detail = 'Background Blender exited before its bridge was ready'
            if exit_code is not None:
                detail += f' (exit code {exit_code}'
                if os.name == 'nt' and exit_code & 0x80000000:
                    detail += f', 0x{exit_code & 0xffffffff:08X}'
                detail += ')'
            if tail:
                detail += f'\nBlender startup output:\n{tail}'
            if child is not None:
                raise EarlyBlenderExit(detail)
            raise RuntimeError(detail)
        if time.monotonic() >= deadline:
            raise TimeoutError(f'Blender is still starting on port {state["port"]}. Check its status and retry.')
        time.sleep(0.1)


def launch_windowless(args, env, *, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL):
    """Launch a persistent Windows child without inheriting a console or MCP pipes."""
    options = dict(env=env, close_fds=True, stdin=stdin, stdout=stdout, stderr=stderr)
    flags = subprocess.CREATE_NO_WINDOW
    try:
        return subprocess.Popen(args, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **options)
    except PermissionError as error:
        if job_kills_children():
            raise RuntimeError('This host closes child processes on exit. Use a separate terminal '
                               'to start the headless session, then reconnect the client.') from error
        return subprocess.Popen(args, creationflags=flags, **options)


def monitor_status(directory, state, ready=None):
    token = state['token']
    if has_lease(directory, token + '.monitor'):
        try:
            pid = read_json(directory / f'{token}.monitor-ready')['pid']
        except FileNotFoundError:
            return {'status': 'starting'}
        if process_alive(pid):
            return {'status': 'open', 'pid': pid}
    if os.name != 'nt':
        return {'status': 'unavailable', 'detail': 'Use the foreground terminal for this session.'}
    if ready is None:
        try:
            ready = read_json(directory / f'{token}.ready')
        except FileNotFoundError:
            return {'status': 'starting'}
    if ready.get('terminal_mode') == 'foreground':
        return {'status': 'unavailable', 'detail': 'This session displays its logs in the foreground terminal.'}
    if ready.get('monitor_protocol') != 2:
        return {'status': 'unavailable', 'detail': 'This worker predates the terminal-log monitor. '
                'Save your changes and stop the session when finished. Start a new headless session to use it.'}
    return {'status': 'closed'}


def open_monitor(directory, state, ready):
    status = monitor_status(directory, state, ready)
    if status['status'] != 'closed':
        return status

    # uv can run the MCP with a minimal Python. The plugin launcher passes
    # the host Python, which commonly includes the optional tkinter module.
    candidates = [os.environ.get('BLENDER_ENGINEERING_HOST_PYTHON'), sys.executable,
                  getattr(sys, '_base_executable', None), shutil.which('python')]
    token = state['token']
    for python in dict.fromkeys(exe for exe in candidates if exe):
        command = [python, str(MONITOR), str(directory.resolve()), token,
                   '--pid', str(state['pid']), '--port', str(state['port'])]
        try:
            child = launch_windowless(command, os.environ.copy())
        except OSError:
            continue
        deadline = time.monotonic() + 12
        while child.poll() is None:
            status = monitor_status(directory, state)
            if status['status'] == 'open':
                return status
            if time.monotonic() >= deadline:
                return {'status': 'starting', 'pid': child.pid}
            time.sleep(0.1)
    return {'status': 'unavailable', 'detail': 'Blender is running. Use a Python installation with '
            'Tcl/Tk, then run python scripts/headless_session.py monitor to open the window.'}


def show_monitor(base, port):
    directory = session_directory(base, port)
    with file_lock(directory / 'manager.lock', START_TIMEOUT + 15):
        state = read_session(directory)
        if state_of(directory, state) == 'stopped':
            raise RuntimeError('Start a headless Blender session before opening its monitor.')
        info = open_monitor(directory, state, wait_ready(directory, state))
        if info['status'] == 'open':
            (directory / f'{state["token"]}.show-monitor').touch()
        return info


def start_session(executable, port, base, blend, foreground):
    directory = session_directory(base, port)
    if blend is not None:
        blend = Path(blend).expanduser().resolve(strict=True)
        if not blend.is_file() or blend.suffix.lower() != '.blend':
            raise ValueError('Expected an existing .blend file')
    with file_lock(directory / 'manager.lock', START_TIMEOUT + 5):
        state = read_session(directory)
        if state_of(directory, state) != 'stopped':
            if blend is not None and (not state['initial_file'] or Path(state['initial_file']) != blend):
                raise RuntimeError('This port already has a session started with another scene. Save and stop it first.')
            ready = wait_ready(directory, state)
            ready['monitor'] = monitor_status(directory, state, ready)
            return ready, None
        if state:
            forget(directory, state)
        if not foreground and os.name != 'nt':
            raise RuntimeError('Start a visible session in a terminal with python scripts/headless_session.py run')
        check_port(port)
        token = uuid.uuid4().hex
        env = dict(os.environ, BLENDER_MCP_PORT=str(port), BLENDER_ENGINEERING_SESSION_TOKEN=token,
                   BLENDER_ENGINEERING_SESSION_DIR=str(directory.resolve()), PYTHONUNBUFFERED='1')
        args = [str(executable), '--background']
        if blend:
            args.append(str(blend))
        args.extend(['--python-exit-code', '1', '--python', str(BRIDGE)])
        if os.name == 'nt' and not foreground:
            env['BLENDER_ENGINEERING_TERMINAL_LOG'] = '1'
            # An independent reader keeps draining Blender after the MCP client
            # exits. Only Blender holds the write end once startup completes.
            reader = launch_windowless([sys.executable, str(BRIDGE.with_name('worker_log.py')),
                                        str(directory.resolve()), token], env, stdin=subprocess.PIPE)
            try:
                deadline = time.monotonic() + 6
                while not has_lease(directory, token + '.terminal'):
                    if reader.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError('Could not initialize the headless Blender terminal log.')
                    time.sleep(0.05)
                child = launch_windowless(args, env, stdout=reader.stdin, stderr=subprocess.STDOUT)
            except (OSError, RuntimeError):
                # The worker never inherited the pipe. EOF releases the lease
                # so this abandoned start cannot leave collector files behind.
                reader.stdin.close()
                reader.wait(timeout=5)
                for suffix in ('terminal.lease', 'terminal.0', 'terminal.1'):
                    (directory / f'{token}.{suffix}').unlink(missing_ok=True)
                raise
            finally:
                reader.stdin.close()
        else:
            child = subprocess.Popen(args, env=env, close_fds=True)
        state = {'token': token, 'pid': child.pid, 'port': port, 'initial_file': str(blend or '')}
        write_json(directory / 'session.json', state)
        ready = wait_ready(directory, state, child)
        if not foreground:
            ready['monitor'] = open_monitor(directory, state, ready)
        return ready, child


def ensure_session(executable, port, base, blend=None):
    """Return ready bridge metadata without writing to the MCP stdio transport."""
    try:
        data, _ = start_session(executable, port, base, blend, False)
    except EarlyBlenderExit as first:
        if blend is not None:
            raise
        # Reacquire the manager lock through start_session so a concurrent
        # successful start is reused and a dead worker's files are collected.
        try:
            data, _ = start_session(executable, port, base, None, False)
        except (OSError, RuntimeError, ValueError) as second:
            raise RuntimeError(f'First headless start: {first}\nRetry: {second}') from second
    return data


def session_status(base, port):
    directory = session_directory(base, port)
    with file_lock(directory / 'manager.lock', START_TIMEOUT + 5):
        state = read_session(directory)
        status = state_of(directory, state)
        if status == 'stopped':
            if state:
                forget(directory, state)
            return {'status': status, 'port': port}
        return {'status': status, 'port': port, 'pid': state['pid'], 'initial_file': state['initial_file'],
                'monitor': monitor_status(directory, state)}


def stop_session(base, port, discard=False):
    directory = session_directory(base, port)
    with file_lock(directory / 'manager.lock', START_TIMEOUT + 5):
        state = read_session(directory)
        if state_of(directory, state) == 'stopped':
            if state:
                forget(directory, state)
            return
        wait_ready(directory, state)
        token = state['token']
        refused = directory / f'{token}.refused'
        refused.unlink(missing_ok=True)
        write_json(directory / f'{token}.stop', {'discard': discard})
        deadline = time.monotonic() + 30
        while process_alive(state['pid']):
            if refused.exists():
                raise RuntimeError(read_json(refused)['reason'])
            if time.monotonic() >= deadline:
                raise TimeoutError('Stop is queued. Check the session monitor or foreground terminal for an active request.')
            time.sleep(0.1)
        forget(directory, state)


def main():
    from launch_blender_mcp import cache_directory, headless_options
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('start', 'run'):
        command = commands.add_parser(name, help='open the session monitor' if name == 'start' else 'use this terminal')
        command.add_argument('--blend', type=Path, help='initial .blend file for a new session')
    commands.add_parser('status')
    commands.add_parser('monitor', help='show the monitor for the current headless session')
    stop = commands.add_parser('stop')
    stop.add_argument('--discard', action='store_true', help='stop even when the scene has unsaved changes')
    args = parser.parse_args()
    base = cache_directory()
    executable, port = headless_options(base)
    if args.command == 'status':
        print(json.dumps(session_status(base, port)))
    elif args.command == 'monitor':
        result = show_monitor(base, port)
        print(json.dumps(result))
        return int(result['status'] == 'unavailable')
    elif args.command == 'stop':
        stop_session(base, port, args.discard)
        print(f'Headless session stopped on port {port}.')
    else:
        data, child = start_session(executable, port, base, args.blend, args.command == 'run')
        print(f'Headless Blender ready on 127.0.0.1:{port} (PID {data["pid"]}).', flush=True)
        if data.get('monitor', {}).get('detail'):
            print(data['monitor']['detail'], flush=True)
        if args.command == 'run' and child is not None:
            while True:
                try:
                    return child.wait()
                except KeyboardInterrupt:
                    # Blender receives the same terminal interrupt. Let its
                    # worker decide whether the current scene is safe to close.
                    continue
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        sys.exit(f'Blender Engineering: {error}')
