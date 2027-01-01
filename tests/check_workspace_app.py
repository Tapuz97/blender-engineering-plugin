"""Exercise the MCP Apps wire protocol against a disposable Windows Blender session."""
from base64 import b64decode
from itertools import count
import json
import os
import sys

from check_headless import connect, execute, manage
from check_interactive_monitor import private_session, wait_for
from check_offline import call
from probe_live import ROOT, request
from headless_session import process_alive
from launch_blender_mcp import blender_executable, cache_directory, read_settings


def check_registration(client):
    tools = {t["name"]: t for t in request(client, 2, "tools/list", {})["tools"]}
    panel = tools["open_blender_workspace"]
    assert panel["title"] == panel["annotations"]["title"] == "Blender Engineering"
    dark, light = panel["icons"]
    assert dark["theme"] == "dark" and light["theme"] == "light"
    assert dark["src"] != light["src"]
    for icon, filename in ((dark, "workspace-icon.png"), (light, "workspace-icon-light.png")):
        assert icon["mimeType"] == "image/png" and icon["sizes"] == ["180x180"]
        prefix, payload = icon["src"].split(",", 1)
        assert prefix == "data:image/png;base64"
        image = b64decode(payload, validate=True)
        assert image == (ROOT / "assets" / filename).read_bytes()
        assert image[:8] == b"\x89PNG\r\n\x1a\n"
        assert image[16:24] == (180).to_bytes(4, "big") * 2
    assert not tools["open_blender_workspace_in_browser"].get("icons")
    entry = panel["_meta"]
    uri = entry["ui"]["resourceUri"]
    assert uri == "ui://blender-engineering/workspace.html"
    assert {"type": "thread"} in entry["openai/ui"]["entrypoints"]
    for name in ("blender_workspace_state", "blender_workspace_mode"):
        assert tools[name]["_meta"]["ui"]["visibility"] == ["app"]
    for name in ("execute_blender_code", "start_blender_session", "open_blender_workspace_in_browser"):
        assert tools[name]["_meta"]["ui"]["visibility"] == ["model"]

    resources = request(client, 3, "resources/list", {})["resources"]
    resource = next(r for r in resources if r["uri"] == uri)
    assert resource["name"] == resource["title"] == panel["title"]
    assert resource["icons"] == panel["icons"]
    assert resource["mimeType"] == "text/html;profile=mcp-app"
    assert resource["_meta"]["ui"]["csp"] == {"connectDomains": [], "resourceDomains": []}
    page, = request(client, 4, "resources/read", {"uri": uri})["contents"]
    assert page["uri"] == uri and page["mimeType"] == resource["mimeType"]
    assert "<title>Blender Engineering</title>" in page["text"]
    assert page["text"] == (ROOT / "app/dist/index.html").read_text(encoding="utf-8")
    opened = call(client, 5, "open_blender_workspace", {})
    assert not opened.get("isError") and len(json.dumps(opened)) < 1024, opened


def check_view(client, directory):
    sequence = count(6)

    def viewer(action, **args):
        reply = call(client, next(sequence), "blender_workspace_" + action, args)
        assert not reply.get("isError"), reply
        assert reply["content"] == [] and "structuredContent" not in reply
        state = reply["_meta"]["workspace"]
        assert state["mode"] == "headless" and state["status"] != "error", state
        return state

    def changed(since=""):
        state = viewer("state", since=since)
        if state["status"] == "ready" and state["revision"] != since:
            return state

    assert viewer("state")["status"] == "offline"
    assert viewer("mode", mode="headless")["status"] == "starting"
    token = json.loads((directory / "session.json").read_text())["token"]
    host = json.loads((directory / f"{token}.monitor-ready").read_text())
    if host["renderer"] == "webview2":
        # The native preview must subscribe independently before any MCP view does.
        wait_for("native 3D monitor", (directory / f"{token}.workspace.json").exists)
        assert not (directory / f"{token}.preview-enabled").exists()
    else:
        assert host["renderer"] == "tk" and host["detail"]
        print("Static fallback:", host["detail"])
    logs = wait_for("first terminal output", lambda: viewer("state", view="logs").get("logs"))
    assert "Blender" in logs
    initial = wait_for("initial geometry", changed)
    assert "logs" not in initial
    cube, = initial["objects"]
    assert cube["name"] == "Cube" and len(b64decode(cube["indices"])) == 12 * 3 * 4
    monitor = directory / f"{token}.monitor.json"
    assert json.loads(monitor.read_text())["requests"] == 0

    execute(client, next(sequence), "import bpy\nbpy.data.objects['Cube'].scale.x = 2.5\nresult = {}")
    updated = wait_for("edited geometry", lambda: changed(initial["revision"]))
    assert updated["objects"][0]["id"] == cube["id"]
    assert updated["bounds"] == [[-2.5, -1, -1], [2.5, 1, 1]]
    for _ in range(3):
        stable = viewer("state", since=updated["revision"])
        assert stable["revision"] == updated["revision"] and "objects" not in stable
    logs = viewer("state", view="logs", since=initial["revision"])
    assert logs["status"] == "ready" and logs["scene"] == updated["scene"]
    assert "objects" not in logs and "revision" not in logs
    both = viewer("state", view="split", since=updated["revision"])
    assert both["logs"].startswith(logs["logs"]) and "objects" not in both
    assert "logs" not in viewer("state", since=updated["revision"])
    assert json.loads(monitor.read_text())["requests"] == 1


def main():
    if os.name != "nt":
        sys.exit("This integration check uses the Windows session monitor.")
    executable = blender_executable(read_settings(cache_directory()))
    with private_session(executable) as (folder, env):
        directory = folder / "cache" / f"headless-{env['BLENDER_ENGINEERING_HEADLESS_PORT']}"
        try:
            with connect(env) as client:
                check_registration(client)
                check_view(client, directory)
        finally:
            if (directory / "session.json").exists():
                monitors = [json.loads(p.read_text())["pid"] for p in directory.glob("*.monitor-ready")]
                manage(env, "stop", "--discard")
                for pid in monitors:
                    wait_for("test monitor shutdown", lambda: not process_alive(pid))
    print("PASS: MCP App registration, private logs and geometry, one edit, no Blender requests from refreshes")


if __name__ == "__main__":
    main()
