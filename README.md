# Blender Engineering

<img src="./assets/icon.svg" width="96" height="96" alt="Blender Engineering icon">

Use the same five engineering skills in Codex, Claude Code, GitHub Copilot CLI, and Copilot Chat in VS Code. The plugin starts the bundled Blender Lab 1.0.3 MCP server and connects to your running Blender session. Each client starts its own stdio process. The clients share one cached runtime and the Blender-side extension.

## First use

1. Use Blender 5.1 or newer. Install the separate Blender Lab `mcp-1.0.3.zip` using **Edit → Preferences → Get Extensions → Install from Disk** and enable MCP. Under **System**, switch on **Allow Online Access**. In the MCP add-on settings, start the bridge on `127.0.0.1:9876`. If you already installed the add-on, just check the bridge status.
2. Ensure the client can run `python` (3.10+) and `uv`. The `python` command starts the launcher. On the first connection, it verifies the vendored bundle's hash, extracts it once into the user cache, and uses uv to install the Python dependencies. The first setup requires package-index access.
3. Open a terminal in this plugin folder and choose the instructions for your client.

| Client | Load the plugin locally |
| --- | --- |
| Codex | Run `codex plugin marketplace add .`, then `codex plugin add blender-engineering@blender-engineering-local`. Start a fresh chat. |
| Claude Code | Run `claude --plugin-dir .` from this directory for a local session. Use `/mcp` to see the server. |
| GitHub Copilot CLI | Run `copilot --plugin-dir .` from this directory. Use `copilot --plugin-dir . plugin list` for discovery. |
| VS Code Copilot Chat | In VS Code user settings, add this plugin's absolute folder path to `chat.pluginLocations` with the value `true`. Enable agent plugins if needed. Reload the window and check the plugin’s Blender MCP entry in **MCP: List Servers**. |

Try **“Use Blender setup to identify the open scene and measure the selected part in millimeters.”** Identify your intended Blender instance before editing. Host tool-use approvals and model sign-in follow the client’s settings.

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

On Windows, background checks look up Blender on PATH or via the installed .blend association. To specify a different executable or port, put a `settings.json` file in the cache base. Both fields are optional. Example:

```json
{"port": 9876, "blender_path": "D:/User_Apps/Blender Foundation/Blender 5.2/blender.exe"}
```

Match the port in the add-on preferences and restart the client server after changing it. If the server is missing, check plugin discovery and the host's PATH. If tools are listed but the live scene is unreachable, check the add-on status and port. If a background call fails, inspect the executable path and use the documented isolated Blender CLI route.

## Package and checks

`plugin.json` and `mcp.json` declare the portable plugin. The compatibility manifests and local catalogs live in `.claude-plugin/`, `.codex-plugin/`, `.agents/plugins/`, and `.mcp.json`. Each client uses the same launcher in `scripts/`. Blender-side helpers in that directory perform measurements and save verified revisions. Each workflow has its own `skills/<name>/SKILL.md`.

See [smoke checks](tests/smoke-checklist.md) for the verification steps, limits, and client results. See [upstream material](THIRD_PARTY.md) for the source, versions, hashes and licenses.
