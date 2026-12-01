"""Exercise scene handoff, subsequent UI edits and opening a named project in an isolated Windows profile."""
import hashlib
from pathlib import Path
import os
import sys

from check_headless import connect, execute, manage
from check_interactive_monitor import private_session, wait_for
from check_offline import call, control_data
from headless_session import process_alive
from interactive_session import bridge_request
from launch_blender_mcp import blender_executable, cache_directory, read_settings


SCENE = """
import bpy, os
part = bpy.data.objects.get("Headless only cube")
visible_in_ui = bool(part and not bpy.app.background and any(
    w.scene == bpy.context.scene and part.visible_get(view_layer=w.view_layer)
    and any(area.type == "VIEW_3D" for area in w.screen.areas) for w in bpy.context.window_manager.windows))
result = dict(pid=os.getpid(), background=bpy.app.background, file=bpy.data.filepath, scene=bpy.context.scene.name,
              visible_in_ui=visible_in_ui,
              headless_part='Headless only cube' in bpy.context.scene.objects,
              ui_part='UI only sphere' in bpy.context.scene.objects)
"""


def main():
    if os.name != "nt":
        sys.exit("This integration check requires Windows Blender and the session monitor.")
    executable = blender_executable(read_settings(cache_directory()))
    if not executable:
        sys.exit("Configure the Blender executable before running this check.")
    with private_session(executable) as (folder, env):
        source = folder / "Named project.blend"
        with connect(env) as client:
            headless = control_data(call(client, 2, "start_blender_session", {}))
            assert headless["active_mode"] == "headless" and headless["status"] == "ready", headless
            try:
                execute(client, 3, f"""
import bpy
bpy.context.scene.name = 'Saved baseline'
bpy.ops.wm.save_as_mainfile(filepath={str(source)!r}, check_existing=False)
bpy.context.scene.name = 'Unsaved headless working model'
bpy.ops.mesh.primitive_cube_add(size=0.015)
bpy.context.object.name = 'Headless only cube'
result = {{}}
""")
                digest = hashlib.sha256(source.read_bytes()).hexdigest()
                ui = control_data(call(client, 4, "start_blender_session", {"mode": "interactive"}))
                actual = execute(client, 5, SCENE)
                assert ui["active_mode"] == "interactive" and ui["pid"] == actual["pid"] != headless["pid"], (ui, actual)
                assert ui["file"] == actual["file"] and Path(ui["file"]).resolve() != source, (ui, actual)
                assert actual["scene"] == "Unsaved headless working model" and actual["headless_part"], actual
                assert not actual["background"] and actual["visible_in_ui"] and not actual["ui_part"], actual
                execute(client, 6, """
import bpy
bpy.ops.mesh.primitive_uv_sphere_add(radius=0.01)
bpy.context.object.name = 'UI only sphere'
result = {}
""")
                assert execute(client, 7, SCENE)["ui_part"]
                status = control_data(call(client, 8, "get_blender_session_status", {}))
                assert status["active_mode"] == "interactive" and status["interactive"]["pid"] == ui["pid"], status
                monitor = control_data(call(client, 9, "show_blender_monitor", {}))
                assert monitor["pid"] == ui["monitor"]["pid"], monitor
                with connect(env) as observer:
                    original = execute(observer, 2, SCENE)
                    assert original["pid"] == headless["pid"] and original["background"] and original["headless_part"], original
                    assert not original["ui_part"] and Path(original["file"]).resolve() == source, original

                named = control_data(call(client, 10, "start_blender_session",
                                          {"mode": "interactive", "blend_file": str(source)}))
                named_scene = execute(client, 11, SCENE)
                assert named["pid"] == named_scene["pid"] != ui["pid"], named
                assert Path(named_scene["file"]).resolve() == source and named_scene["scene"] == "Saved baseline", named_scene
                assert not named_scene["background"] and not named_scene["headless_part"] and not named_scene["ui_part"]
                previous = bridge_request(ui["host"], ui["port"], SCENE)
                assert previous["pid"] == ui["pid"] and previous["headless_part"] and previous["ui_part"], previous
                assert hashlib.sha256(source.read_bytes()).hexdigest() == digest
            finally:
                manage(env, "stop", "--discard")
                wait_for("test headless monitor shutdown", lambda: not process_alive(headless["monitor"]["pid"]))
    print("PASS headless default; unsaved model visible in UI; new edits routed to UI; named project opens separately")


if __name__ == "__main__":
    main()
