"""Package the standalone blender-10x-mcp server and viewer for Claude Desktop."""
import json
from build_plugin import runtime_files, write_archive
from launch_blender_mcp import ROOT, SERVER_NAME


def build(destination=ROOT.parent):
    plugin = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
    claude = json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
    launcher = "scripts/launch_blender_mcp.py"
    manifest = {
        "manifest_version": "0.3",
        "name": SERVER_NAME,
        "display_name": "Blender 10x MCP",
        "version": plugin["version"],
        "description": "Run local Blender tools and inspect your model in a live 3D workspace.",
        "author": claude["author"],
        "icon": "assets/icon.png",
        "server": {
            "type": "python",
            "entry_point": launcher,
            "mcp_config": {
                "command": "python",
                "args": ["${__dirname}/" + launcher],
                "platform_overrides": {"darwin": {"command": "python3"}},
            },
        },
        "tools_generated": True,
        "compatibility": {"runtimes": {"python": ">=3.10"}},
    }
    output = destination / f"{SERVER_NAME}-{plugin['version']}.mcpb"
    return write_archive(output, runtime_files(), manifest)


if __name__ == "__main__":
    print(build())
