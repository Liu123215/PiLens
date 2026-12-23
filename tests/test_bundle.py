import json
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from urllib.request import Request, urlopen

from scripts.build_rover import build


class Bundle(unittest.TestCase):
    def test_isolated_app(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "PiLens-Rover.pyz"
            build(target)
            contents = target.read_bytes()
            build(target)
            self.assertEqual(target.read_bytes(), contents)
            with zipfile.ZipFile(target) as z:
                self.assertIn("robot/web/index.html", z.namelist())
                self.assertIn("robot/data/bom.csv", z.namelist())
                self.assertIsNone(z.testzip())
                for name in z.namelist():
                    self.assertTrue(name == "__main__.py" or name.startswith("robot/"))
                    self.assertNotIn(".env", name)
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            base = f"http://127.0.0.1:{port}"
            process = subprocess.Popen(
                [sys.executable, "-I", str(target), "--port", str(port)], cwd=folder
            )
            try:
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    self.assertIsNone(process.poll())
                    try:
                        with urlopen(base + "/health", timeout=1) as res:
                            self.assertTrue(json.load(res)["simulation"])
                        break
                    except OSError:
                        time.sleep(0.05)
                with urlopen(base + "/", timeout=2) as res:
                    self.assertIn(b"PiLens", res.read())
                with urlopen(base + "/app.js", timeout=2) as res:
                    self.assertIn(b"updatePlan", res.read())
                with urlopen(base + "/bom.json", timeout=2) as res:
                    self.assertEqual(json.load(res)[0]["编号"], "M01")
                req = Request(
                    base + "/api/state",
                    data=b'{"client":"zip-2026"}',
                    headers={"Content-Type": "application/json", "X-PiLens": "1"},
                )
                with urlopen(req, timeout=2) as res:
                    self.assertEqual(json.load(res)["mode"], "idle")
                self.assertTrue((Path(folder) / ".runtime" / "missions.sqlite3").is_file())
            finally:
                if process.poll() is None:
                    if sys.platform == "win32":
                        process.terminate()
                    else:
                        process.send_signal(signal.SIGINT)
                process.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
