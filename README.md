<p align="center">
  <img src="./assets/icon.svg" width="120" height="120" alt="Blender Engineering icon">
</p>

<h1 align="center">Blender Engineering</h1>

<p align="center">Model mechanical parts, measure clearances, and check meshes for 3D printing from chat.</p>

## Prerequisites

- **Blender 5.1 or newer** with the **Blender Lab MCP** extension.
- **Python 3.10+** and **uv** on your PATH. Check with `python --version` and `uv --version`. The first run needs internet access to download dependencies.
- **A supported client** such as Codex, Claude Desktop, Claude Code, GitHub Copilot CLI, or Copilot Chat in VS Code.

## Get started

### 1. Set up Blender once

Download `mcp-1.0.3.zip` from the [Blender Lab release](https://projects.blender.org/lab/blender_mcp/releases/tag/v1.0.3). In **Edit → Preferences → Get Extensions**, open the menu, choose **Install from Disk**, and select the ZIP. Enable **MCP**, then turn on **Allow Online Access** under **System**.

### 2. Install in Codex

Run these commands in a terminal, then open a new Codex chat.

```sh
codex plugin marketplace add https://github.com/Tapuz97/blender-engineering-plugin --ref main
codex plugin add blender-engineering@blender-engineering-local
```

<details>
<summary>Using Claude or GitHub Copilot?</summary>

Clone or download this repository, then open its folder in a terminal.

| Client | How to start |
| --- | --- |
| Claude Desktop | Run `python scripts/build_claude_desktop.py`. Under **Settings → Extensions**, install the generated `blender-engineering-0.7.0.mcpb` from the parent folder. This installs the local server and viewer. |
| Claude Code | From your modeling project, run `claude --plugin-dir "/absolute/path/to/blender-engineering-plugin"`. Look for `plugin:blender-engineering:blender_lab` in `/mcp`. |
| GitHub Copilot CLI | Run `copilot --plugin-dir .` |
| VS Code Copilot Chat | In user settings, add the plugin folder’s absolute path to `chat.pluginLocations` with value `true`, then reload the window. |

</details>

### 3. Connect to a scene

> Open my saved bracket in Blender and tell me the scene name and dimensions.

**Headless is the default.** The plugin keeps your Blender scene running between requests. On Windows, a small monitor shows its activity.

### Inspect the model in 3D

Ask **“Open the Blender workspace.”** In a terminal or a client without embedded MCP Apps, ask **“Open the Blender workspace in my browser.”** Both use the same local viewer.

Drag to orbit, scroll to zoom and double-click a part in the list to frame it. The eye hides it only in the viewer. Geometry refreshes automatically, with no model calls or tokens for preview updates. Large scenes may show simplified geometry.

**Interactive** opens the current model in Blender. **Headless** resumes the separate background session. Edits made in the Blender window stay there. Closing the 3D view stops its updates. Use the Windows activity monitor to stop the bridge.

<details>
<summary>How the Windows monitor and Blender windows work</summary>

Ask **“Show the model you’re editing in Blender”** to see it and continue editing in the UI. If the model has unsaved changes, the plugin opens a working copy. To work on a scene you already have open, say **“Use my open Blender window.”**

| Windows mode | What you see | When you close the activity window |
| --- | --- | --- |
| Headless (default) | Activity log and live preview | Stops the worker and bridge. The monitor asks before discarding possible edits. |
| Interactive | Blender’s UI and the same monitor, with preview hidden | Stops the monitored bridge. Your Blender window and scene stay open. |

The eye toggles the preview. Local scripts refresh it after requests, using no model tokens. Minimize the monitor to keep working. If an existing Blender window needs its bridge enabled, click **Start MCP Bridge Server** in the MCP add-on preferences. [View the monitor](assets/session-monitor.png)

</details>

**macOS and Linux:** start the background worker from the plugin directory with `python scripts/headless_session.py run`, then connect from chat.

## Try it on a part

- “Move the mounting holes 2 mm to the right.”
- “Measure the smallest gap between the bracket and the cover.”
- “Check this mesh for printing and export it as an STL in millimeters.”
- “Install Blender’s 3D Print Toolbox.”

Each completed modeling change saves one new editable `.blend` revision. Measurements appear in chat. Exports and reports are saved only when you ask.

[Headless setup and connection settings](skills/blender-setup/references/runtime.md#headless-setup-and-connection-settings) · [Verification checks](tests/smoke-checklist.md) · [Credits and licenses](THIRD_PARTY.md)
