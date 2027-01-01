<p align="center">
  <img src="./assets/icon.svg" width="120" height="120" alt="Blender Engineering icon">
</p>

<h1 align="center">Blender Engineering</h1>

<p align="center">Model mechanical parts, measure clearances, and check meshes for 3D printing from chat.</p>

One plugin installs the **`blender-10x-mcp`** local server and five skills. Start with **`blender-engineering`** for modeling. The other skills cover [setup](skills/blender-setup/SKILL.md), [assembly fit](skills/blender-assembly-fit/SKILL.md), [print verification](skills/blender-print-verification/SKILL.md) and [add-ons](skills/blender-addons/SKILL.md).

For FDM parts with recessed screws, [check the counterbore in print order](skills/blender-print-verification/SKILL.md#counterbores-facing-the-build-plate). The skill recommends a sacrificial bridge layer for suitable downward-facing recesses and explains how to verify the slice and finished fit.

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
<summary>Using ChatGPT, Claude, Cursor, Gemini CLI or GitHub Copilot?</summary>

Clone or download this repository, then open its folder in a terminal. Choose one integration per client. Each uses the same local Python launcher and Blender Lab bundle. Clients without MCP Apps can open the workspace in a browser.

| Client | How to start |
| --- | --- |
| [Local plugin import](https://developers.openai.com/plugins/build/plugins) | From the source checkout, run `python scripts/build_plugin.py`. Import the single ZIP from the parent folder in a client that supports local execution. |
| [Cursor](https://cursor.com/docs/plugins/building) | Use the native `.cursor-plugin/plugin.json` entry. Its explicit `.mcp.json` uses the supported Claude-compatible root variable. |
| [Gemini CLI](https://geminicli.com/docs/extensions/reference/) | Link the local plugin directory with the Gemini CLI extension manager and start a new session. |
| Claude Desktop | For the standalone server and viewer, run `python scripts/build_claude_desktop.py` in the source checkout. Install `blender-10x-mcp-0.8.3.mcpb` from the parent folder under **Settings → Extensions**. Use the Claude Code plugin for all five skills. |
| Claude Code | From your modeling project, run `claude --plugin-dir "/absolute/path/to/blender-engineering-plugin"`. Look for `plugin:blender-engineering:blender-10x-mcp` in `/mcp`. |
| GitHub Copilot CLI | Run `copilot --plugin-dir .` |
| VS Code Copilot Chat | In user settings, add the plugin folder’s absolute path to `chat.pluginLocations` with value `true`, then reload the window. |

</details>

<details>
<summary>Run blender-10x-mcp on its own</summary>

For a local stdio client, point the command at the extracted plugin or source checkout. Keep the runtime files together. The server runs independently of skill discovery.

```json
{
  "mcpServers": {
    "blender-10x-mcp": {
      "command": "python",
      "args": ["/absolute/path/to/blender-engineering/scripts/launch_blender_mcp.py"]
    }
  }
}
```

Use one connection per client. If you already installed the plugin, skip this entry. When upgrading a manual configuration, replace the old `blender_lab` entry and reconnect.

</details>

### 3. Connect to a scene

> Open my saved bracket in Blender and tell me the scene name and dimensions.

**Headless is the default.** The plugin keeps your Blender scene running between requests. On Windows the monitor opens automatically with the 3D preview.

### Inspect the model in 3D

Ask **“Open the Blender workspace.”** In a terminal or a client without embedded MCP Apps, ask **“Open the Blender workspace in my browser.”** Both use the same local viewer.

- **Preview** shows the live model. Drag to orbit, scroll to zoom or click an X, Y or Z axis to look straight along it. Click again to reverse.
- **Layers** lists the parts. Double-click to frame a part. The eye hides it only in the viewer.
- **Verbose logs** shows activity. Use the split icon on wider windows to see both views.

Switching views keeps your Blender session, camera and hidden layers. Preview updates run locally and use no model tokens. Large scenes may show simplified geometry.

Closing a browser tab or embedded panel stops its updates. Closing the Windows monitor stops its bridge.

<details>
<summary>How the Windows monitor and Blender windows work</summary>

Ask **“Show the model you’re editing in Blender”** to see it and continue editing in the UI. If the model has unsaved changes, the plugin opens a working copy. To work on a scene you already have open, say **“Use my open Blender window.”**

| Windows mode | What you see | When you close the activity window |
| --- | --- | --- |
| Background Blender (default) | Monitor opens on Preview | Stops the worker and bridge. The monitor asks before discarding possible edits. |
| Visible Blender | Blender’s UI and the monitor on Verbose logs | Stops the monitored bridge. Your Blender window and scene stay open. |

The Windows monitor uses Microsoft Edge WebView2. If the runtime is unavailable, the monitor falls back to a static preview. Minimize the monitor to keep working. If an existing Blender window needs its bridge enabled, click **Start MCP Bridge Server** in the MCP add-on preferences. [View the monitor](assets/session-monitor.png)

</details>

**macOS and Linux:** start the background worker from the plugin directory with `python scripts/headless_session.py run`, then connect from chat.

## Try it on a part

- “Move the mounting holes 2 mm to the right.”
- “Measure the smallest gap between the bracket and the cover.”
- “Check this mesh for printing and export it as an STL in millimeters.”
- “Install Blender’s 3D Print Toolbox.”

Each completed modeling change saves one new editable `.blend` revision. Measurements appear in chat. Exports and reports are saved only when you ask.

[Headless setup and connection settings](skills/blender-setup/references/runtime.md#headless-setup-and-connection-settings) · [Verification checks](tests/smoke-checklist.md) · [Credits and licenses](THIRD_PARTY.md)

## Dependency updates

**Refresh Blender dependencies** runs on Mondays at 04:41 UTC and on manual dispatch from main. It updates exact viewer dependencies within their compatible release line, excluding prereleases. A major version change or a 0.x minor change needs review. The workflow increments the plugin patch version, regenerates the viewer and publishes only after type checking, building, checking local binary hashes and running offline viewer, session recovery and activity tests. **Validate Blender Engineering** also runs on main pushes and pull requests.

The refresh compares the Blender Lab bundle, companion extension and three WebView2 loaders against official release downloads. New versions generate review warnings. Failed downloads and hash mismatches fail the check. Binary updates require separate signature, license and runtime checks, including the Windows monitor and Blender extension pairing. Automation leaves installed Blender profiles, add-ons and WebView2 runtimes untouched.
