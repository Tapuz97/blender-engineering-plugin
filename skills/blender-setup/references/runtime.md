# Local 3D workspace

The MCP server exposes `ui://blender-engineering/workspace.html` as a self-contained MCP App, with a thread entrypoint for compatible OpenAI hosts. Use a local stdio connection. A host controls whether it renders the panel. In Codex CLI and Claude Code use the browser tool. Claude Desktop uses the plugin's generated `blender-engineering-0.7.2.mcpb` for the server and viewer. The upstream `vendor/blender-1.0.3.mcpb` alone lacks the workspace. Install the plugin in Claude Code for skill discovery.

The Windows monitor embeds the same self-contained app through WebView2 and pins it to the original worker and session. It reads only that session’s geometry and logs over a private loopback endpoint. Without WebView2 it falls back to the original static preview. The embedded MCP App reads geometry and logs from app-only result metadata. The browser option starts a private 127.0.0.1 listener on demand for the life of this MCP process. Keep its URL private. It exposes only the viewer, state and session mode. Both paths use bundled assets and local rendering. The viewer never sends chat messages, images or model-context updates.

Preview and split view check for revisions every 1.5 seconds. Verbose logs skips geometry and minimized views pause polling. Unchanged replies omit meshes. A v0.7 worker keeps a single temporary snapshot in its session cache and expires it after about 15 seconds without a viewer. A previously running v0.6 headless worker uses a local extraction request on first view and after changes. That request can trigger the older monitor's unsaved-work prompt. Save work before closing it. Interactive monitoring requires Windows.

For development, run `npm ci` and `npm run build` inside `app/`. Commit the rebuilt `dist/index.html` so users need no Node installation. From the repository root run `python tests/check_workspace_browser.py`, `python tests/check_workspace_app.py` (Windows), and `blender --background --factory-startup --python-exit-code 1 --python tests/check_workspace_geometry.py`.

# Executing packaged helpers through Blender Lab

The following geometry and revision helpers run as ordinary Python files inside Blender.

- `../../../scripts/geometry_checks.py` relative to this reference: `inspect_mesh(object_name)`, `check_fit(part_name, obstacle_name)`, `verify_stl(path, expected_mm, tolerance_mm=0.05)`.
- `../../../scripts/save_revision.py`: `save_revision(destination, request_id)` and read-only `revision_status(destination, request_id)`.

Resolve paths against the installed skill/reference directory. Read the selected helper source with the host's filesystem tools, decoding with `utf-8-sig` so a UTF-8 BOM cannot reach `compile`. The host filesystem and Blender's filesystem may differ; do not assume a client-side path is readable inside Blender. Source injection works without that assumption. Do not import the helper with the host's Python: it uses Blender's `bpy`.

Use the upstream `execute_blender_code(code=...)` tool for the live scene. Insert the exact source as a safely serialized Python string literal, then execute into a fresh namespace:

```python
# HELPER_SOURCE is the exact bundled source, inserted as a Python string literal.
ns = {"__name__": "blender_engineering_geometry"}
exec(compile(HELPER_SOURCE, "geometry_checks.py", "exec"), ns)
result = ns["inspect_mesh"]("Part")
```

The upstream server reads the `result` variable. A printed message or an accepted tool request is not a completion receipt. Keep the result JSON-safe and review returned errors and measurements. Use a fresh namespace for each file. For `save_revision.py`, use an analogous namespace and call only the requested function.

If the same local machine and resolved helper path are confirmed, loading its text inside Blender with `Path(...).read_text(encoding="utf-8-sig")` is also valid. Never construct code by unescaped string interpolation of paths, names, or user input; serialize literals.

For an isolated file check, discover `execute_blender_code_for_cli`'s `blend_file` and `code` arguments. Pass the verified background executable through the documented server configuration when required. If that route is unavailable, use an explicitly located Blender executable in a separate background process with a disposable profile. Read source geometry without saving it. Run `verify_stl` in that separate process, not in the user's live scene, even if its current implementation only parses the STL.

Use `inspect_mesh` on the explicitly named mesh. Read its result and helper implementation for covered checks and limitations; absence of a warning is not proof of a check the helper does not perform. `check_fit` is a screening measurement; inspect its sampling/containment limitations before declaring clearance. `verify_stl` accepts the expected X/Y/Z bounds in millimeters and an explicit tolerance.

The geometry helper converts active scene units through `scale_length`. For unit system `NONE` it assumes 1000 mm per Blender unit, rather than treating the otherwise inactive `scale_length` as a physical unit definition. Verify a known physical dimension before relying on that convention. STL verification separately assumes the file's numeric coordinates represent millimeters.

## Revision transaction

Resolve a new destination and assign one stable request ID before the first model mutation. On a successful modeling request, call `save_revision(destination, request_id)` once after checks. Read the helper's current return schema rather than assuming a filename means success. Keep that exact destination and ID for retries.

After a timeout or lost response, call `revision_status(destination, request_id)` first. If it confirms the matching save, reuse it and check which file is active. A fresh save opens the verified revision. A receipt-only retry leaves later unsaved edits untouched; do not create a second revision. If it reports a conflict, failure, or inconclusive status, inspect the live scene and destination and report the uncertain boundary before retrying. Do not replay geometry edits merely because the save result was lost. Never overwrite an existing unrelated file or alter a receipt to force a retry.

Read-only inspection, setup, fit checks, and print checks create no `.blend` revision. Export files and standalone report files require a request for those deliverables. Preserve original revisions and include current unsaved work in a new authorized revision.

## Headless setup and connection settings

Headless is the default. On Windows, `start_blender_session()` starts a persistent worker or reconnects to the running one. On macOS or Linux, open a terminal in the plugin folder and run `python scripts/headless_session.py run` before connecting. To start with a saved project, add `--blend "/path/to/part.blend"`. On Windows, `start` opens the Blender Engineering monitor. Use `run` for verbose output in the current terminal. Minimizing keeps the session running. Restore it with `show_blender_monitor` or `python scripts/headless_session.py monitor`. Closing the window requests shutdown of that headless worker and bridge. If Blender may have unsaved edits, cancel to keep working or explicitly discard to finish closing.

For a visible Blender window call `start_blender_session(mode="interactive")` from the client editing the model. It transfers the current working scene and routes subsequent edits to the UI. Treat a handoff copy as a working file and save a normal project revision for lasting changes. To show a specific saved project, pass its absolute path as `blend_file`. To use an existing UI scene directly, pass `use_open_window=True`. On Windows the monitor opens alongside the local UI, with preview off by default. Its log tracks plugin requests. Select Preview to show the model in either mode. The eye beside a layer toggles that object locally. Closing the interactive monitor disconnects its bridge and leaves the Blender process and unsaved UI work open.

Run `python scripts/headless_session.py status` to check the worker and `python scripts/headless_session.py stop` to close it. Save the desired revision first. After verifying it on disk, use `stop --discard` only if you intend to discard the in-memory scene. The worker can flag a read-only Python request as a possible edit.

To make the UI your personal default, add `"mode": "interactive"` to `settings.json` in the plugin cache and reconnect the client. The cache is at `%LOCALAPPDATA%/blender-engineering` on Windows and `$XDG_CACHE_HOME/blender-engineering` (or `~/.cache/blender-engineering`) elsewhere. Optional settings are `blender_path` (absolute executable path), `port` (interactive, default 9876), and `headless_port` (default 9877). The interactive port must match the add-on. Use distinct ports for each mode. Hosts that forward environment variables can override these defaults with `BLENDER_ENGINEERING_CACHE`, `BLENDER_ENGINEERING_MODE`, and `BLENDER_ENGINEERING_HEADLESS_PORT`.
