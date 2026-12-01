"""Read-only, flat-shaded isometric preview of the evaluated mesh instances."""
import struct
import zlib

import bpy
import numpy as np


WIDTH, HEIGHT = 480, 360
# Orthogonal horizontal, vertical and depth axes for a fixed isometric view.
BASIS = np.array(((1, 1, 0), (-1, 1, 2), (1, -1, 1)), dtype=float)
BASIS /= np.linalg.norm(BASIS, axis=1)[:, None]
LIGHT_BACKGROUND = (238, 242, 245)
DARK_BACKGROUND = (32, 36, 39)


def _mesh_instances():
    meshes = []
    truncated = False
    for i, instance in enumerate(bpy.context.evaluated_depsgraph_get().object_instances):
        if i >= 4096 or len(meshes) >= 256:
            truncated = True
            break
        obj = instance.object
        if obj.type != 'MESH' or not instance.show_self or not len(obj.data.vertices):
            continue
        if not instance.is_instance and not obj.original.visible_get(view_layer=bpy.context.view_layer):
            continue
        matrix = np.array(instance.matrix_world)
        transform = matrix[:3, :3].T @ BASIS.T
        translation = matrix[:3, 3] @ BASIS.T
        bounds = np.array(obj.bound_box) @ transform + translation
        if np.isfinite(bounds).all():
            meshes.append((obj.data, transform, translation, bounds))
    return meshes, truncated


def _points(meshes, total, scale, center, background):
    # A dense imported STL still gets a bounded preview without allocating its
    # entire evaluated triangle mesh or copying millions of vertex positions.
    parts = []
    for mesh, transform, shift, _ in meshes:
        count = len(mesh.vertices)
        sample = min(count, max(1, round(45_000 * count / total)))
        indices = np.linspace(0, count - 1, sample, dtype=int)
        coords = np.array([mesh.vertices[int(i)].co[:] for i in indices])
        parts.append((coords @ transform + shift - center) * scale)
    xyz = np.concatenate(parts)
    xyz = xyz[np.isfinite(xyz).all(axis=1)]
    image = np.full((HEIGHT, WIDTH, 3), background, dtype=np.uint8)
    if not len(xyz):
        return image
    x = np.rint(WIDTH / 2 + xyz[:, 0]).astype(int)
    y = np.rint(HEIGHT / 2 - xyz[:, 1]).astype(int)
    z = xyz[:, 2]
    depth = np.full((HEIGHT, WIDTH), -np.inf)
    for dx, dy in ((0, 0), (1, 0), (0, 1), (1, 1)):
        xx, yy = x + dx, y + dy
        valid = (xx >= 0) & (xx < WIDTH) & (yy >= 0) & (yy < HEIGHT)
        np.maximum.at(depth, (yy[valid], xx[valid]), z[valid])
    filled = np.isfinite(depth)
    intensity = (depth[filled] - z.min()) / max(float(np.ptp(z)), 1e-8)
    image[filled] = np.array([53, 83, 107]) + intensity[:, None] * [66, 68, 66]
    return image


def _surface(meshes, scale, center, background):
    parts = []
    for mesh, transform, shift, _ in meshes:
        if not len(mesh.polygons):
            continue
        mesh.calc_loop_triangles()
        verts = np.empty((len(mesh.vertices), 3), dtype=np.float32)
        mesh.vertices.foreach_get('co', verts.ravel())
        faces = np.empty((len(mesh.loop_triangles), 3), dtype=np.int32)
        mesh.loop_triangles.foreach_get('vertices', faces.ravel())
        parts.append(((verts @ transform + shift - center) * scale)[faces])
    if not parts:
        return None
    tris = np.concatenate(parts)
    tris = tris[np.isfinite(tris).all(axis=(1, 2))]
    normals = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    visible = np.abs(normals[:, 2]) > 1e-7
    tris, normals = tris[visible], normals[visible]
    if not len(tris):
        return None
    normals *= np.sign(normals[:, 2, None]) / np.linalg.norm(normals, axis=1)[:, None]
    light = np.clip(normals @ [-0.38, 0.74, 0.55], 0, 1)
    colors = (np.array([69, 98, 122]) + light[:, None] * [101, 96, 87]).astype(np.uint8)
    # Long thin faces are common around bores and chamfers. Enumerating their
    # scanline spans keeps cost proportional to coverage, not bounding boxes.
    for divisor in (1, 2, 4):
        canvas = _raster(tris, colors, divisor, background)
        if canvas is not None:
            return canvas if divisor == 1 else canvas.repeat(divisor, axis=0).repeat(divisor, axis=1)
    return None


def _raster(tris, colors, divisor, background):
    width, height = WIDTH // divisor, HEIGHT // divisor
    x = (tris[:, :, 0] + WIDTH / 2) / divisor
    y = (HEIGHT / 2 - tris[:, :, 1]) / divisor
    z = tris[:, :, 2]
    y_min = np.maximum(0, np.ceil(y.min(axis=1) - 0.5)).astype(int)
    y_end = np.minimum(height, np.ceil(y.max(axis=1) - 0.5)).astype(int)
    heights = np.maximum(y_end - y_min, 0)
    if heights.sum() > 700_000:
        return None
    faces = np.repeat(np.arange(len(tris)), heights)
    rows = np.arange(len(faces)) - (np.cumsum(heights) - heights)[faces] + y_min[faces]
    cy = rows + 0.5
    left = np.full(len(rows), np.inf)
    right = np.full(len(rows), -np.inf)
    for a, b in ((0, 1), (1, 2), (2, 0)):
        y0, y1 = y[faces, a], y[faces, b]
        crosses = ((y0 <= cy) & (cy < y1)) | ((y1 <= cy) & (cy < y0))
        idx = faces[crosses]
        at = (cy[crosses] - y0[crosses]) / (y1[crosses] - y0[crosses])
        hit = x[idx, a] + at * (x[idx, b] - x[idx, a])
        left[crosses] = np.minimum(left[crosses], hit)
        right[crosses] = np.maximum(right[crosses], hit)
    valid = np.isfinite(left)
    faces, rows = faces[valid], rows[valid]
    x_min = np.maximum(0, np.ceil(left[valid] - 0.5 - 1e-7)).astype(int)
    x_end = np.minimum(width, np.floor(right[valid] - 0.5 + 1e-7) + 1).astype(int)
    counts = np.maximum(x_end - x_min, 0)
    offsets = np.concatenate(([0], np.cumsum(counts)))
    if offsets[-1] > 5_000_000:
        return None
    bx, by, bz = x[:, 1] - x[:, 0], y[:, 1] - y[:, 0], z[:, 1] - z[:, 0]
    cx, cy, cz = x[:, 2] - x[:, 0], y[:, 2] - y[:, 0], z[:, 2] - z[:, 0]
    det = bx * cy - by * cx
    dzdx = (bz * cy - by * cz) / det
    dzdy = (bx * cz - bz * cx) / det
    depth = np.full(width * height, -np.inf)
    canvas = np.full((width * height, 3), background, dtype=np.uint8)
    i = 0
    while i < len(faces):
        end = int(offsets.searchsorted(offsets[i] + 120_000, side='right')) - 1
        spans = np.repeat(np.arange(i, end), counts[i:end])
        xx = x_min[spans] + np.arange(offsets[i], offsets[end]) - offsets[spans]
        yy = rows[spans]
        f = faces[spans]
        dist = z[f, 0] + dzdx[f] * (xx + 0.5 - x[f, 0]) + dzdy[f] * (yy + 0.5 - y[f, 0])
        pixels = yy * width + xx
        np.maximum.at(depth, pixels, dist)
        closest = dist >= depth[pixels]
        canvas[pixels[closest]] = colors[f[closest]]
        i = end
    return canvas.reshape(height, width, 3)


def _png(image):
    def chunk(kind, data):
        return (struct.pack('>I', len(data)) + kind + data
                + struct.pack('>I', zlib.crc32(kind + data)))
    rows = b''.join(b'\0' + row.tobytes() for row in image)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', WIDTH, HEIGHT, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(rows, 3)) + chunk(b'IEND', b''))


def render_preview(*, dark=False):
    """Return status, a display caption, and PNG bytes for the current scene."""
    background = DARK_BACKGROUND if dark else LIGHT_BACKGROUND
    meshes, truncated = _mesh_instances()
    if not meshes:
        return ('unavailable', 'Scene exceeds the preview limit.', None) if truncated else (
            'empty', 'There are no visible meshes in this scene.', None)
    bounds = np.concatenate([part[3] for part in meshes])
    low, high = bounds.min(axis=0), bounds.max(axis=0)
    center = (low + high) * 0.5
    scale = min(WIDTH / max(high[0] - low[0], 1e-8), HEIGHT / max(high[1] - low[1], 1e-8)) * 0.84
    vertices = sum(len(mesh.vertices) for mesh, *_ in meshes)
    triangles = sum(len(mesh.loops) - 2 * len(mesh.polygons) for mesh, *_ in meshes)
    image = None
    if not truncated and vertices <= 65_000 and 0 < triangles <= 35_000:
        image = _surface(meshes, scale, center, background)
    if image is None:
        image = _points(meshes, vertices, scale, center, background)
        detail = 'Sampled points ײ²ֲ· partial scene' if truncated else 'Sampled points'
        return 'limited', detail, _png(image)
    return 'ready', 'Shaded mesh', _png(image)
