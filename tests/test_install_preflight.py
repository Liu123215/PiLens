"""Offline full-installer preflight tests; no sudo, network, package or service changes."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name == "posix" and getattr(os, "geteuid", lambda: 0)() != 0 and shutil.which("bash"),
                     "full installer requires a non-root POSIX desktop user")
class InstallPreflight(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.checkout = self.home / "PiLens"
        self.checkout.mkdir()
        for name in ("install.sh", "install-full.sh", "settings.env.example"):
            shutil.copy(ROOT / name, self.checkout / name)
        # Fake existing Workbench, so installer does not clone anything.
        self.wb = self.home / "pi-workbench"
        self.wb.mkdir()
        (self.wb / "install.sh").write_text("exit 97\n")
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.log = self.home / "calls"
        self.log.touch()
        self.stub("uname", 'printf "aarch64\\n"')
        self.stub("systemctl", 'printf "systemctl\\n" >> "$INSTALL_TEST_LOG"')
        self.stub("git", 'printf "git\\n" >> "$INSTALL_TEST_LOG"; printf "https://github.com/Liu123215/raspberry-pi-workbench.git\\n"')
        for name in ("sudo", "curl", "python3", "xdg-user-dir"):
            # Stop before executing any real install command, including downloads.
            self.stub(name, f'printf "{name}\\n" >> "$INSTALL_TEST_LOG"; exit 97')
        self.env = {
            "HOME": str(self.home),
            "PATH": str(self.bin) + os.pathsep + os.defpath,
            "INSTALL_TEST_LOG": str(self.log),
        }

    def stub(self, name, body):
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o700)

    def invoke(self):
        return subprocess.run(
            ["bash", "install.sh", "--full"], cwd=self.checkout,
            env=self.env, text=True, capture_output=True, timeout=10,
        )

    def test_conflicting_existing_model_config_stops_before_external_actions(self):
        config = self.checkout / "settings.env"
        previous = "PI_BACKEND=ollama\nPI_LLM=custom\nPI_USB=0\n"
        config.write_text(previous)
        result = self.invoke()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Review existing settings.env", result.stdout + result.stderr)
        self.assertEqual(self.log.read_text(), "")
        self.assertEqual(config.read_text(), previous)
        self.assertFalse((self.home / "gemma4-e4b").exists())

    def test_compatible_existing_config_reaches_stubbed_package_stage(self):
        config = self.checkout / "settings.env"
        previous = "PI_BACKEND=litert\nPI_LLM=gemma-4-e4b\nPI_USB=0\n"
        config.write_text(previous)
        result = self.invoke()
        self.assertEqual(result.returncode, 97, result.stdout + result.stderr)
        self.assertEqual(self.log.read_text().splitlines(), ["systemctl", "git", "sudo"])
        self.assertEqual(config.read_text(), previous)

    def test_missing_config_reaches_stubbed_package_stage(self):
        result = self.invoke()
        self.assertEqual(result.returncode, 97, result.stdout + result.stderr)
        self.assertEqual(self.log.read_text().splitlines(), ["systemctl", "git", "sudo"])
        self.assertFalse((self.checkout / "settings.env").exists())
