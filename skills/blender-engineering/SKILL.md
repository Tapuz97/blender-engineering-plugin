---
name: blender-engineering
description: Design or revise mechanical parts in Blender for engineering and 3D printing. Preserve editable construction, verify dimensions and save one editable revision per successful modeling request.
---

# Blender engineering

Use the plugin's `blender-10x-mcp` server. Start from the current scene and project conventions. Follow [Blender setup](../blender-setup/SKILL.md) to connect or recover the session and [runtime execution](../blender-setup/references/runtime.md) for bundled helpers.

Use the relevant companion skill for [assembly fit](../blender-assembly-fit/SKILL.md), [print verification](../blender-print-verification/SKILL.md) or [add-on management](../blender-addons/SKILL.md). For inspection alone, report findings in chat and leave the model and files unchanged.

## Before editing

- Inspect the live file, dirty state, scene units, relevant objects, world transforms, modifiers, collections, and construction. Read the project instructions and existing revision pattern where present.
- Convert units explicitly: with an active unit system, world-space Blender units × `scene.unit_settings.scale_length` × 1000 gives millimeters. With unit system `NONE`, the bundled helper assumes 1000 mm per Blender unit; unitless geometry has no inherent physical scale, so verify that convention against a known dimension before using its measurements. A millimeter display setting alone does not rescale existing geometry.
- Resolve the target objects and required dimensions from actual geometry and the request. Inspect hidden or linked components when they affect the change. Do not clear the scene or apply every modifier as a convenience.
- Determine the new editable `.blend` destination before mutation. Follow the existing revision folder and naming pattern; otherwise choose the next available sibling revision. An untitled scene needs a resolved destination before editing. Preserve the prior file and current unsaved changes.
- Reject the open source filename as a new revision destination. Ensure the intended destination parent exists and is writable before editing; create a missing revision folder only when it is part of the authorized destination. Resolve a missing or inaccessible destination before making model changes.
- Assign a stable request ID for this logical change. Record the destination and ID in task state. Before editing, call revision_status(destination, request_id). A matching saved receipt means the request already completed. An occupied destination requires a different unused path before any edit. Reuse the same ID and chosen path for retries.

## Build and verify

Use explicit object names and deterministic dimensions. Preserve editable modifiers and source objects where they form the existing construction. Limit booleans, transforms, and mesh edits to the intended parts. When an operation relies on selection, active object, mode, or view context, set and restore that context deliberately.

Check the changed feature directly: hole centers and diameters, wall thickness at relevant sections, mounting pattern, clearances, and evaluated outer dimensions as applicable. Use `inspect_mesh(object_name)` for repeatable evaluated mesh measurements and topology screening. A bounding box does not prove a hole diameter or a local wall thickness. Use [assembly fit](../blender-assembly-fit/SKILL.md) when another part constrains the change.

For FDM screw holes, check the intended build direction before changing the model. When the wide, flat-bottomed counterbore prints first and the smaller through-hole follows, use the [counterbore bridge workflow](../blender-print-verification/SKILL.md#counterbores-facing-the-build-plate). Keep the nominal bore open in Blender and recommend a sacrificial layer in the slicer. If orientation is unknown, give conditional guidance. Preserve functional dimensions and avoid adding a second membrane in CAD.

Inspect the result visually in the live Blender window or a viewport capture when supported. Verify the completed design in the working scene before publishing the new revision. Do not infer success from a script's lack of exceptions alone.

In a headless session, check the evaluated geometry and dimensions through live MCP. Use a background-compatible render when visual inspection is needed. Keep the worker alive across requests and confirm the active revision after reopening it.

## Complete the request

After the requested modeling change passes its relevant checks, call `save_revision(destination, request_id)` through upstream Python execution. A fresh save verifies the revision and opens it in Blender so subsequent saves target the new file. If opening fails, check the receipt and the active path separately before reporting completion. On a retry, preserve any newly unsaved work before switching files. Produce one new editable revision per successful modeling request. Do not create a second copy for every internal step, measurement, or screenshot. Keep exports and standalone reports conditional on the user's request.

For uncertain save responses, call read-only `revision_status` with the same destination and ID before any retry. Confirm the matching file opens, contains the intended change, and the prior revision is preserved. If the edit or save fails, report separately what changed in memory, what was saved, and what remains uncertain; do not silently discard unsaved work or replay a possibly completed operation.

Report the actual new file, principal measured dimensions, and material limitations such as untested physical fit. Separate measured facts from assumptions.
