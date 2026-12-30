---
name: blender-assembly-fit
description: Measure mechanical interfaces, mounting patterns, gaps, and interference between named Blender parts, including relevant assembly poses and stated tolerances.
---

# Assembly fit

Use the current project and actual component geometry. Verify the live session through [Blender setup](../blender-setup/SKILL.md) if needed. Load helpers through [runtime execution](../blender-setup/references/runtime.md).

1. Identify the named moving/fixed parts, evaluated modifiers, world transforms, and intended assembly pose. Establish millimeters from the scene scale and a known dimension. State assumptions about simplified hardware or missing components.
2. Identify the interface that matters: hole axes and centers, rail engagement, screw head/tool access, cable or connector envelope, mating faces, insertion path, or rotating envelope. Confirm the required tolerance from the project; ask only when a consequential choice cannot be inferred. Do not treat nominal CAD coincidence as a printable clearance.
3. Run `check_fit(part_name, obstacle_name)` for each relevant pair. Read its result and implementation to understand whether clearance is sampled and which containment cases it covers. Broad-phase bounding boxes can reject distant pairs, but overlapping boxes alone do not prove collision. A finite vertex sample can miss an edge/face crossing or a narrow local minimum.
4. Investigate suspected interference with appropriate evaluated triangle/solid intersection tests, section views, and direct interface measurements. Check containment as well as crossing surfaces. Distinguish actual overlap, touching surfaces within numerical tolerance, and positive clearance. Do not report an overlap volume unless it was computed on valid closed solids.
5. For a read-only fit check, use computed transforms or a disposable background scene for alternate poses. Preserve the original pose and avoid writing to the live scene. Check the relevant endpoints and intermediate poses or insertion path when fit changes with motion. State which poses or samples were tested; a clear final pose does not prove an unobstructed assembly path.

For recessed screws in printed parts, check head seating and shank clearance in the finished part. Account for removal of any sacrificial film before assembly. Follow the [counterbore bridge workflow](../blender-print-verification/SKILL.md#counterbores-facing-the-build-plate) when the wide end prints first.

Report the parts/poses checked, measured gaps or overlap evidence in millimeters, required tolerance, and limitations of the method. Label results as geometric checks; physical fit, compliance, fastener tolerances, print shrinkage, temperatures, and load capacity remain unverified unless separately tested.

This is a read-only workflow unless the user requests a correction. Create no revision, export, or standalone report for checks alone. If correction is authorized, use [engineering modeling](../blender-engineering/SKILL.md) to edit and save one new revision, then repeat the affected interface checks.
