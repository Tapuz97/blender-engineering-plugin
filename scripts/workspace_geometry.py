"""Publish evaluated meshes for subscribed local MCP Apps on Blender's main thread."""
import base64
import hashlib
import json
import time

import bpy
import numpy as np

from headless_session import write_json


# A float32 vertex or uint32 triangle takes 16 bytes once base64 encoded.
# Keep the complete snapshot below 5 MiB, including object metadata.
MAX_RECORDS = 290_000
MAX_POINTS = 45_000
SUBSCRIPTION_SECONDS = 15


def _instances():
    objects = []
    for index, instance in enumerate(bpy.context.evaluated_depsgraph_get().object_instances):
        if index >= 4096 or len(objects) >= 256:
            return objects, True
        obj = instance.object
        if obj.type != 'MESH' or not instance.show_self or not obj.data.vertices:
            continue
        if not instance.is_instance and not obj.original.visible_get(view_layer=bpy.context.view_layer):
            continue
        # Blender invalidates the instance wrapper at the next iteration.
        # Freeze identity and transform now. Mesh data lives on the evaluated object.
        key = str(obj.original.session_uid)
        if instance.is_instance:
            parent = instance.parent
            owner = parent.original.session_uid if parent else 0
            key += f":{owner}:" + ".".join(map(str, instance.persistent_id))
        metadata = {"id": key, "name": obj.name}
        material = obj.active_material
        if material:
            rgb = np.clip(material.diffuse_color[:3], 0, 1)
            if np.ptp(rgb) > 0.01:
                srgb = np.where(rgb <= 0.0031308, 12.92 * rgb, 1.055 * rgb ** (1 / 2.4) - 0.055)
                metadata["color"] = "#" + bytes(np.rint(srgb * 255).astype(np.uint8)).hex()
        mesh = obj.data
        triangles = len(mesh.loops) - 2 * len(mesh.polygons)
        objects.append((len(mesh.vertices) + triangles, metadata, mesh, np.array(instance.matrix_world)))
    return objects, False


def _encode(array, dtype):
    return base64.b64encode(array.astype(dtype, copy=False).tobytes()).decode("ascii")


def scene_snapshot():
    """World-space Blender coordinates, Z up, with physical scale in meters per unit."""
    scene = bpy.context.scene
    settings = scene.unit_settings
    scale = 1.0 if settings.system == 'NONE' else settings.scale_length
    parts, limited = _instances()
    records = MAX_RECORDS
    points = MAX_POINTS
    objects = []
    # Keep small parts exact even if one very dense STL needs a point preview.
    for i, (cost, item, mesh, matrix) in enumerate(sorted(parts, key=lambda part: part[0])):
        remaining = len(parts) - i
        rotation = matrix[:3, :3].T
        if cost <= records - (remaining - 1) and len(mesh.polygons):
            mesh.calc_loop_triangles()
            vertices = np.empty((len(mesh.vertices), 3), dtype=np.float32)
            mesh.vertices.foreach_get("co", vertices.ravel())
            triangles = np.empty((len(mesh.loop_triangles), 3), dtype=np.int32)
            mesh.loop_triangles.foreach_get("vertices", triangles.ravel())
            if np.linalg.det(rotation) < 0:
                triangles = triangles[:, ::-1]
            records -= cost
            item["indices"] = _encode(triangles, "<u4")
        else:
            limited = True
            count = min(len(mesh.vertices), records // remaining, points // remaining)
            if not count:
                continue
            sample = np.linspace(0, len(mesh.vertices) - 1, count, dtype=int)
            vertices = np.array([mesh.vertices[int(j)].co[:] for j in sample])
            records -= count
            points -= count
            item["indices"] = ""
        xyz = (vertices @ rotation + matrix[:3, 3]).astype("<f4")
        if not np.isfinite(xyz).all():
            limited = True
            continue
        item["positions"] = _encode(xyz, "<f4")
        item["bounds"] = [xyz.min(axis=0).tolist(), xyz.max(axis=0).tolist()]
        objects.append(item)
    objects.sort(key=lambda item: (item["name"], item["id"]))
    bounds = None
    if objects:
        corners = np.concatenate([item["bounds"] for item in objects])
        bounds = [corners.min(axis=0).tolist(), corners.max(axis=0).tolist()]
    data = dict(scene=scene.name, file=bpy.data.filepath, unitScale=scale,
                status="ready", objects=objects, bounds=bounds)
    if limited:
        data.update(status="limited", detail="Some geometry is sampled or omitted to keep the viewer responsive.")
    elif not objects:
        data.update(status="empty", detail="No visible meshes in this scene.")
    return data


def snapshot_with_revision():
    """An unchanged model keeps its revision even after a read-only Blender request."""
    try:
        data = scene_snapshot()
    except Exception:
        # A workspace update must never interrupt the Blender Lab listener.
        data = dict(scene="", file="", unitScale=1.0, status="error", objects=[], bounds=None,
                    detail="Blender could not read this scene. Retrying shortly.")
    data["revision"] = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:24]
    return data


class WorkspacePublisher:
    """Keep one snapshot and revision for all views of a single Blender session."""

    def __init__(self, directory, token):
        self.enabled = directory / f"{token}.workspace-enabled"
        self.snapshot = directory / f"{token}.workspace.json"
        self.version = directory / f"{token}.workspace-revision"
        self.stage = directory / f"{token}.workspace-revision.tmp"
        self.generation = None
        self.revision = None
        self.next_refresh = 0

    def clear(self):
        self.generation = None
        self.revision = ""
        for path in (self.version, self.snapshot, self.stage):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                return  # Retry when a concurrent reader releases the snapshot.
        self.revision = None

    def refresh(self, generation):
        try:
            active = time.time() - self.enabled.stat().st_mtime < SUBSCRIPTION_SECONDS
            if not active:
                self.enabled.unlink(missing_ok=True)
        except FileNotFoundError:
            active = False
        except OSError:
            return
        if not active:
            if self.revision is not None:
                self.clear()
            return
        if self.generation == generation or time.monotonic() < self.next_refresh:
            return
        data = snapshot_with_revision()
        self.next_refresh = time.monotonic() + (3 if data["status"] == "error" else 0.7)
        revision = data["revision"]
        if self.revision != revision:
            try:
                write_json(self.snapshot, data)
                self.stage.write_text(revision, encoding="ascii")
                self.stage.replace(self.version)
            except OSError:
                self.revision = ""  # Retry incomplete publication or clean it up on expiry.
                return
            self.revision = revision
        if data["status"] != "error":
            self.generation = generation
