"""Attach the shared Windows monitor to a local, identified Blender UI listener."""
import os
from pathlib import Path
import uuid

from headless_session import (file_lock, forget, has_lease, monitor_status, open_monitor,
                              process_alive, read_session, write_json)
from interactive_session import bridge_status, bridge_request


def _forget(directory, state):
    forget(directory, state)
    for suffix in ('activity.log', 'activity-completed'):
        (directory / f"{state['token']}.{suffix}").unlink(missing_ok=True)


def cleanup(directory, token):
    try:
        with file_lock(directory / 'manager.lock', timeout=2):
            state = read_session(directory)
            if (state and state['token'] == token and
                    (not process_alive(state['pid']) or not (directory / f'{token}.ready').exists())):
                _forget(directory, state)
    except TimeoutError:
        pass  # Another controller already owns cleanup.


def ensure_interactive_monitor(base, host, port, *, identified=None, show=False):
    if os.name != 'nt' or host not in ('localhost', '127.0.0.1'):
        return {'status': 'unavailable', 'detail': 'The local activity window runs on Windows.'}
    directory = Path(base) / f'interactive-{port}'
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        with file_lock(directory / 'manager.lock', timeout=20):
            state = read_session(directory)
            if state:
                token = state['token']
                ready = (directory / f'{token}.ready').is_file()
                same_pid = identified is None or state['pid'] == identified['pid']
                if same_pid and ready and process_alive(state['pid']):
                    if (directory / f'{token}.stop').exists():
                        return {'status': 'closing'}
                    return _open(directory, state, show)
                if has_lease(directory, token + '.monitor'):
                    return {'status': 'closing'}
                _forget(directory, state)
            info = identified or bridge_status(host, port)
            if info['status'] != 'ready':
                return {'status': 'unavailable', 'detail': info.get('detail', 'Start the interactive bridge first.')}
            token = uuid.uuid4().hex
            pid = info['pid']
            state = {'token': token, 'pid': pid, 'port': port, 'mode': 'interactive'}
            write_json(directory / 'session.json', state)
            (directory / f'{token}.preview-hidden').touch()
            from interactive_activity import initialize_activity
            initialize_activity(directory, token)
            scripts = str(Path(__file__).resolve().parent)
            code = (f"import sys\nif {scripts!r} not in sys.path: sys.path.insert(0, {scripts!r})\n"
                    "from interactive_display import install\n"
                    f"result = install({str(directory)!r}, {token!r}, {pid}, {port})")
            receipt = bridge_request(host, port, code)
            if receipt != {'pid': pid, 'token': token}:
                raise ValueError('Blender returned a different session identity.')
            return _open(directory, state, show)
    except (OSError, ValueError, RuntimeError) as error:
        return {'status': 'unavailable', 'detail': str(error)}


def _open(directory, state, show):
    ready = {'terminal_mode': 'managed', 'monitor_protocol': 2}
    info = open_monitor(directory, state, ready)
    if info['status'] == 'unavailable':
        info['detail'] = ('Blender is connected. Use a host Python with Tcl/Tk, then call '
                          'show_blender_monitor in interactive mode.')
    if show and info['status'] == 'open':
        (directory / f"{state['token']}.show-monitor").touch()
    return info


def current_monitor(base, port, pid):
    directory = Path(base) / f'interactive-{port}'
    state = read_session(directory)
    if state and state['pid'] == pid and (directory / f"{state['token']}.ready").is_file():
        return monitor_status(directory, state)
    return {'status': 'closed'}
