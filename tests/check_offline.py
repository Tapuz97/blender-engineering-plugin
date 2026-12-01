"""Exercise offline tool discovery and recover a live worker on the same stdio connection."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import sys

from check_headless import connect, execute, manage
from probe_live import request


@contextmanager
def reserve_port():
    with socket.socket() as guard:
        if os.name == "nt":
            guard.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        guard.bind(("127.0.0.1", 0))
        yield guard


def call(client, index, name, arguments):
    return request(client, index, "tools/call", {"name": name, "arguments": arguments})


def control_data(response):
    assert not response.get("isError"), response
    return response.get("structuredContent") or json.loads(response["content"][0]["text"])


def discover(client):
    tools = request(client, 2, "tools/list", {})["tools"]
    names = {tool["name"] for tool in tools}
    assert {"execute_blender_code", "start_blender_session", "get_blender_session_status", "show_blender_monitor"} <= names, names


def main():
    if os.name != "nt":
        sys.exit("This check exercises the Windows headless worker.")
    base = Path(os.environ.get("BLENDER_ENGINEERING_CACHE", Path(os.environ["LOCALAPPDATA"]) / "blender-engineering"))
    with reserve_port() as ui, reserve_port() as blocked:
        port = blocked.getsockname()[1]
        state = base / f"headless-{port}"
        if state.exists():
            raise RuntimeError("Test port already has a state directory. Rerun with a fresh port.")
        env = dict(os.environ, BLENDER_MCP_HOST="127.0.0.1", BLENDER_MCP_PORT=str(ui.getsockname()[1]),
                   BLENDER_ENGINEERING_MODE="headless", BLENDER_ENGINEERING_HEADLESS_PORT=str(port))
        try:
            # Startup must answer even with the configured headless port unavailable.
            with connect(env) as client:
                discover(client)
                offline = control_data(call(client, 3, "get_blender_session_status", {}))
                assert offline["configured_mode"] == "headless", offline
                assert offline["headless"]["status"] != "ready", offline
                failure = call(client, 4, "start_blender_session", {"mode": "headless"})
                assert failure.get("isError") or control_data(failure).get("status") != "ready", failure
                assert "interactive" in json.dumps(failure).lower(), failure
                retry = control_data(call(client, 5, "get_blender_session_status", {}))
                assert retry["headless"]["status"] != "ready", retry

            # Start from an offline UI, then switch the tools to the new headless
            # worker in this same client, independent of the configured UI port.
            env["BLENDER_ENGINEERING_MODE"] = "interactive"
            with connect(env) as client:
                discover(client)
                blocked.close()
                started = control_data(call(client, 3, "start_blender_session", {"mode": "headless"}))
                assert started["status"] == "ready" and started["port"] == port, started
                live = execute(client, 4, "import bpy, os\nresult = {'pid': os.getpid(), 'background': bpy.app.background}")
                assert live["background"] and live["pid"] == started["pid"], (started, live)
                again = control_data(call(client, 5, "start_blender_session", {"mode": "headless"}))
                assert again["pid"] == started["pid"], again
        finally:
            if state.exists():
                manage(env, "stop", "--discard")
                (state / "manager.lock").unlink(missing_ok=True)
                state.rmdir()
    print("PASS: tools discovered offline, failed worker recoverable, live headless PID verified on original client")


if __name__ == "__main__":
    main()
