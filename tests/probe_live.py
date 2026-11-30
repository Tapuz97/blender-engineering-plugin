"""Read-only stdio handshake and live Blender scene probe, using the packaged launcher."""
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def send(process, message):
    process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
    process.stdin.flush()


def request(process, index, method, params):
    send(process, {"id": index, "method": method, "params": params})
    for line in process.stdout:
        message = json.loads(line)
        if message.get("id") == index:
            if "error" in message:
                raise RuntimeError(message["error"])
            return message["result"]
    raise RuntimeError("Server closed before answering " + method)


def main():
    with subprocess.Popen(
        [sys.executable, str(ROOT / "scripts" / "launch_blender_mcp.py")],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
    ) as process:
        try:
            info = request(process, 1, "initialize", {
                "protocolVersion": "2024-11-05", "capabilities": {},
                "clientInfo": {"name": "blender-engineering-smoke", "version": "1"},
            })
            send(process, {"method": "notifications/initialized"})
            names = [t["name"] for t in request(process, 2, "tools/list", {})["tools"]]
            code = """import bpy
scene = bpy.context.scene
result = {'version': bpy.app.version_string, 'scene': scene.name,
          'objects': len(scene.objects), 'dirty': bpy.data.is_dirty}
"""
            response = request(process, 3, "tools/call", {
                "name": "execute_blender_code", "arguments": {"code": code}
            })
            data = response.get("structuredContent") or json.loads(response["content"][0]["text"])
            if response.get("isError") or data.get("status") != "ok":
                raise RuntimeError(data)
            print(json.dumps({"server": info["serverInfo"], "tools": len(names), "live": data["result"]}))
        finally:
            process.stdin.close()
            process.wait(timeout=20)


if __name__ == "__main__":
    main()
