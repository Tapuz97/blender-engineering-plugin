---
name: blender-setup
description: Start or reconnect to Blender, open its local 3D workspace or Windows activity monitor, identify the live scene, and diagnose the Blender Lab MCP bridge.
---

# Blender setup

Use the official Blender Lab backend packaged with this plugin. Treat the installed server's tool listing as the contract; do not substitute a community Blender MCP server with similar tool names.

## Open the local 3D workspace

- For a rotatable preview, use `open_blender_workspace()` once in an MCP Apps host. In a terminal, when a client shows only a text reply, or on explicit browser request, use `open_blender_workspace_in_browser()` once. The viewer can start Blender if offline.
- Never poll the viewer tools, read the UI resource into chat or request repeated screenshots. The viewer handles refresh, orbit, fit, selection and visibility locally. Hidden parts remain in Blender. Check exact dimensions and fit against the actual Blender geometry.
- Verbose logs, Preview and split view change only the display. Use Preview for the local 3D view and Layers to toggle objects. Selecting a view never launches the Blender UI or changes the active session.
- A request to open Blender itself still uses interactive mode. A request for the Windows log window uses `show_blender_monitor()`.

## Identify the connection

When Blender is closed or the bridge is offline, search the host's tool catalog for `get_blender_session_status` and `start_blender_session`. These are provided by the Blender Engineering plugin's `blender-10x-mcp` MCP server. A similarly named Blender integration may expose a different tool set.

- Call `get_blender_session_status()` first. Check the configured mode, active route, interactive bridge and managed headless worker.
- Default to the persistent headless worker. Call `start_blender_session(mode="configured")` to honor the user's configured default, or `mode="headless"` for an explicit headless request. Use `mode="interactive"` when the user asks for the Blender UI or needs work in an open, unsaved UI scene. After startup, check the returned status and active mode before issuing a scene query.
- To show the model this client is editing, switch with `start_blender_session(mode="interactive")`. Check for a ready result and verify the visible PID and file before sending further edits there. In a fresh client, pass the known absolute saved project path as `blend_file`. Use `use_open_window=True` only when the user wants the existing UI scene itself, including its unsaved work.
- After a startup error, read the diagnostic and call `get_blender_session_status()`. A failed start leaves the previous route selected. If a headless worker is ready, select it with `start_blender_session(mode="headless")`. Wait for a successful start with `active_mode="headless"` before querying its scene.
- If the user authorized a visible fallback, call `start_blender_session(mode="interactive")` and inspect the result. Otherwise keep recovery headless and report the diagnostic if recovery fails.
- If Blender is already open with the bridge disabled, follow the returned instructions in that window. In **Edit → Preferences → Add-ons**, expand **MCP (Blender Lab)** and click **Start MCP Bridge Server**. If desktop control is unavailable, tell the user the exact step. Recheck status and verify the intended file and PID before resuming edits.
- If tool search cannot find either control, check that `blender-engineering@blender-engineering-local` v0.3.0 or later is enabled in this host and reconnect the plugin. If this host cannot start MCP tools but has local shell access, open a verified Blender executable for an interactive task (reuse an open window), then enable the bridge as above. Report the host startup error if the plugin's modeling server is still unavailable.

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

The Windows monitor refreshes its geometry preview locally after requests. Let its scripts handle refresh, polling and display. Only request a screenshot or render for a separate inspection or requested deliverable. Interactive mode uses the same monitor with preview hidden initially. Select Preview to show the model or use the split icon to see both views. The eye beside a layer controls only its visibility in the viewer. Closing an interactive monitor stops its monitored bridge while Blender's UI stays open. `show_blender_monitor()` restores the monitor for the selected mode.

Use the headless startup tool to select a persistent background worker in the current client. On Windows, a new worker opens the Blender Engineering monitor. Minimizing keeps the headless session alive. Closing the window stops that worker and bridge, with confirmation for possible unsaved edits. Use `show_blender_monitor` to restore a minimized window and `start_blender_session` to start a new worker after shutdown. The optional geometry preview refreshes after completed requests. A worker started by an older plugin keeps its original terminal until the user saves their work and starts a new session. To preload an explicit saved file, run `python scripts/headless_session.py start --blend PATH` from the plugin directory before selecting headless. With no existing worker, startup uses Blender's startup scene. Verify `background`, PID and filepath through the live tool before editing.

Headless Blender owns a separate scene. Unsaved UI edits exist in the original Blender process. Keep working in that process when those edits are needed, or use a user-approved saved revision. A second client can reconnect to the same headless worker. Check the active file again between requests, especially after another client uses it. Use the live execution tool for persistent changes. The CLI execution tool launches a separate disposable Blender process.

Use scene data, evaluated mesh measurements and supported background renders for verification. Screen captures and window operations require a Blender UI. End the MCP client normally to leave the worker running. To end the worker itself use the controller's stop command. Resolve a possible-unsaved-changes warning with the user before discarding work.

## Configure a missing bridge

- Require Blender 5.1 or newer for the pinned MCP extension. Verify the installed version and executable rather than relying on a remembered path.
- Use the pinned Blender Lab extension ZIP and the matching bundled server version recorded in the plugin's `THIRD_PARTY.md`. The launcher uses the server contained in `vendor/blender-1.0.3.mcpb`; that client bundle is not the Blender extension ZIP.
- In Blender: **Edit → Preferences → Get Extensions → Install from Disk**, select the extension ZIP, and enable MCP. Enable **Allow Online Access**, which this extension checks even for loopback. The default interactive endpoint is `127.0.0.1:9876`. Use the Start MCP Bridge Server button for a window already open with its bridge disabled.
- Follow the package README for the host's plugin manifest and launch command. The manifest runs `scripts/launch_blender_mcp.py` with Python; the launcher uses `uv` and the bundled server archive. Verify Python and `uv` are discoverable in that host's environment. Git and `uvx` are not prerequisites for this packaged launch route. Do not replace the bundled backend with an unpinned latest version to cure a launch error.
- Diagnose one boundary at a time: host loaded server → server stdio handshake → loopback listener → expected Blender session. A listening TCP port alone does not establish a working MCP session.

## Helpers and background checks

Read [runtime.md](references/runtime.md) before invoking a bundled helper. Resolve its installed path from this skill's actual location, not from the user's working directory. Test that the host can read the helper source and the upstream execution tool can run it.

Use the responding `bpy.app.binary_path` for a separate background check when it exists on the execution machine. Discover and verify an alternate executable only if necessary. Use an isolated test profile for installation tests and disposable fixtures; never redirect the live profile. Background inspection must not overwrite a source `.blend`.

Report which capabilities actually passed, the active file/version, and any unavailable host or background capability. A successful setup/check creates no project revision, export, or report file.
