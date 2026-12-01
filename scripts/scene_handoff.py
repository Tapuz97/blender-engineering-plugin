"""Show the current managed headless scene in an independent Blender window."""
import os
from pathlib import Path
import re
import uuid


def save_working_copy(destination, pid, token):
    """Run inside Blender. Save a separate display copy while retaining the active worker's file."""
    import bpy

    target = Path(destination)
    if (os.getpid() != pid or os.environ.get('BLENDER_ENGINEERING_SESSION_TOKEN') != token
            or not bpy.app.background or target.exists()):
        raise RuntimeError('The source worker changed or its display copy already exists.')
    original = bpy.data.filepath
    stage = target.with_name(f'.{uuid.uuid4().hex}.part.blend')
    try:
        result = bpy.ops.wm.save_as_mainfile(filepath=str(stage), copy=True, relative_remap=True)
        if 'FINISHED' not in result or not stage.is_file() or bpy.data.filepath != original:
            raise RuntimeError('Blender could not verify a separate copy of its current scene.')
        # Publish in the same directory so relative references stay valid. No
        # replacement if another process already claimed the final filename.
        if os.name == 'nt':
            stage.rename(target)
        else:
            os.link(stage, target)
    finally:
        stage.unlink(missing_ok=True)
    return {'pid': pid, 'source_file': original, 'scene': bpy.context.scene.name, 'copy': str(target)}


def _probe(worker):
    from handoff_protocol import STATUS_CODE
    from interactive_session import bridge_request
    info = bridge_request('127.0.0.1', worker['port'], STATUS_CODE, timeout=30)
    if not isinstance(info, dict) or info.get('pid') != worker['pid'] or info.get('background') is not True:
        raise RuntimeError('The active headless worker changed before the model could be displayed.')
    return info


def _stamp(path):
    info = path.stat()
    return [info.st_mtime_ns, info.st_size]


def _snapshot(base, worker, state, info):
    from headless_session import read_json, write_json
    from interactive_session import bridge_request
    token = state['token']
    folder = Path(base).resolve() / 'display-copies' / token
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    receipt = folder / 'latest.json'
    generation = info['generation']
    if generation is not None and receipt.is_file():
        previous = read_json(receipt)
        name = previous.get('name', '')
        if name == Path(name).name and name.endswith('.blend') and previous.get('generation') == generation:
            path = folder / name
            if path.is_file() and previous['stamp'] == _stamp(path):
                return path, info, False
    stem = Path(info['file']).stem if info['file'] else info['scene']
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '-', stem)[:60].strip(' .') or 'Scene'
    copy = folder / f'{stem} - working copy {uuid.uuid4().hex[:12]}.blend'
    code = ("import runpy\n"
            f"helper = runpy.run_path({str(Path(__file__).resolve())!r})['save_working_copy']\n"
            f"result = helper({str(copy)!r}, {worker['pid']!r}, {token!r})")
    saved = bridge_request('127.0.0.1', worker['port'], code, timeout=300)
    if not isinstance(saved, dict) or saved.get('pid') != worker['pid'] or saved.get('copy') != str(copy):
        raise RuntimeError('The headless worker did not confirm the intended display copy.')
    # A status probe is read-only on a current worker. Reuse this copy only when
    # the save itself was the single intervening request. A 0.5.3 worker has no
    # generation counter; capture it afresh rather than trusting an old file.
    concurrent = None
    if generation is not None:
        after = _probe(worker)
        concurrent = after['generation'] != generation + 1
        if not concurrent:
            write_json(receipt, {'generation': after['generation'], 'name': copy.name, 'stamp': _stamp(copy)})
    return copy, {'scene': saved['scene'], 'file': saved['source_file']}, concurrent


def display_scene(path, pid, name):
    """Run only in the new UI after checking its exact process and open file."""
    import bpy
    if (os.getpid() != pid or bpy.app.background or not bpy.data.filepath
            or Path(bpy.data.filepath).resolve() != Path(path).resolve()):
        raise RuntimeError('Display window or file changed during the handoff.')
    scene = bpy.data.scenes.get(name)
    if scene is None:
        raise RuntimeError('The source scene is missing from the display file.')
    window = bpy.context.window or bpy.context.window_manager.windows[0]
    if window.scene != scene:
        window.scene = scene
    frame = 'unavailable'
    area = max((a for a in window.screen.areas if a.type == 'VIEW_3D'),
               key=lambda a: a.width * a.height, default=None)
    if area:
        region = next((r for r in area.regions if r.type == 'WINDOW'), None)
        if region:
            with bpy.context.temp_override(window=window, area=area, region=region):
                geometry = {'MESH', 'CURVE', 'CURVES', 'SURFACE', 'META', 'FONT', 'VOLUME',
                            'POINTCLOUD', 'GREASEPENCIL'}
                selected = any(obj.type in geometry and obj.visible_get(view_layer=window.view_layer,
                                                                         viewport=area.spaces.active)
                               for obj in bpy.context.selected_objects)
                try:
                    if selected and bpy.ops.view3d.view_selected.poll():
                        if 'FINISHED' in bpy.ops.view3d.view_selected(use_all_regions=False):
                            frame = 'selection'
                    elif bpy.ops.view3d.view_all.poll():
                        if 'FINISHED' in bpy.ops.view3d.view_all(use_all_regions=False, center=False):
                            frame = 'scene'
                except RuntimeError:
                    pass  # Some saved workspace contexts do not permit viewport navigation.
    return dict(pid=os.getpid(), file=bpy.data.filepath, scene=window.scene.name, frame=frame,
                dirty=bool(bpy.data.is_dirty))


def _select_scene(displayed, path, name):
    from interactive_session import bridge_request
    code = ("import runpy\n"
            f"helper = runpy.run_path({str(Path(__file__).resolve())!r})['display_scene']\n"
            f"result = helper({str(path)!r}, {displayed['pid']!r}, {name!r})")
    actual = bridge_request(displayed['host'], displayed['port'], code, timeout=30)
    if (not isinstance(actual, dict) or actual.get('pid') != displayed['pid']
            or actual.get('scene') != name or Path(actual['file']).resolve() != path):
        raise RuntimeError('Could not verify the source scene in the new Blender window.')
    return actual


def transfer(base, worker):
    """Hand off one verified scene; the UI receiver preserves occupied windows."""
    from headless_session import file_lock, read_session, session_directory
    from interactive_handoff import open_display_file

    source = session_directory(base, worker['port'])
    with file_lock(source / 'manager.lock', timeout=60):
        state = read_session(source)
        if not state or state['pid'] != worker['pid'] or not (source / f"{state['token']}.ready").is_file():
            raise RuntimeError('The selected headless worker is no longer ready for display.')
        info = _probe(worker)
        original = Path(info['file']) if info['file'] else None
        use_original = bool(info['clean'] and original and original.is_file())
        concurrent = False
        if use_original:
            path = original.resolve()
            stamp = _stamp(path)
        else:
            path, info, concurrent = _snapshot(base, worker, state, info)
    displayed = open_display_file(base, path, fresh=True)
    if displayed['status'] == 'ready':
        if use_original and _stamp(path) != stamp:
            raise RuntimeError('The saved source changed while the display window was opening. Retry the handoff.')
        displayed.update(_select_scene(displayed, path, info['scene']))
    displayed['handoff'] = {
        'source_pid': worker['pid'], 'source_scene': info['scene'], 'source_file': info['file'],
        'display_file': str(path), 'kind': 'saved_file' if use_original else 'working_copy',
        'concurrent_source_activity_during_copy': concurrent,
    }
    return displayed
