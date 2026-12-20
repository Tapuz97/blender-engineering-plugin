"""Loopback-only viewer regression. No Blender or browser installation required."""
from http.client import HTTPConnection
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from workspace_app import HTML
from workspace_browser import Browser


class Fixture:
    def __init__(self):
        self.calls = []

    def state(self, since=""):
        self.calls.append(("state", since))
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
        assert not fixture.calls
        result = json.loads(send(state, 200, {"since": "abc"}))
        assert result["structuredContent"]["revision"] == "abc"
        send(mode, 200, {"mode": "headless"})
        assert fixture.calls == [("state", "abc"), ("mode", "headless")]
    finally:
        browser.close()
    print("PASS: private viewer, state and mode only, rejected foreign origins and invalid requests")


if __name__ == "__main__":
    main()
