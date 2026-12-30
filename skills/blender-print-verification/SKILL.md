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

Report findings in chat. A check by itself creates no `.blend`, export, or standalone report file. Use [engineering modeling](../blender-engineering/SKILL.md) only when repairs are requested.

## Counterbores facing the build plate

Use this check for FDM parts with a recessed fastener head. In a section along the screw axis, inspect the layers in print order.

1. **Identify the unsupported shoulder.** If the wide cylindrical recess prints first, the shoulder must bridge the cavity around a smaller through-hole. Confirm the actual plate orientation. Skip this treatment when the narrow bore prints first. For a horizontal bore, tapered countersink, blind pocket or inaccessible opening, assess the geometry separately.
2. **Protect the fit.** Measure the through diameter, recess diameter and depth, flat bearing surface and remaining material. Check head and driver clearance against the intended hardware. Leave the editable bore and nominal export open. A layer in the slicer depends on the selected print profile.
3. **Bridge in the slicer.** For an accessible hole with a printable span, prefer **Quality → Bridge counterbore holes → Sacrificial layer** in Bambu Studio or OrcaSlicer. Enable Advanced settings or search for the option if hidden. If unavailable, report that and consider reorientation or removable supports. Do not change global presets or add a modeled membrane automatically.
4. **Exclude supports locally.** If other features need supports, place a support blocker over the recess and bore only. Disable supports for the whole part only when nothing else needs them. Check that bridge strands can anchor on both sides.
5. **Inspect the slice.** Step through the layer below the shoulder, the first bridge and the next layer. Look for a clear recess, one continuous thin sheet spanning the opening and a smaller open bore above it. Check for trapped support, unsupported starts, missing anchors and a second sealed layer. If the preview fails, adjust orientation or support strategy and reslice. If the span exceeds known bridging capability, test a small coupon with the intended material and profile.
6. **Finish and check.** After printing, clear only the thin film across the through-hole. Remove debris and verify free shank passage and flat head seating at the intended depth. Preserve the bearing face. Report separately which geometry, sliced layers and physical fit were actually checked. If only Blender was available, label the slicer steps as recommendations.

Technique demonstrated by [Nexus Labs 3D](https://www.instagram.com/reel/DhjY0a5Awu8/). [Bambu Studio setting definition](https://github.com/bambulab/BambuStudio/blob/master/src/libslic3r/PrintConfig.cpp) uses the key `counterbore_hole_bridging`.

## Requested exports

1. Resolve the requested format, exact objects/parts, destination, and unit convention. For STL, explicitly use numeric coordinates in millimeters; STL contains no unit metadata. Inspect the actual installed exporter signature rather than assuming old `bpy.ops.export_mesh.stl` arguments exist.
2. Export only the intended evaluated geometry. Account for scene scale and exporter settings once; avoid double conversion. Preserve the live scene's units, object transforms, visibility, and selection. Do not overwrite an unrelated existing export silently.
3. Reopen or reimport the export in a separate background Blender process or isolated disposable scene/profile. Never clear or replace the user's live scene to verify an export. Compare format-appropriate object/solid count, dimensions, bounds, and relevant topology. STL may merge objects and lose names, materials, and construction.
4. For STL, run `verify_stl(path, expected_mm, tolerance_mm=0.05)` in that isolated process. Pass the measured expected X/Y/Z dimensions and a tolerance appropriate to the job. Review its reported unit/scale agreement; parsing a file alone is not a successful round trip. Also exercise Blender's actual STL importer and compare imported dimensions where that capability is available.
5. Gate additional formats on an available exporter/importer and demonstrated round-trip coverage. If a format cannot be checked, identify that limitation before describing it as verified.

Return the export path and the observed verification result, including scale discrepancies or unsupported checks. Exporting an unchanged project does not create a new editable revision unless the user requested one.
