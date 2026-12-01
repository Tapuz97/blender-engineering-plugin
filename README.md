<p align="center">
  <img src="./assets/icon.svg" width="120" height="120" alt="Blender Engineering icon">
</p>

<h1 align="center">Blender Engineering</h1>

<p align="center">Model mechanical parts, measure clearances, and check meshes for 3D printing from chat.</p>

## Prerequisites

- **Blender 5.1 or newer** with the **Blender Lab MCP** extension.
- **Python 3.10+** and **uv** on your PATH. Check with `python --version` and `uv --version`. The first run needs internet access to download dependencies.
- **A supported client** such as Codex, Claude Code, GitHub Copilot CLI, or Copilot Chat in VS Code.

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
<summary>Using Claude Code or GitHub Copilot?</summary>

Clone or download this repository, then open its folder in a terminal.

| Client | How to start |
| --- | --- |
| Claude Code | Run `claude --plugin-dir .` |
| GitHub Copilot CLI | Run `copilot --plugin-dir .` |
| VS Code Copilot Chat | In user settings, add the plugin folder’s absolute path to `chat.pluginLocations` with value `true`, then reload the window. |

</details>

### 3. Connect to a scene

> Connect to Blender and tell me the scene name and which file is open.

On Windows, try **“Start Blender headless. If that fails, open Blender.”** The headless window shows terminal logs and a live preview. Use the eye to hide the preview and the sun or moon to switch themes. Minimize to keep working in the background. Close the window to stop its Blender session. If Blender is already open with the bridge off, click **Start MCP Bridge Server** in the MCP add-on preferences. [View the Windows monitor](assets/session-monitor.png)

## Try it on a part

- “Move the mounting holes 2 mm to the right.”
- “Measure the smallest gap between the bracket and the cover.”
- “Check this mesh for printing and export it as an STL in millimeters.”
- “Install Blender’s 3D Print Toolbox.”

Each completed modeling change saves one new editable `.blend` revision. Measurements appear in chat. Exports and reports are saved only when you ask.

[Headless setup and connection settings](skills/blender-setup/references/runtime.md#headless-setup-and-connection-settings) · [Verification checks](tests/smoke-checklist.md) · [Credits and licenses](THIRD_PARTY.md)
