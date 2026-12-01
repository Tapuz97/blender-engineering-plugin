"""Fixed read-only probe understood by new workers and safe to run on older ones."""

STATUS_CODE = (
    "import bpy, os\n"
    "result = dict(pid=os.getpid(), background=bpy.app.background, file=bpy.data.filepath, "
    "scene=bpy.context.scene.name, dirty=bpy.data.is_dirty, clean=False, generation=None)"
)
