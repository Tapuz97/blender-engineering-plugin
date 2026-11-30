---
name: blender-addons
description: Install and verify a user-requested Blender add-on from the official catalog, an installable publisher GitHub release asset, or an explicit local extension ZIP or legacy ZIP/Python file.
---

# Blender add-ons

Use the live Blender session identified by [Blender setup](../blender-setup/SKILL.md). Installing an add-on runs publisher code: act on the requested exact add-on/source, rather than expanding an install request into unrelated utilities. Preserve the active project and unsaved edits.

## Resolve the package

- **Official catalog:** locate the named add-on on `extensions.blender.org`, confirm its exact identity/publisher and Blender version range, and use its installable extension package or Blender's named catalog entry.
- **GitHub:** inspect the named publisher repository and release, then use an actual installable release asset. A GitHub generated source archive is not automatically an add-on package. If the intended publisher/repository or installable asset is missing or ambiguous, ask for the intended repository/release URL instead of choosing a similarly named search result. If the release contains several incompatible assets, resolve the relevant platform/version; ask only when that choice is consequential and unclear.
- **Local:** accept the explicit `.zip` or `.py` path. Inspect the archive layout without executing it. An extension ZIP has `blender_manifest.toml`; a legacy package has a valid add-on module with `bl_info`. A `.mcpb` is not a Blender extension ZIP.

Read the target Blender version, installed extension repositories, existing module state, and actual install/operator capabilities. Verify compatibility before mutation. Record the module ID, package version, source URL/path, and downloaded hash when applicable. If the same version is already enabled and its feature works, report that state without reinstalling it. Do not automatically downgrade or replace another version.

## Install and verify

Read [installation routes](references/install-routes.md) for the package type. Use Blender's supported extension or legacy installation API/Preferences flow. Do not merely copy a directory into a scripts folder or edit the preferences binary.

Observe completion, inspect Blender's module/extension state, and check a documented expected feature such as an operator or panel. A successful download, `FINISHED` response, or entry in the filesystem alone is insufficient. If an automated route lacks a dependable completion signal, use **Preferences → Get Extensions/Add-ons** and verify the visible enabled state and feature. Save user preferences only when needed to persist the requested installation; installing an add-on does not authorize saving a new model revision.

For a failed install, preserve the previous working add-on state, report the exact compatibility/install/enable boundary, and avoid repeated reinstalls without new evidence. Do not replay an uncertain installation until current state is inspected. Run validation experiments in a separate Blender profile; never install fixtures into the user's profile.

In headless mode use the supported install API and verify registration or an appropriate callable feature in the worker. If installation needs a Preferences dialog, report that UI step before switching sessions.

Report the exact add-on/version/source, enablement and feature check, and any remaining restart or compatibility requirement. Create no project revision or export for this workflow.
