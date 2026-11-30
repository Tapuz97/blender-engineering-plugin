"""Run with blender -b --factory-startup --python-exit-code 1 -P check_geometry.py -- <scratch_dir>."""

import json
import math
import sys
import tempfile
from pathlib import Path

import bpy
from mathutils import Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import geometry_checks as checks


def cube(name, size_mm, location=(0,0,0)):
    bpy.ops.mesh.primitive_cube_add(size=1, location=location)
    obj = bpy.context.object
    obj.name = name
    obj.scale = size_mm
    bpy.context.view_layer.update()
    return obj


def assert_gap(status, distance=None, **kwargs):
    report = checks.check_fit(part.name, other.name, **kwargs)
    assert report['status'] == status, report
    if distance is not None:
        assert math.isclose(report['clearance_mm'], distance, abs_tol=0.001), report


def export_stl(path, scale):
    bpy.ops.object.select_all(action='DESELECT')
    part.select_set(True)
    bpy.ops.wm.stl_export(filepath=str(path), export_selected_objects=True, global_scale=scale)


if not bpy.app.background:
    raise RuntimeError("Run checks in a fresh background Blender only")
bpy.ops.wm.read_factory_settings(use_empty=True)
units = bpy.context.scene.unit_settings
units.system = 'METRIC'
units.scale_length = 0.001
part = cube('Bracket blank', (40,20,10))
other = cube('Gauge', (10,10,10), (27.5,0,0))
measured = checks.inspect_mesh(part.name)
assert measured['mesh_checks_passed'], measured
assert measured['dimensions_mm'] == [40,20,10], measured
bpy.ops.object.mode_set(mode='EDIT')
try:
    checks.inspect_mesh(other.name)
except ValueError as exc:
    assert 'Edit Mode' in str(exc), exc
else:
    raise AssertionError("An uncommitted edit was silently measured")
assert bpy.context.mode == 'EDIT_MESH'
bpy.ops.object.mode_set(mode='OBJECT')
assert_gap('separated',2.5)
assert_gap('indeterminate_budget',edge_pair_budget=0)
for x, status in [(25,'contact_or_intersection'),(22,'contact_or_intersection'),(0,'containment')]:
    other.location.x = x
    if x == 0:
        other.scale = (1,1,1)
    bpy.context.view_layer.update()
    assert_gap(status,0)

# Closest points of skew segments are in both interiors.
p = Vector
assert math.isclose(checks._edge_gap(p((-5,0,0)),p((5,0,0)),p((0,-3,2)),p((0,3,2))), 2)

def tetrahedron(name, coords):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(coords, [], [(0,2,1),(0,1,3),(1,2,3),(2,0,3)])
    obj = bpy.data.objects.new(name,mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj

tetrahedron('Lower ridge',[(-5,0,0),(5,0,0),(0,2,-3),(0,-2,-3)])
tetrahedron('Upper ridge',[(0,-5,2),(0,5,2),(2,0,5),(-2,0,5)])
crossing = checks.check_fit('Lower ridge','Upper ridge')
assert crossing['status'] == 'separated' and math.isclose(crossing['clearance_mm'],2,abs_tol=0.001), crossing

mesh = bpy.data.meshes.new('Open triangle')
mesh.from_pydata([(0,0,0),(1,0,0),(0,1,0)],[],[(0,1,2)])
open_obj = bpy.data.objects.new('Open mesh',mesh)
bpy.context.scene.collection.objects.link(open_obj)
assert checks.inspect_mesh(open_obj.name)['issues']['boundary_edges'] == 3
assert checks.check_fit(part.name,open_obj.name)['status'] == 'indeterminate_mesh'

scratch = Path(sys.argv[sys.argv.index('--')+1]) if '--' in sys.argv else None
with tempfile.TemporaryDirectory(dir=scratch) as tmp:
    folder = Path(tmp)
    for scale, expect_pass in [(1,True), (0.001,False)]:
        path = folder / f'part-{scale}.stl'
        export_stl(path,scale)
        verified = checks.verify_stl(path,[40,20,10])
        assert verified['passed'] == expect_pass, verified
        prior = set(bpy.data.objects)
        bpy.ops.wm.stl_import(filepath=str(path),global_scale=1.0,use_scene_unit=False)
        imported, = set(bpy.data.objects) - prior
        imported_report = checks.inspect_mesh(imported.name)
        assert imported_report['mesh_checks_passed'], imported_report
        assert all(math.isclose(got, want*scale, abs_tol=1e-5)
                   for got, want in zip(imported_report['dimensions_mm'], [40,20,10])), imported_report
        bpy.data.objects.remove(imported, do_unlink=True)
    bad = folder / 'bad.stl'
    bad.write_text('solid\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid\n')
    report = checks.verify_stl(bad,[1,1,0])
    assert not report['passed'] and report['issues']['boundary_edges'] == 3, report
    bad.write_text(bad.read_text().replace('endsolid',''))
    try:
        checks.verify_stl(bad,[1,1,0])
    except ValueError:
        pass
    else:
        raise AssertionError("Truncated ASCII STL accepted")
assert bpy.data.filepath == ''
print(json.dumps({'result':'PASS','Blender':bpy.app.version_string,'known_part_mm':measured['dimensions_mm']}))
