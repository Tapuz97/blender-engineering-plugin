"""Run a local preview timer on Blender's UI thread for one verified Lab listener."""
import importlib
import os
from pathlib import Path

import bpy
from bpy.app.handlers import persistent

from headless_bridge import SessionDisplay
from headless_session import read_session, write_json


def install(directory, token, pid, port):
    directory = Path(directory)
    state = read_session(directory)
    if (not state or state['token'] != token or state['pid'] != os.getpid() or pid != os.getpid()
            or state['port'] != port or bpy.app.background):
        raise RuntimeError('The interactive Blender session changed during monitor attachment.')
    from interactive_session import lab_server
    server = lab_server()
    listener = server._state.sock
    if listener is None or listener.getsockname()[1] != port:
        raise RuntimeError('The Blender Lab listener changed during monitor attachment.')
    display = SessionDisplay(directory, token, port)
    ready = display.marker('ready')
    if ready.is_file():
        return {'pid': pid, 'token': token}
    completed = display.marker('activity-completed')
    deferred = importlib.import_module(server.__package__ + '.deferred_tool')

    changed = True
    last_completion = None

    @persistent
    def scene_changed(*_):
        nonlocal changed
        changed = True

    def observe():
        nonlocal changed, last_completion
        try:
            current = server._state.sock is listener
            if current and display.marker('stop').is_file():
                # Blender's main loop serializes ordinary calls; also let deferred
                # responses and buffered writes finish before closing this listener.
                if deferred.has_pending() or server._state.pending_writes:
                    return 0.15
                server.stop()
                current = False
            if not current:
                display.workspace.clear()
                ready.unlink(missing_ok=True)
                bpy.app.handlers.depsgraph_update_post.remove(scene_changed)
                return None
            try:
                stamp = completed.stat().st_mtime_ns
            except FileNotFoundError:
                stamp = None
            if changed or stamp != last_completion:
                display.requests += 1
                changed = False
                last_completion = stamp
            display.workspace.refresh(display.requests)
            if display.marker('preview-enabled').is_file():
                display.refresh_preview()
        except OSError:
            pass  # A transient Windows file lock can clear on the next tick.
        return 0.35

    bpy.app.handlers.depsgraph_update_post.append(scene_changed)
    bpy.app.timers.register(observe, first_interval=0.25, persistent=True)
    try:
        write_json(ready, {'monitor_protocol': 2, 'workspace_protocol': 1, 'terminal_mode': 'managed',
                           'pid': pid, 'port': port})
    except Exception:
        bpy.app.timers.unregister(observe)
        bpy.app.handlers.depsgraph_update_post.remove(scene_changed)
        raise
    return {'pid': pid, 'token': token}
