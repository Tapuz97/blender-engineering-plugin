"""Check headless startup recovery without opening a Blender scene."""
from io import BufferedReader, BytesIO
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import headless_session as sessions
from session_control import SessionControl
from worker_log import collect


class StartupRecovery(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def worker_exit(self, code, detail):
        token = uuid.uuid4().hex
        collect(self.directory, token, BufferedReader(BytesIO((detail + "\n").encode())))
        with subprocess.Popen([sys.executable, "-c", f"raise SystemExit({code})"]) as child:
            child.wait(timeout=10)
            state = {"token": token, "pid": child.pid, "port": 9877}
            with self.assertRaises(sessions.EarlyBlenderExit) as caught:
                sessions.wait_ready(self.directory, state, child)
        self.assertIn(detail, str(caught.exception))
        self.assertRegex(str(caught.exception), rf"(?:\b{code}\b|0[xX]0*{code:X}\b)")
        return caught.exception

    def start(self, blend=None):
        return sessions.ensure_session("blender", 9877, self.directory, blend)

    def test_default_route_and_explicit_overrides(self):
        control = SessionControl(self.directory)
        with patch.dict(os.environ):
            os.environ.pop("BLENDER_ENGINEERING_MODE", None)
            with patch.object(control, "_start_headless", return_value={"pid": 1234, "port": 9877}) as start:
                self.assertEqual(control.connection_params(), ("127.0.0.1", 9877))
                start.assert_called_once()
            sessions.write_json(self.directory / "settings.json", {"mode": "interactive"})
            self.assertEqual(control._configuration()[1], "interactive")
            os.environ["BLENDER_ENGINEERING_MODE"] = "headless"
            self.assertEqual(control._configuration()[1], "headless")

    def test_bridge_error_takes_precedence_over_generic_exit(self):
        token = uuid.uuid4().hex
        with subprocess.Popen([sys.executable, "-c", "raise SystemExit(1)"]) as child:
            child.wait(timeout=10)
            state = {"token": token, "pid": child.pid, "port": 9877}
            sessions.write_json(self.directory / f"{token}.error", {"reason": "add-on disabled"})
            with self.assertRaisesRegex(RuntimeError, "add-on disabled") as caught:
                sessions.wait_ready(self.directory, state, child)
        self.assertNotIsInstance(caught.exception, sessions.EarlyBlenderExit)

    def test_recovers_after_one_early_exit(self):
        failure = self.worker_exit(73, "first worker failed to initialize")
        ready = {"pid": 123, "port": 9877}
        with patch.object(sessions, "start_session", side_effect=[failure, (ready, None)]) as start:
            self.assertEqual(self.start()["pid"], ready["pid"])
        self.assertEqual(start.call_count, 2)
        self.assertEqual(start.call_args_list[0], start.call_args_list[1])

    def test_reports_both_failures_and_stops(self):
        first = self.worker_exit(73, "first worker failed to initialize")
        second = self.worker_exit(74, "second worker failed to initialize")
        for final_error in (second, TimeoutError("worker still starting")):
            with self.subTest(final_error=final_error):
                with patch.object(sessions, "start_session", side_effect=[first, final_error]) as start:
                    with self.assertRaises((RuntimeError, OSError)) as caught:
                        self.start()
                self.assertEqual(start.call_count, 2)
                self.assertIn("first worker failed to initialize", str(caught.exception))
                self.assertIn(str(final_error), str(caught.exception))

    def test_skips_retry_for_named_files_and_setup_errors(self):
        scene = self.directory / "named.blend"
        scene.touch()
        early_exit = self.worker_exit(75, "opening named file failed")
        for blend, error in ((scene, early_exit), (None, RuntimeError("port occupied")),
                             (None, TimeoutError("worker still starting"))):
            with self.subTest(blend=blend, error=error):
                with patch.object(sessions, "start_session", side_effect=error) as start:
                    with self.assertRaises(type(error)):
                        self.start(blend)
                start.assert_called_once()


if __name__ == "__main__":
    unittest.main()
