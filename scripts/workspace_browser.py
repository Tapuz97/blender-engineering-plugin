"""Serve the bundled viewer and its local actions on a private loopback URL."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
from threading import Lock, Thread
import webbrowser


class Browser:
    def __init__(self, workspace, html_path):
        self.workspace = workspace
        self.html_path = html_path
        self._server = None
        self._lock = Lock()

    def start(self):
        with self._lock:
            if self._server is None:
                server = ThreadingHTTPServer(("127.0.0.1", 0), _Viewer)
                server.origin = f"http://127.0.0.1:{server.server_port}"
                server.root = f"/workspace/{secrets.token_urlsafe(32)}/"
                server.viewer = self
                Thread(target=server.serve_forever, daemon=True, name="Blender workspace").start()
                self._server = server
            return self._server.origin + self._server.root

    def open(self):
        if not webbrowser.open(self.start()):
            raise RuntimeError("Could not launch the default browser.")

    def close(self):
        with self._lock:
            if self._server:
                self._server.shutdown()
                self._server.server_close()
                self._server = None


class _Viewer(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self, *args):
        pass  # Do not log the private URL.

    def _respond(self, status, body=b"", mime="text/plain"):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                         "img-src data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def _local(self):
        return self.headers.get_all("Host") == [f"127.0.0.1:{self.server.server_port}"]

    def do_GET(self):
        if not self._local() or self.path != self.server.root:
            return self._respond(404)
        self._respond(200, self.server.viewer.html_path.read_bytes(), "text/html; charset=utf-8")

    def do_POST(self):
        if not self._local() or self.headers.get_all("Origin") != [self.server.origin]:
            return self._respond(403)
        if self.headers.get_content_type() != "application/json":
            return self._respond(415)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 1024:
                return self._respond(413)
            args = json.loads(self.rfile.read(length))
            if not isinstance(args, dict):
                return self._respond(400)
            workspace = self.server.viewer.workspace
            if self.path == self.server.root + "blender_workspace_state":
                if (set(args) - {"since", "view"} or not isinstance(args.get("since", ""), str)
                        or args.get("view", "preview") not in ("preview", "logs", "split")):
                    return self._respond(400)
                result = workspace.state(**args)
            elif self.path == self.server.root + "blender_workspace_mode":
                if not hasattr(workspace, "select"):
                    return self._respond(403)
                if set(args) != {"mode"} or args["mode"] not in ("headless", "interactive"):
                    return self._respond(400)
                result = workspace.select(**args)
            else:
                return self._respond(404)
        except ValueError:
            return self._respond(400)
        self._respond(200, json.dumps({"structuredContent": result}).encode(), "application/json")
