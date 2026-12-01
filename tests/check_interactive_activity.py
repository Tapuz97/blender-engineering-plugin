"""Exercise activity logging across concurrent calls without opening Blender."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import Mock
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from headless_session import write_json
from interactive_activity import LOG_LIMIT, initialize_activity, read_activity, send_observed


def main():
    with TemporaryDirectory() as temp:
        base = Path(temp)
        endpoint = ("localhost", 9876)
        directory = base / "interactive-9876"
        directory.mkdir()
        token = uuid.uuid4().hex
        write_json(directory / "session.json", {
            "token": token, "mode": "interactive", "pid": os.getpid(), "port": endpoint[1],
        })
        ready = directory / f"{token}.ready"
        ready.touch()
        initialize_activity(directory, token)
        initialize_activity(directory, token)
        assert read_activity(directory, token).count("Connected") == 1

        def send(name, destination=endpoint):
            reply = {"status": "ok", "result": "private result",
                     "stdout": "computed the bounding box", "stderr": "example warning"}
            assert send_observed(Mock(return_value=reply), base, destination,
                                 name, "private code", True) is reply

        send("remote", ("remote.example", 9876))
        send("headless", ("localhost", 9877))
        names = [f"test_tool_{i}" for i in range(16)]
        with ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(send, names))

        failure = ConnectionError("transport disconnected")
        try:
            send_observed(Mock(side_effect=failure), base, endpoint, "failed_call", "", True)
        except ConnectionError as caught:
            assert caught is failure
        else:
            raise AssertionError("The upstream exception was lost")
        log = read_activity(directory, token)
        assert "remote" not in log and "headless" not in log and "private" not in log
        assert "computed the bounding box" in log and "example warning" in log
        assert "failed_call finished (error" in log
        for name in names:
            assert f"{name} started" in log and f"{name} finished (ok" in log
        assert (directory / f"{token}.activity-completed").is_file()

        with (directory / f"{token}.activity.log").open("ab") as stream:
            stream.write(b"earlier record\n" * (LOG_LIMIT // 12))
        send("after_rollover")
        log = read_activity(directory, token)
        assert len(log) < LOG_LIMIT and "after_rollover finished" in log
        ready.unlink()
        send("after_detach")
        assert read_activity(directory, token) == log

    print("PASS: interactive logs follow the selected local session, capture concurrent requests "
          "and errors, and remain bounded")


if __name__ == "__main__":
    main()
