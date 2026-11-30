"""Run with Blender in background, factory startup, and --python-exit-code 1."""
import bpy
from pathlib import Path
import hashlib
import runpy
import tempfile

api = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts" / "save_revision.py"))
with tempfile.TemporaryDirectory(prefix="blender-revision-") as folder:
    root = Path(folder)
    original = root / "bracket.blend"
    revision = root / "bracket-r02.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(original))
    original_hash = hashlib.sha256(original.read_bytes()).digest()
    obj = bpy.context.scene.objects["Cube"]
    obj.location.x = 3.0
    assert api["revision_status"](revision, "edit-1")["status"] == "available"
    assert api["save_revision"](revision, "edit-1")["status"] == "saved"
    revision_hash = hashlib.sha256(revision.read_bytes()).digest()
    assert api["save_revision"](revision, "edit-1")["status"] == "saved"
    try:
        api["save_revision"](revision, "different-request")
    except FileExistsError:
        pass
    else:
        raise AssertionError("Refused overwrite expected")
    assert hashlib.sha256(original.read_bytes()).digest() == original_hash
    assert hashlib.sha256(revision.read_bytes()).digest() == revision_hash
    assert set(root.iterdir()) == {original, revision}
    assert Path(bpy.data.filepath) == revision
    assert bpy.context.scene.objects["Cube"].location.x == 3.0
    bpy.ops.wm.open_mainfile(filepath=str(revision))
    assert bpy.context.scene.objects["Cube"].location.x == 3.0
    print("PASS: one editable revision, unchanged source, idempotent retry and conflict refusal")
