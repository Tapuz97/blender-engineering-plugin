"""Build one portable plugin ZIP from the checked-in workspace and local runtime."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from launch_blender_mcp import BUNDLE, ROOT


def runtime_files():
    files = {ROOT / "app/dist/index.html", BUNDLE, ROOT / "THIRD_PARTY.md", ROOT / "README.md"}
    for pattern in ("scripts/*.py", "assets/*", "vendor/licenses/*.txt", "vendor/webview2/*/WebView2Loader.dll"):
        files.update(p for p in ROOT.glob(pattern) if p.is_file())
    return files - {ROOT / "scripts/build_plugin.py", ROOT / "scripts/build_claude_desktop.py"}


def write_archive(output, files, manifest=None):
    with TemporaryDirectory(dir=output.parent) as stage:
        archive = Path(stage) / output.name
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as bundle:
            if manifest is not None:
                bundle.writestr("manifest.json", json.dumps(manifest, indent=2))
            for path in sorted(files):
                bundle.write(path, path.relative_to(ROOT).as_posix())
        archive.replace(output)
    return output


def build(destination=ROOT.parent):
    plugin = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
    files = runtime_files()
    for name in ("plugin.json", "mcp.json", ".mcp.json", ".codex-plugin/plugin.json",
                 ".claude-plugin/plugin.json", ".cursor-plugin/plugin.json", "gemini-extension.json"):
        files.add(ROOT / name)
    files.update(ROOT.glob("skills/**/*.md"))
    return write_archive(destination / f"{plugin['name']}-{plugin['version']}.zip", files)


if __name__ == "__main__":
    print(build())
