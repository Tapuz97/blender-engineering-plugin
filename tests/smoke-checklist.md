# Smoke checks

Tests ran on Windows with Blender 5.2.2 LTS and the vendored Blender Lab 1.0.3 bundle.

## Reproduce the local checks

From the plugin folder, give the actual Blender executable path if it isn't on PATH:

```powershell
$blenderExe = (Get-Command blender.exe -ErrorAction Stop).Source
& $blenderExe --background --factory-startup --python-exit-code 1 -P tests/check_geometry.py
& $blenderExe --background --factory-startup --python-exit-code 1 -P tests/check_revision.py
python tests/probe_live.py
```

The first two commands use disposable data. The last command requires a running bridge. It queries the active scene and prints the Blender version, file dirty flag, object count, and MCP tool count. Check the process exit code after each invocation.

- **Geometry.** Test a 40 × 20 × 10 mm evaluated part, separated parts including a 2 mm edge-to-edge case, touching/intersecting parts, containment and a computation budget limit. Detect an open mesh. Reopen and inspect binary/ASCII STL data and exercise Blender's actual importer. The 1:1000 mis-scaled export must fail.
- **Revision.** Save two files in a temporary directory, change the source object's position and publish one revision. Reopen and inspect it, repeat the same request, then try a conflicting request. The baseline hash and number of files must stay unchanged after retries, with the new revision active.
- **Add-ons.** In a disposable Blender profile, test a named catalog package, an installable publisher release, and a local legacy file. On this machine the catalog ZIP for 3D Print Toolbox 1.5.0 registered `mesh.print3d_check_all`, the ND 2.2.1 release ZIP registered `nd.bevel`, and legacy .py and .zip fixtures registered their test operator. Check already-enabled and malformed archive cases. An operator can return FINISHED even when extracting the package failed.

## Host checks

In each client, load this plugin locally and check that its own Blender server is the one in use. Use a disposable scene containing a mesh named `BE_20mm_gauge` with known world-space dimensions. Measure its millimeter bounds, then repeat after one deliberate change in a single client. Record the actual result from the MCP tool and ensure shutdown releases the client-side process.

| Host | Evidence from the Windows test |
| --- | --- |
| Codex CLI 0.157.1 | Isolated marketplace installation discovered five skills and 26 MCP tools. App-server tool calls measured a 20 mm cube, changed and measured it at 25 × 20 × 20 mm, and published one editable revision. The background MCP tool also opened the original fixture file and measured 20 × 20 × 20 mm. |
| Claude Code 2.1.177 | An isolated native Claude Code session loaded the plugin and invoked its MCP tool, which returned 25 � 20 � 20 mm. A deterministic local Anthropic-compatible provider selected the tool. |
| GitHub Copilot CLI 1.0.78-2 | Native Copilot loaded five skills and invoked the packaged MCP through its SDK. A deterministic local provider selected the tool and the real tool returned 25 × 20 × 20 mm. |
| VS Code 1.145.2 | VS Code's plugin MCP gateway discovered 26 tools and read 25 × 20 × 20 mm from Blender. The server stopped at test shutdown. This check exercised the gateway directly. |

These are host integration and geometry tests. Hosted model behavior and physical print fit are separate from those results.

## Persistent headless worker

Run `python tests/check_headless.py` on Windows. The test starts a disposable background worker, checks that its monitor is visible and its console is hidden, then verifies minimize, restore and shutdown through the window close button, including the unsaved-work guard. It also checks scene retention across three MCP clients, revision persistence and guarded shutdown.

Run `blender --background --factory-startup --python-exit-code 1 --python tests/check_preview.py` to verify that the preview changes with geometry, respects hidden meshes, and preserves the scene state. The Windows monitor screenshot in the README is from a separate test with a 2,882-face bearing mount.

## Interactive Windows monitor

Run `python tests/check_interactive_monitor.py` with the Blender Lab extension installed. It uses a disposable Blender profile and port. The test checks the shared monitor, initial hidden preview, local preview generation, activity log, minimize/restore, and the UI scene after closing the monitor.

Run `python tests/check_scene_handoff.py` to switch from an unsaved headless model to a visible Blender window, verify subsequent edits in that process, and open a separate named project.

## FDM counterbore guidance

- Give the skill a stepped through-hole with the wide end on the bed. Expect a slicer-only sacrificial layer, local support exclusion if other features need support, and a check of the layers immediately below and above the shoulder. Confirm the nominal through-hole remains open in Blender.
- Turn the same part over. Expect no sacrificial layer recommendation for a narrow-first hole. A countersink or a horizontal bore should receive a separate assessment.
- Omit the build orientation or slice preview. Expect conditional guidance and explicit limits on verification. Do not claim physical fit from a model or slice.
