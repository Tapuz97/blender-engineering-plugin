"""Run with Blender --background --factory-startup --python-exit-code 1."""
import base64
import json
import os
from pathlib import Path
import sys
import tempfile

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import workspace_geometry as workspace


def geometry(item):
    xyz = np.frombuffer(base64.b64decode(item["positions"]), dtype="<f4").reshape(-1, 3)
    faces = np.frombuffer(base64.b64decode(item["indices"]), dtype="<u4").reshape(-1, 3)
    return xyz, faces


scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 0.001
cube = scene.objects["Cube"]
cube.location = (12, 0, 2)
cube.scale.x = -3
array = cube.modifiers.new("Test repeated part", "ARRAY")
array.count = 2
array.relative_offset_displace = (0, 2, 0)
bpy.context.view_layer.update()


def state():
    return (bpy.context.view_layer.objects.active, tuple(bpy.context.selected_objects),
            bpy.data.filepath, bpy.data.is_dirty, len(bpy.data.objects), len(bpy.data.meshes),
            len(cube.modifiers), tuple(cube.location), tuple(cube.scale))


before = state()
first = workspace.snapshot_with_revision()
assert before == state()
assert first["status"] == "ready" and np.isclose(first["unitScale"], 0.001)
assert first["bounds"] == [[9, -1, 1], [15, 5, 3]], first["bounds"]
part, = first["objects"]
vertices, faces = geometry(part)
assert vertices.shape == (16, 3) and faces.shape == (24, 3)
a, b, c = vertices[faces].transpose(1, 0, 2)
volume = np.einsum("ij,ij", a, np.cross(b, c)) / 6
assert np.isclose(volume, 48), "Negative scale should preserve outward face winding"
assert first == workspace.snapshot_with_revision()

cube.name = "Model"
collection = cube.users_collection[0]
duplicate = bpy.data.objects.new("Collection instance", None)
scene.collection.objects.link(duplicate)
duplicate.instance_type = 'COLLECTION'
duplicate.instance_collection = collection
duplicate.location.x = 40
bpy.context.view_layer.update()
instanced = workspace.snapshot_with_revision()
assert len(instanced["objects"]) == 2 and instanced["bounds"][1][0] == 55
ids = {item["id"] for item in instanced["objects"]}
assert len(ids) == 2 and part["id"] in ids
assert ids == {item["id"] for item in workspace.snapshot_with_revision()["objects"]}
duplicate.hide_viewport = True
bpy.context.view_layer.update()

workspace.MAX_RECORDS = 10
limited = workspace.snapshot_with_revision()
assert limited["status"] == "limited"
vertices, faces = geometry(limited["objects"][0])
assert len(vertices) == 10 and not len(faces)

with tempfile.TemporaryDirectory() as temp:
    publisher = workspace.WorkspacePublisher(Path(temp), "fixture")
    publisher.refresh(0)
    assert not list(Path(temp).iterdir()), "A closed viewer should do no work"
    publisher.enabled.touch()
    publisher.refresh(0)
    assert publisher.version.read_text() == limited["revision"]
    stamp = publisher.snapshot.stat().st_mtime_ns
    publisher.next_refresh = 0
    publisher.refresh(1)
    assert publisher.snapshot.stat().st_mtime_ns == stamp
    cube.hide_viewport = True
    bpy.context.view_layer.update()
    publisher.next_refresh = 0
    publisher.refresh(2)
    empty = json.loads(publisher.snapshot.read_text())
    assert empty["status"] == "empty" and not empty["objects"] and empty["bounds"] is None
    assert publisher.version.read_text() == empty["revision"] != limited["revision"]
    os.utime(publisher.enabled, (1, 1))
    publisher.refresh(2)
    assert not list(Path(temp).iterdir()), "Expired subscription should release the cache"
print("PASS: evaluated geometry, mirrored winding, instances, stable IDs, bounded output and subscription expiry")
