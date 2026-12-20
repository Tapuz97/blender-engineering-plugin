"""Loopback-only viewer regression. No Blender or browser installation required."""
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from headless_session import write_json
from workspace_app import HTML, MonitorWorkspace
from workspace_browser import Browser


class Fixture:
    def __init__(self):
        self.calls = []

    def state(self, since="", view="preview"):
        self.calls.append(("state", since, view))
        return {"status": "ready", "revision": "abc"}

    def select(self, mode):
        self.calls.append(("mode", mode))
        return {"status": "starting", "mode": mode}


def main():
    fixture = Fixture()
    browser = Browser(fixture, HTML)
    url = browser.start()
    parts = urlsplit(url)
    assert parts.hostname == "127.0.0.1" and url == browser.start()
    origin = "http://" + parts.netloc

    def send(path, expected, body=None, **headers):
        conn = HTTPConnection(parts.netloc, timeout=3)
        try:
            if body is None:
                conn.request("GET", path)
            else:
                conn.request("POST", path, json.dumps(body),
                             {"Content-Type": "application/json", "Origin": origin, **headers})
            response = conn.getresponse()
            assert response.status == expected and response.getheader("Cache-Control") == "no-store"
            assert not response.getheader("Access-Control-Allow-Origin")
            return response.read()
        finally:
            conn.close()

    try:
        state = parts.path + "blender_workspace_state"
        mode = parts.path + "blender_workspace_mode"
        assert send(parts.path, 200) == HTML.read_bytes()
        send("/", 404)
        send(parts.path + "../scripts/", 404)
        send(parts.path + "execute_blender_code", 404, {})
        send(mode, 403, {"mode": "interactive"}, Origin="https://example.org")
        send(state, 403, {}, Host="example.org")
        send(mode, 400, {"mode": "headless", "code": "extra"})
        send(mode, 400, {"mode": "unknown"})
        send(state, 413, {"since": "x" * 1024})
        send(state, 400, {"view": "interactive"})
        send(state, 400, {"view": ["preview"]})
        assert not fixture.calls
        result = json.loads(send(state, 200, {"since": "abc"}))
        assert result["structuredContent"]["revision"] == "abc"
        send(state, 200, {"view": "logs"})
        send(mode, 200, {"mode": "headless"})
        assert fixture.calls == [("state", "abc", "preview"), ("state", "", "logs"), ("mode", "headless")]

        with TemporaryDirectory() as folder:
            directory = Path(folder)
            token, pid, port = uuid4().hex, os.getpid(), 9876
            session = dict(token=token, pid=pid, port=port, mode="interactive")
            write_json(directory / "session.json", session)
            write_json(directory / f"{token}.ready", dict(pid=pid, port=port, workspace_protocol=1))
            (directory / f"{token}.activity.log").write_text("Model changed\n", encoding="utf-8")
            enabled = directory / f"{token}.workspace-enabled"
            browser.workspace = MonitorWorkspace(directory, token, pid, port, True)
            send(mode, 403, {"mode": "headless"})

            def read(view, since=""):
                result = send(state, 200, {"view": view, "since": since})
                return json.loads(result)["structuredContent"]

            assert read("logs") == {"status": "ready", "mode": "interactive", "logs": "Model changed\n"}
            assert not enabled.exists()
            assert read("split")["logs"] == "Model changed\n" and enabled.exists()
            write_json(directory / f"{token}.workspace.json",
                       dict(status="ready", revision="abc", scene="Test", objects=[]))
            (directory / f"{token}.workspace-revision").write_text("abc", encoding="ascii")
            assert read("split")["objects"] == []
            assert "logs" not in read("preview", "abc")
            assert "objects" not in read("split", "abc")
            enabled.unlink()
            assert read("logs")["scene"] == "Test" and not enabled.exists()
            for mismatch in (dict(pid=pid+1), dict(token=uuid4().hex), dict(port=port+1), dict(mode="headless")):
                write_json(directory / "session.json", {**session, **mismatch})
                assert read("split") == {"status": "offline", "mode": "interactive"}
                assert not enabled.exists()
    finally:
        browser.close()
    print("PASS: private viewer, pinned read-only monitor, isolated logs and geometry, rejected invalid requests")


if __name__ == "__main__":
    main()
