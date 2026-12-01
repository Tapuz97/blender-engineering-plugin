"""Local bridge activity for the Windows monitor attached to a Blender UI."""
from pathlib import Path
import time

from headless_session import file_lock, read_session


LOG_LIMIT = 64 * 1024


def read_activity(directory, token):
    try:
        return (directory / f"{token}.activity.log").read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def _line(message):
    return f"[{time.strftime('%H:%M:%S')}] {message}\n".encode("utf-8", errors="backslashreplace")


def _append(directory, token, message, *, completed=False):
    try:
        with file_lock(directory / "manager.lock", timeout=2):
            if not (directory / f"{token}.ready").is_file():
                return
            path = directory / f"{token}.activity.log"
            with path.open("a+b") as stream:
                line = _line(message)
                if stream.tell() + len(line) > LOG_LIMIT:
                    stream.seek(max(0, stream.tell() - LOG_LIMIT // 2))
                    stream.readline()  # Keep complete lines at rollover.
                    tail = stream.read()
                    stream.seek(0)
                    stream.truncate()
                    stream.write(tail)
                stream.write(line)
            if completed:
                (directory / f"{token}.activity-completed").touch()
    except OSError:
        pass  # Logging must never prevent a live request or hide its result.


def initialize_activity(directory, token):
    # The attaching controller already owns manager.lock.
    try:
        with (directory / f"{token}.activity.log").open("xb") as stream:
            stream.write(_line("Connected to the interactive Blender bridge."))
    except OSError:
        pass


def monitored_session(base, endpoint):
    host, port = endpoint
    if host not in ("127.0.0.1", "localhost"):
        return None
    directory = Path(base) / f"interactive-{port}"
    try:
        state = read_session(directory)
        if state and state.get("mode") == "interactive" and state["port"] == port:
            token = state["token"]
            if (directory / f"{token}.ready").is_file():
                return directory, token
    except (KeyError, OSError, TypeError, ValueError):
        pass  # The monitor may close while the transport selects its route.
    return None


def send_observed(send, base, endpoint, name, code, strict_json):
    session = monitored_session(base, endpoint)
    if not session:
        return send(code, strict_json)
    label = name if name.isidentifier() else "Blender request"
    _append(*session, f"{label} started")
    started = time.monotonic()
    status = "error"
    output = []
    try:
        response = send(code, strict_json)
        if response.get("status") == "ok":
            status = "ok"
        for key in ("stdout", "stderr"):
            stream = response.get(key)
            if isinstance(stream, str) and stream:
                output.append(stream[-2048:].rstrip().replace('\0', ''))
        return response
    finally:
        elapsed = time.monotonic() - started
        output.append(f"{label} finished ({status}, {elapsed:.2f}s)")
        _append(*session, "\n".join(output), completed=True)
