"""Package the local Blender Engineering server and built workspace for Claude Desktop."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from launch_blender_mcp import BUNDLE, ROOT


def build():
    plugin = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
    claude = json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
    launcher = "scripts/launch_blender_mcp.py"
    manifest = {
        "manifest_version": "0.3",
        "name": plugin["name"],
        "display_name": "Blender Engineering",
        "version": plugin["version"],
        "description": plugin["description"],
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
    workspace = ROOT / "app/dist/index.html"
    if not workspace.is_file():
        raise SystemExit("Build the workspace in app/ first (npm ci and npm run build).")
    files = {workspace, BUNDLE, ROOT / "THIRD_PARTY.md", ROOT / "README.md"}
    for pattern in ("scripts/*.py", "assets/*", "skills/**/*.md", "vendor/licenses/*.txt",
                    "vendor/webview2/*/WebView2Loader.dll"):
        files.update(path for path in ROOT.glob(pattern) if path.is_file())
    files.discard(Path(__file__).resolve())

    output = ROOT.parent / f"{plugin['name']}-{plugin['version']}.mcpb"
    with TemporaryDirectory(dir=output.parent) as stage:
        archive = Path(stage) / output.name
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as bundle:
            bundle.writestr("manifest.json", json.dumps(manifest, indent=2))
            for path in sorted(files):
                bundle.write(path, path.relative_to(ROOT).as_posix())
        archive.replace(output)
    print(output)


if __name__ == "__main__":
    build()
