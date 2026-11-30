# Supported Blender installation routes

Inspect RNA signatures on the running Blender version before scripting an operator. These routes were checked against Blender 5.2; do not assume an older version exposes them.

## Extension ZIP and official catalog

The visible route is **Edit → Preferences → Get Extensions → menu → Install from Disk**, choose the extension ZIP, select the intended writable repository, and enable on installation. The MCP bridge prerequisite also needs Allow Online Access as documented in the setup skill.

For automation, inspect `bpy.ops.extensions.package_install_files.get_rna_type().properties` and the repositories under `bpy.context.preferences.extensions.repos`. Find the intended repository by its identifier/path; do not hardcode a repository index from a different profile. In Blender 5.2 the `repo` token is the selected repository's `module`, such as `user_default`. The RNA enum can be dynamic and expose no static `enum_items`; inspect the current implementation or use the visible flow if that token cannot be resolved dependably.

For a confirmed writable local repository, the tested call is:

```python
response = bpy.ops.extensions.package_install_files(
    filepath=EXACT_EXTENSION_ZIP,
    repo=SELECTED_REPOSITORY_MODULE,
    enable_on_install=True,
)
```

Before calling it, reject a non-ZIP/corrupt archive using `zipfile.is_zipfile` and `ZipFile.testzip`, inspect the package manifest, and check the supported version range. On Blender 5.2.2, a malformed ZIP emitted an extraction error while returning `FINISHED`. Therefore inspect operator errors, the installed manifest/module, enablement, and the expected feature before claiming success.

For a named catalog installation, refresh the configured official repository and use its verified package ID/version. A downloaded official extension ZIP can use the same Install from Disk route when catalog automation is unavailable. Keep the official source URL and hash to preserve provenance.

An enabled extension module typically has the form `bl_ext.<repository_module>.<package_id>`. Inspect `bpy.context.preferences.addons` for the actual full module ID and test the advertised feature. Do not mistake the package ID alone for the full enabled module name.

## Legacy ZIP or `.py`

Use **Preferences → Add-ons → Install from Disk** where offered, or the supported legacy operator:

```python
import bpy
result = bpy.ops.preferences.addon_install(
    filepath=EXACT_PACKAGE_PATH,
    overwrite=False,
    enable_on_install=False,
)
```

Resolve the actual installed module from the package layout and `addon_utils.modules(refresh=True)`, then enable that module through `bpy.ops.preferences.addon_enable(module=MODULE_ID)`. Verify membership in `bpy.context.preferences.addons`, module registration, and a relevant operator/panel. Reject an invalid package before enabling it; do not infer the module from the ZIP filename alone.

For a known already-installed version, inspect state before invoking `addon_install`. An upgrade/replacement should be explicit, with the former state/version recorded. Persist the successful requested add-on using Blender's supported save-preferences operator when required; leave the current `.blend` untouched.

## Isolated verification

Set `BLENDER_USER_RESOURCES` (and explicit user config/scripts/extensions paths where the installed Blender supports them) to a new task-specific temporary directory before launching a **separate** background Blender process with `--factory-startup`. Verify `bpy.utils.user_resource('CONFIG')` and extension repository paths point into that test directory before installing anything. Do not alter environment variables in the live Blender process.

Use inert generated legacy fixtures for local package mechanics. Catalog and GitHub tests require real source packages and source/version evidence; a generated fixture does not prove download provenance or third-party compatibility. Check already-enabled behavior and malformed-package rejection as well as first installation. Remove test profiles only after validating their resolved paths stay inside the task workspace.

Primary references: [Blender extension preferences](https://docs.blender.org/manual/en/latest/editors/preferences/extensions.html), [legacy add-ons](https://docs.blender.org/manual/en/latest/editors/preferences/addons.html), [extension operators](https://docs.blender.org/api/current/bpy.ops.extensions.html), [preference operators](https://docs.blender.org/api/current/bpy.ops.preferences.html).
