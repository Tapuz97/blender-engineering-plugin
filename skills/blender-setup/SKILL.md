---
name: blender-setup
description: Start or reconnect to Blender in a visible UI or a persistent headless session with a verbose terminal, identify the live scene, and diagnose the Blender Lab MCP bridge.
---

# Blender setup

Use the official Blender Lab backend packaged with this plugin. Treat the installed server's tool listing as the contract; do not substitute a community Blender MCP server with similar tool names.

## Identify the connection

1. Inspect the client's loaded MCP tools. Expected upstream capabilities include `get_blendfile_summary_path_info`, `get_objects_summary`, `get_object_detail_summary`, `execute_blender_code`, `execute_blender_code_for_cli`, screenshots, and API/manual search. Discover actual signatures before use.
2. Query the live file and Blender version using read tools or a read-only execution:

   ```python
   import bpy, os
   result = {
       "pid": os.getpid(),
       "background": bpy.app.background,
       "version": bpy.app.version_string,
       "executable": bpy.app.binary_path,
       "filepath": bpy.data.filepath,
       "dirty": bpy.data.is_dirty,
       "unit_system": bpy.context.scene.unit_settings.system,
       "scale_length": bpy.context.scene.unit_settings.scale_length,
       "scene": bpy.context.scene.name,
   }
   ```

3. Confirm the responding file/session matches the intended work. Do not open a different file or replace an unsaved scene merely to test the connection. Preserve existing edits.
4. Prove measurement on an existing known-size part, where available. Report the measured dimensions and unit conversion; do not add a calibration object to the user's scene. Use a disposable background fixture if a new known-size test is needed.

## Headless sessions

When the user wants persistent background modeling with a visible terminal, follow the plugin README's headless startup instructions. From the installed plugin directory, use `python scripts/headless_session.py status` to inspect the managed session. Start with `start --blend PATH` to work on an explicit saved file. Select headless mode for the host and reconnect its MCP server. With no existing worker, automatic startup uses Blender's startup scene. Verify `background`, PID and filepath through the live tool before editing.

Headless Blender owns a separate scene. Unsaved UI edits exist in the original Blender process. Keep working in that process when those edits are needed, or use a user-approved saved revision. A second client can reconnect to the same headless worker. Check the active file again between requests, especially after another client uses it. Use the live execution tool for persistent changes. The CLI execution tool launches a separate disposable Blender process.

Use scene data, evaluated mesh measurements and supported background renders for verification. Screen captures and window operations require a Blender UI. End the MCP client normally to leave the worker running. To end the worker itself use the controller's stop command. Resolve a possible-unsaved-changes warning with the user before discarding work.

## Configure a missing bridge

- Require Blender 5.1 or newer for the pinned MCP extension. Verify the installed version and executable rather than relying on a remembered path.
- Use the pinned Blender Lab extension ZIP and the matching bundled server version recorded in the plugin's `THIRD_PARTY.md`. The launcher uses the server contained in `vendor/blender-1.0.3.mcpb`; that client bundle is not the Blender extension ZIP.
- In Blender: **Edit → Preferences → Get Extensions → Install from Disk**, select the extension ZIP, and enable MCP. Enable **Allow Online Access**, which this extension checks even for loopback. Keep the bridge at `127.0.0.1:9876`; start it manually and leave auto-start disabled for v1 setup.
- Follow the package README for the host's plugin manifest and launch command. The manifest runs `scripts/launch_blender_mcp.py` with Python; the launcher uses `uv` and the bundled server archive. Verify Python and `uv` are discoverable in that host's environment. Git and `uvx` are not prerequisites for this packaged launch route. Do not replace the bundled backend with an unpinned latest version to cure a launch error.
- Diagnose one boundary at a time: host loaded server → server stdio handshake → loopback listener → expected Blender session. A listening TCP port alone does not establish a working MCP session.

## Helpers and background checks

Read [runtime.md](references/runtime.md) before invoking a bundled helper. Resolve its installed path from this skill's actual location, not from the user's working directory. Test that the host can read the helper source and the upstream execution tool can run it.

Use the responding `bpy.app.binary_path` for a separate background check when it exists on the execution machine. Discover and verify an alternate executable only if necessary. Use an isolated test profile for installation tests and disposable fixtures; never redirect the live profile. Background inspection must not overwrite a source `.blend`.

Report which capabilities actually passed, the active file/version, and any unavailable host or background capability. A successful setup/check creates no project revision, export, or report file.
