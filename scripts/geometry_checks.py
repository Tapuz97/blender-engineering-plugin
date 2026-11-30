"""Read-only geometry checks for Blender 5.x. All returned lengths are millimetres."""

import math
import struct
from collections import defaultdict
from pathlib import Path

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree


def _mesh_data(name):
    obj = bpy.context.scene.objects.get(name)
    if obj is None or obj.type != 'MESH':
        raise ValueError(f"Expected a mesh object in the current scene: {name!r}")
    if obj.data.is_editmode:
        raise ValueError(f"Mesh {name!r} is in Edit Mode. Finish the edit before measuring evaluated geometry.")
    deps = bpy.context.evaluated_depsgraph_get()
    evaluated = obj.evaluated_get(deps)
    mesh = evaluated.to_mesh()
    try:
        mesh.calc_loop_triangles()
        # With unit display disabled, use Blender's conventional 1 unit = 1 metre.
        units = bpy.context.scene.unit_settings
        scale = 1000.0 * (1.0 if units.system == 'NONE' else units.scale_length)
        points = [(evaluated.matrix_world @ v.co) * scale for v in mesh.vertices]
        triangles = [tuple(t.vertices) for t in mesh.loop_triangles]
        surface_edges = {tuple(sorted(k)) for p in mesh.polygons for k in p.edge_keys}
        loose = sum(1 for e in mesh.edges if tuple(sorted(e.vertices)) not in surface_edges)
        return points, triangles, loose
    finally:
        evaluated.to_mesh_clear()


def _analyze(points, triangles, loose=0):
    if not points or not triangles or not all(math.isfinite(n) for p in points for n in p):
        raise ValueError("Expected a nonempty triangular surface with finite coordinates")
    dimensions = [max(p[i] for p in points) - min(p[i] for p in points) for i in range(3)]
    edges = defaultdict(list)
    vertex_links = defaultdict(list)
    faces_seen = set()
    duplicates = degenerate = 0
    for face in triangles:
        a, b, c = face
        face_key = tuple(sorted(face))
        duplicates += face_key in faces_seen
        faces_seen.add(face_key)
        degenerate += (points[b] - points[a]).cross(points[c] - points[a]).length <= 1e-12
        for i, j, opposite in ((a, b, c), (b, c, a), (c, a, b)):
            edges[min(i, j), max(i, j)].append(i < j)
            vertex_links[i].append((j, opposite))
    # A pinched vertex may have two disconnected face fans even when every edge has two faces.
    pinched = 0
    for links in vertex_links.values():
        neighbors = defaultdict(set)
        for j, k in links:
            neighbors[j].add(k)
            neighbors[k].add(j)
        stack, visited = [next(iter(neighbors))], set()
        while stack:
            j = stack.pop()
            if j not in visited:
                visited.add(j)
                stack.extend(neighbors[j] - visited)
        pinched += len(visited) != len(neighbors)
    counts = {
        'boundary_edges': sum(len(d) == 1 for d in edges.values()),
        'overused_edges': sum(len(d) > 2 for d in edges.values()),
        'inconsistent_winding_edges': sum(len(d) == 2 and d[0] == d[1] for d in edges.values()),
        'pinched_vertices': pinched, 'loose_edges': loose,
        'unused_vertices': len(points) - len(vertex_links),
        'duplicate_triangles': duplicates, 'degenerate_triangles': degenerate,
    }
    tree = BVHTree.FromPolygons(points, triangles, all_triangles=True)
    counts['nonadjacent_intersections'] = sum(
        1 for i, j in tree.overlap(tree) if i < j and set(triangles[i]).isdisjoint(triangles[j])
    )
    return {
        'dimensions_mm': dimensions, 'vertices': len(points), 'triangles': len(triangles),
        'issues': counts, 'mesh_checks_passed': not any(counts.values()),
        'limits': 'Exact-coordinate topology. BVH intersection checks skip faces sharing a vertex; coplanar overlaps may be missed. Wall thickness, orientation of closed shells and toolpaths are not checked.',
    }


def inspect_mesh(object_name):
    """Measure one evaluated mesh, including modifiers and its world transform."""
    return dict(object=object_name, **_analyze(*_mesh_data(object_name)))


def _read_stl(path):
    data = Path(path).read_bytes()
    size = struct.unpack_from('<I', data, 80)[0] if len(data) >= 84 else 0
    vertices = {}
    points, faces = [], []

    def triangle(coords):
        indices = []
        for vertex in coords:
            if vertex not in vertices:
                vertices[vertex] = len(points)
                points.append(Vector(vertex))
            indices.append(vertices[vertex])
        faces.append(tuple(indices))

    if len(data) == 84 + size * 50:
        for entry in struct.iter_unpack('<12fH', memoryview(data)[84:]):
            triangle((entry[3:6], entry[6:9], entry[9:12]))
    else:
        # Parse the complete ASCII grammar so truncated files cannot pass on bounds alone.
        lines = iter(line.split() for line in data.decode('ascii').splitlines() if line.strip())
        def expect(tokens):
            line = next(lines, [])
            if [t.lower() for t in line] != tokens:
                raise ValueError(f"Malformed ASCII STL: expected {' '.join(tokens)}")
        for line in lines:
            if line[0].lower() != 'solid':
                raise ValueError("Malformed ASCII STL solid")
            for line in lines:
                if line[0].lower() == 'endsolid':
                    break
                if [t.lower() for t in line[:2]] != ['facet','normal'] or len(line) != 5:
                    raise ValueError("Malformed ASCII STL facet")
                expect(['outer','loop'])
                face = []
                for _ in range(3):
                    line = next(lines, [])
                    if len(line) != 4 or line[0].lower() != 'vertex':
                        raise ValueError("Malformed ASCII STL vertex")
                    face.append(tuple(map(float, line[1:])))
                expect(['endloop'])
                expect(['endfacet'])
                triangle(face)
            else:
                raise ValueError("Missing ASCII STL endsolid")
    return points, faces


def verify_stl(path, expected_mm, tolerance_mm=0.05):
    """Reopen an actual STL, interpret its numbers as mm, compare XYZ and inspect topology."""
    if (len(expected_mm) != 3 or any(not math.isfinite(x) or x < 0 for x in expected_mm)
            or not math.isfinite(tolerance_mm) or tolerance_mm < 0):
        raise ValueError("Expected three nonnegative dimensions and a nonnegative tolerance in mm")
    report = _analyze(*_read_stl(path))
    errors = [abs(measured - expected) for measured, expected in zip(report['dimensions_mm'], expected_mm)]
    return dict(report, path=str(path), units='STL coordinates interpreted as mm',
                dimension_errors_mm=errors, tolerance_mm=tolerance_mm,
                passed=report['mesh_checks_passed'] and max(errors) <= tolerance_mm)


def _point_segment(point, a, b):
    ab = b - a
    t = min(1.0, max(0.0, (point-a).dot(ab)/ab.length_squared)) if ab.length_squared else 0.0
    return (point - (a + t*ab)).length


def _edge_gap(a, b, c, d):
    u, v, w = b-a, d-c, a-c
    aa, bb, cc = u.dot(u), u.dot(v), v.dot(v)
    # Cross products avoid subtracting nearly equal dot products for near-parallel edges.
    normal = u.cross(v)
    determinant = normal.length_squared
    if determinant > 0 and aa > 0 and cc > 0:
        s = v.cross(w).dot(normal) / determinant
        t = u.cross(w).dot(normal) / determinant
        if 0 <= s <= 1 and 0 <= t <= 1:
            return (w + s*u - t*v).length
    return min(_point_segment(a,c,d), _point_segment(b,c,d),
               _point_segment(c,a,b), _point_segment(d,a,b))


def _inside(point, points, triangles):
    # Generalized winding of a closed oriented surface, including nested cavity shells.
    total = 0.0
    for i,j,k in triangles:
        a,b,c = points[i]-point, points[j]-point, points[k]-point
        la,lb,lc = a.length, b.length, c.length
        numerator = a.dot(b.cross(c))
        denominator = la*lb*lc + a.dot(b)*lc + b.dot(c)*la + c.dot(a)*lb
        total += 2.0 * math.atan2(numerator, denominator)
    turns = abs(total / (4.0*math.pi))
    if abs(turns - round(turns)) > 0.01:
        return None
    return round(turns) > 0


def _representatives(triangles):
    links = defaultdict(set)
    for a,b,c in triangles:
        links[a].update((b,c))
        links[b].update((a,c))
        links[c].update((a,b))
    remaining = set(links)
    while remaining:
        vertex = remaining.pop()
        yield vertex
        stack = [vertex]
        while stack:
            following = links[stack.pop()] & remaining
            remaining.difference_update(following)
            stack.extend(following)


def _edges(points, triangles):
    ids = {tuple(sorted((a,b))) for tri in triangles for a,b in zip(tri, tri[1:]+tri[:1])}
    return [(points[i],points[j]) for i,j in ids]


def _edge_indexes(edges):
    # Group by length so a single long edge does not inflate every midpoint search.
    groups = defaultdict(list)
    for idx, (p, q) in enumerate(edges):
        radius = (q - p).length / 2
        groups[math.frexp(radius)[1]].append((idx, (p + q) / 2, radius))
    indexes = []
    for group in groups.values():
        tree = KDTree(len(group))
        for idx, center, _ in group:
            tree.insert(center, idx)
        tree.balance()
        indexes.append((tree, max(row[2] for row in group)))
    return indexes


def check_fit(part_name, obstacle_name, *, epsilon_mm=0.0001, edge_pair_budget=2000000):
    """Static clearance of two evaluated objects. A budget overrun yields an indeterminate result."""
    if part_name == obstacle_name or not math.isfinite(epsilon_mm) or epsilon_mm < 0 or edge_pair_budget < 0:
        raise ValueError("Expected distinct objects and nonnegative tolerances/budget")
    left = _mesh_data(part_name)
    right = _mesh_data(obstacle_name)
    def report(status, clearance=None):
        return {'part':part_name, 'obstacle':obstacle_name, 'status':status, 'clearance_mm':clearance,
                'epsilon_mm':epsilon_mm, 'method':'Evaluated world-space triangles, BVH intersection, vertex-face and segment-segment distances, component-wise solid winding.',
                'limits':'Static pose only. Touch and penetration both block clearance. Requires closed consistently oriented solids. An inconclusive check gives no clearance.'}
    if not all(_analyze(*data)['mesh_checks_passed'] for data in (left,right)):
        return report('indeterminate_mesh')
    a, fa, _ = left
    b, fb, _ = right
    ta = BVHTree.FromPolygons(a,fa,all_triangles=True)
    tb = BVHTree.FromPolygons(b,fb,all_triangles=True)
    if ta.overlap(tb):
        return report('contact_or_intersection',0.0)
    gap = min(min(tb.find_nearest(p)[3] for p in a), min(ta.find_nearest(p)[3] for p in b))
    if gap <= epsilon_mm:
        return report('contact_or_intersection',0.0)
    ea,eb = _edges(a,fa),_edges(b,fb)
    # If two segments approach within gap, their midpoints are separated by at most
    # gap plus both half lengths. The slack accounts for float32 KDTree coordinates.
    indexes = _edge_indexes(eb)
    comparisons = 0
    for x,y in ea:
        center, half = (x + y) / 2, (y - x).length / 2
        for index, max_half in indexes:
            radius = gap + half + max_half
            slack = 2e-6 * (center.length + radius + 1)
            for _, idx, _ in index.find_range(center, radius + slack):
                v, w = eb[idx]
                comparisons += 1
                if comparisons > edge_pair_budget:
                    return report('indeterminate_budget')
                if any(max(x[i],y[i])+gap < min(v[i],w[i]) or max(v[i],w[i])+gap < min(x[i],y[i]) for i in range(3)):
                    continue
                gap = min(gap,_edge_gap(x,y,v,w))
                if gap <= epsilon_mm:
                    return report('contact_or_intersection',0.0)
    for pts, tris, other, other_tris in ((a,fa,b,fb),(b,fb,a,fa)):
        for idx in _representatives(tris):
            inside = _inside(pts[idx], other, other_tris)
            if inside is None:
                return report('indeterminate_winding')
            if inside:
                return report('containment',0.0)
    return report('separated',gap)
