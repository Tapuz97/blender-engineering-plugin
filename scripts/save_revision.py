"""Publish a new .blend without overwriting an existing revision and continue in the new revision."""
import hashlib
import os
from pathlib import Path
import tempfile

import bpy


def _target(destination):
    path = Path(destination)
    if not path.is_absolute() or path.suffix.lower() != ".blend":
        raise ValueError("Provide an absolute .blend destination.")
    return path.resolve()


def _receipt(request_id):
    if not isinstance(request_id, str) or not request_id.strip():
        raise ValueError("Provide a stable nonempty request ID.")
    return ".engineering-" + hashlib.sha256(request_id.encode()).hexdigest()[:40]


def revision_status(destination, request_id):
    """Inspect a saved revision after an uncertain response. No scene modifications."""
    path = _target(destination)
    receipt = _receipt(request_id)
    if not path.exists():
        return {"status": "available", "path": str(path)}
    if bpy.data.filepath and Path(bpy.data.filepath).resolve() == path:
        exists = receipt in bpy.data.texts
    else:
        with bpy.data.libraries.load(str(path), link=False) as (source, _):
            exists = receipt in source.texts
    return {"status": "saved" if exists else "occupied", "path": str(path)}


def save_revision(destination, request_id):
    """Call once after verified changes. Use a fresh request ID per modeling request."""
    path = _target(destination)
    status = revision_status(path, request_id)
    if status["status"] == "saved":
        return status
    if status["status"] != "available":
        raise FileExistsError(path)
    receipt = _receipt(request_id)
    if bpy.data.texts.get(receipt):
        raise ValueError("Request ID already present in this scene. Inspect the previous revision.")
    # Stage alongside the final path so Blender's relative asset paths remain valid.
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".blend", delete=False) as tmp:
        stage = Path(tmp.name)
    stage.unlink()
    marker = None
    try:
        marker = bpy.data.texts.new(receipt)
        marker.use_fake_user = True
        marker.write("Blender Engineering revision receipt")
        state = bpy.ops.wm.save_as_mainfile(filepath=str(stage), copy=True, relative_remap=True)
        if "FINISHED" not in state or not stage.is_file():
            raise OSError("Blender did not finish saving the revision.")
        # Publish without clobbering a concurrent writer.
        if os.name == "nt":
            stage.rename(path)
        else:
            os.link(stage, path)
    finally:
        if marker is not None:
            bpy.data.texts.remove(marker)
        stage.unlink(missing_ok=True)
    receipt_status = revision_status(path, request_id)
    if receipt_status["status"] != "saved":
        raise OSError("The new revision could not be verified.")
    # Continue editing the confirmed copy so a later Ctrl+S targets the new file.
    # Do this only for a fresh save; a retry must not discard later unsaved edits.
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False)
    return dict(receipt_status, active_path=bpy.data.filepath)
