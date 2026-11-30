# Blender Engineering

<img src="./assets/icon.svg" width="96" height="96" alt="Blender Engineering icon">

Use the same five engineering skills in Codex, Claude Code, GitHub Copilot CLI, and Copilot Chat in VS Code. The plugin starts the bundled Blender Lab 1.0.3 MCP server and connects to your running Blender session. Each client starts its own stdio process. The clients share one cached runtime and the Blender-side extension.

## First use

1. Use Blender 5.1 or newer. Install the separate Blender Lab `mcp-1.0.3.zip` using **Edit → Preferences → Get Extensions → Install from Disk** and enable MCP. For interactive mode, switch on **Allow Online Access** under **System** and start the add-on's bridge on `127.0.0.1:9876`. For headless mode, follow the instructions below.
2. Ensure the client can run `python` (3.10+) and `uv`. The `python` command starts the launcher. On the first connection, it verifies the vendored bundle's hash, extracts it once into the user cache, and uses uv to install the Python dependencies. The first setup requires package-index access.
3. Open a terminal in this plugin folder and choose the instructions for your client.

| Client | Load the plugin locally |
| --- | --- |
| Codex | Run `codex plugin marketplace add .`, then `codex plugin add blender-engineering@blender-engineering-local`. Start a fresh chat. |
| Claude Code | Run `claude --plugin-dir .` from this directory for a local session. Use `/mcp` to see the server. |
| GitHub Copilot CLI | Run `copilot --plugin-dir .` from this directory. Use `copilot --plugin-dir . plugin list` for discovery. |
| VS Code Copilot Chat | In VS Code user settings, add this plugin's absolute folder path to `chat.pluginLocations` with the value `true`. Enable agent plugins if needed. Reload the window and check the plugin’s Blender MCP entry in **MCP: List Servers**. |

Try **“Use Blender setup to identify the open scene and measure the selected part in millimeters.”** Identify your intended Blender instance before editing. Host tool-use approvals and model sign-in follow the client’s settings.

### Starting from a closed Blender

Ask **“Start headless Blender. If headless cannot start, open Blender and connect to its bridge.”** The plugin exposes `get_blender_session_status` and `start_blender_session` as soon as its MCP server loads. The start tool accepts `headless`, `interactive`, or `configured`. It can start or reuse the requested session and route the same client's modeling tools to it. Other clients keep their own selected routes.

If an existing Blender window has its bridge turned off, the tool returns the port and the **Start MCP Bridge Server** button to use in that window. Retry in the same chat once the bridge is ready. If the controls themselves are missing, check the installed Blender Engineering version (0.3.0+) and reconnect the client's plugin server.

## Headless mode with a live terminal

On Windows, headless mode opens a separate terminal and starts Blender in the background. The terminal shows the active file and PID, request start and finish times, and a listening message every 30 seconds while idle. Closing the chat or disconnecting the MCP client leaves the scene in memory for the next connection. Interactive mode remains the default.

1. With the Blender Lab extension installed and Blender's **Allow Online Access** enabled, open `%LOCALAPPDATA%\blender-engineering\settings.json` or create it in that folder. Add `"mode": "headless"` to the JSON object, preserving any existing settings. A new settings file can contain just `{"mode":"headless"}`.
2. Restart the client's Blender MCP server or reopen the client. Its first live modeling call starts or reuses the worker on `127.0.0.1:9877`. The agent can also call the start tool explicitly. To work from a particular saved project, run the start command below **before** starting the worker. An existing Blender window can continue working on its own scene.
3. Ask **“Check that Blender is headless and show the active file and process ID.”** The live tool should return `bpy.app.background == True` and the intended file. Subsequent requests use that same session until you stop it.

From the plugin folder:

```powershell
python scripts/headless_session.py start --blend "D:\Models\bracket.blend"
python scripts/headless_session.py status
python scripts/headless_session.py stop
```

Use `start` without a filename for the startup scene. Save your editable revision before stopping or closing the dedicated terminal. If the controller warns about possible unsaved changes, reconnect and save, or use `stop --discard` to explicitly discard the session. Blender's background dirty flag can miss Python edits, so even a read-only Python request can trigger this warning. If the desired revision is already verified on disk, an explicit discard closes the in-memory copy. Terminal output is transient. To switch the current client back to the UI, call `start_blender_session(mode="interactive")`. Set `mode` to `interactive` in settings to make it the default for new clients.

On macOS or Linux, run `python scripts/headless_session.py run` in the terminal you want to monitor before connecting the client. The same foreground command is available on Windows. Each client uses the cached backend and the same worker when its cache and headless port match.

## Workflows

| Skill | Example request | Result |
| --- | --- | --- |
| Blender setup | “Which scene and file are connected?” | Live scene, path, units, and capabilities |
| Engineering modeling | “Move these mounting holes 2 mm to the right.” | Verified change and one new editable revision |
| Assembly fit | “Check clearance between the bracket and cover.” | Static contact, containment, measured gap, or an inconclusive result with a reason |
| Print verification | “Check this part. Export the selected mesh as an STL in mm.” | Mesh findings, requested export and comparison against the actual exported dimensions |
| Add-ons | “Add 3D Print Toolbox.” | Resolve catalog name, GitHub release package or local file, verify identity and enablement, then check a registered feature |

Checks return measurements in chat. A completed modeling request publishes one new `.blend` and activates that revision. The previous file stays available for rollback. Exports and standalone reports require a request. Provide a destination for an untitled scene. Static clearance and topology checks have explicit numerical and geometric limits. Physical fit, print-process tolerances, and toolpaths require separate verification.

## Runtime settings

The bundle lives at `vendor/blender-1.0.3.mcpb`. The launcher extracts it on demand in `%LOCALAPPDATA%/blender-engineering` on Windows. On other platforms, the base is `$XDG_CACHE_HOME/blender-engineering`, falling back to `~/.cache/blender-engineering`. Set `BLENDER_ENGINEERING_CACHE` for an isolated cache when the host forwards that environment variable.

On Windows, the launcher looks up Blender on PATH or via the installed .blend association. Optional `settings.json` fields in the cache base include `blender_path`, `mode`, the interactive `port`, and a separate `headless_port`. For a single client, the environment variables `BLENDER_ENGINEERING_MODE` and `BLENDER_ENGINEERING_HEADLESS_PORT` override the matching settings. Example:

```json
{"port": 9876, "blender_path": "D:/User_Apps/Blender Foundation/Blender 5.2/blender.exe"}
```

Match the port in the add-on preferences and restart the client server after changing it. If the server is missing, check plugin discovery and the host's PATH. If tools are listed but the live scene is unreachable, check the add-on status and port. If a background call fails, inspect the executable path and use the documented isolated Blender CLI route.

## Package and checks

`plugin.json` and `mcp.json` declare the portable plugin. The compatibility manifests and local catalogs live in `.claude-plugin/`, `.codex-plugin/`, `.agents/plugins/`, and `.mcp.json`. Each client uses the same launcher in `scripts/`. Blender-side helpers in that directory perform measurements and save verified revisions. Each workflow has its own `skills/<name>/SKILL.md`.

See [smoke checks](tests/smoke-checklist.md) for the verification steps, limits, and client results. See [upstream material](THIRD_PARTY.md) for the source, versions, hashes and licenses.
