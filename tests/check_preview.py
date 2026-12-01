"""Run with Blender --background --factory-startup --python-exit-code 1."""
import runpy
import struct
from pathlib import Path

import bpy

render = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts" / "scene_preview.py"))["render_preview"]
scene = bpy.context.scene
cube = scene.objects["Cube"]


def scene_state():
    return (scene.camera, bpy.context.view_layer.objects.active, tuple(bpy.context.selected_objects),
            bpy.data.filepath, bpy.data.is_dirty, len(bpy.data.objects), len(bpy.data.images),
            scene.render.filepath, scene.render.engine)


def preview():
    before = scene_state()
    status, detail, png = render()
    assert before == scene_state(), "Preview changed the scene"
    assert status == "ready", (status, detail)
    assert png.startswith(b"\x89PNG\r\n\x1a\n") and struct.unpack(">II", png[16:24]) == (480, 360)
    return png


first = preview()
cube.scale.x = 3
bpy.context.view_layer.update()
assert preview() != first, "Preview still shows the old geometry"
cube.hide_viewport = True
bpy.context.view_layer.update()
assert render()[0] == "empty", "Hidden geometry appeared in the preview"
print("PASS: shaded scene preview, shape change, hidden mesh and preserved scene state")
