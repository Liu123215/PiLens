"""Black-box process restart tests, using an isolated database and ephemeral ports."""

import socket
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path

from robot.station import Station
from robot.transport import Remote, Unavailable


@contextmanager
def vehicle(port, path):
    process = subprocess.Popen(
        [sys.executable, "-m", "robot.host", "--port", str(port), "--db", str(path)],
        cwd=Path(__file__).resolve().parents[1],
    )
    try:
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline and process.poll() is None:
            try:
                Remote(port).call("/api/state", {"client": "health-01"})
            except Unavailable:
                time.sleep(0.04)
                continue
            break
        else:
            raise AssertionError("could not launch isolated test vehicle")
        yield process
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=4)


class Recovery(unittest.TestCase):
    def test_abrupt_restart_stale_permit_and_host_loss(self):
        with socket.socket() as temp:
            temp.bind(("127.0.0.1", 0))
            port = temp.getsockname()[1]
        station = Station(Remote(port))

        def post(path, **params):
            return station.call("/api/" + path, dict(client="observer-1", **params))

        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "test.sqlite3"
            with vehicle(port, db) as process:
                start = post("state")
                live = post(
                    "command",
                    action="start",
                    permit=start["permit"],
                    steps=[dict(op="goto", target="A")],
                )
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline and post("state")["v"] <= 0:
                    time.sleep(0.04)
                self.assertGreater(post("state")["v"], 0)
                # Terminate only the isolated test subprocess without a graceful shutdown.
                process.kill()
                process.wait(timeout=3)
            with self.assertRaises(Unavailable):
                post("state")
            with vehicle(port, db):
                state = post("state")
                self.assertEqual(state["mode"], "idle")
                self.assertFalse(state["owned"])
                self.assertEqual(state["wheels"], [0, 0])
                self.assertNotIn(state["permit"], (live["permit"], start["permit"]))
                run = post("run", id=live["task"]["id"])
                self.assertEqual(run["status"], "interrupted")
                self.assertFalse(post("command", action="heartbeat", permit=live["permit"])["ok"])
                with self.assertRaises(ValueError):
                    post("command", action="manual", direction="forward", permit=start["permit"])
                self.assertEqual(post("state")["mode"], "idle")
