---
name: blender-print-verification
description: Inspect Blender parts for mesh and dimensional print issues, and verify explicitly requested exports through an isolated round trip with a stated unit convention.
---

# Print verification and export

Inspect the intended parts and evaluated geometry, not an arbitrary selection or the whole scene by default. Verify the live session through [Blender setup](../blender-setup/SKILL.md), and use [runtime execution](../blender-setup/references/runtime.md) for helpers.

## Geometry checks

- Establish the expected dimensions, scene scale, applied/evaluated transforms, and which objects form each printable part. Exclude reference hardware and hidden construction only when that matches the requested deliverable.
- Run `inspect_mesh(object_name)` per target mesh. Review evaluated bounds, nonmanifold/boundary edges, degeneracy, normals, disconnected components, and volume where the helper actually covers them. Distinguish intentional openings from invalid closed-solid topology.
- Investigate intersections and thin regions where relevant using suitable geometry tests or an installed 3D Print Toolbox. Capability-check the add-on/operator first; never imply the helper performed checks absent from its output. A watertight mesh can still contain self-intersections or a wall too thin for the intended process.
- Compare local feature sizes and wall thickness against stated manufacturing requirements when supplied. State any process assumptions. Do not claim slicer, layer, printer-profile, support, strength, or physical-fit validation: these are outside this plugin's v1 workflow.

Report findings in chat. A check by itself creates no `.blend`, export, or standalone report file. Use [engineering modeling](../blender-engineering-modeling/SKILL.md) only when repairs are requested.

## Requested exports

1. Resolve the requested format, exact objects/parts, destination, and unit convention. For STL, explicitly use numeric coordinates in millimeters; STL contains no unit metadata. Inspect the actual installed exporter signature rather than assuming old `bpy.ops.export_mesh.stl` arguments exist.
2. Export only the intended evaluated geometry. Account for scene scale and exporter settings once; avoid double conversion. Preserve the live scene's units, object transforms, visibility, and selection. Do not overwrite an unrelated existing export silently.
3. Reopen or reimport the export in a separate background Blender process or isolated disposable scene/profile. Never clear or replace the user's live scene to verify an export. Compare format-appropriate object/solid count, dimensions, bounds, and relevant topology. STL may merge objects and lose names, materials, and construction.
4. For STL, run `verify_stl(path, expected_mm, tolerance_mm=0.05)` in that isolated process. Pass the measured expected X/Y/Z dimensions and a tolerance appropriate to the job. Review its reported unit/scale agreement; parsing a file alone is not a successful round trip. Also exercise Blender's actual STL importer and compare imported dimensions where that capability is available.
5. Gate additional formats on an available exporter/importer and demonstrated round-trip coverage. If a format cannot be checked, identify that limitation before describing it as verified.

Return the export path and the observed verification result, including scale discrepancies or unsupported checks. Exporting an unchanged project does not create a new editable revision unless the user requested one.
