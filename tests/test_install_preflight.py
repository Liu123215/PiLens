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

    def enable_download_stage(self):
        # All external operations are harmless stubs; stop before the second
        # download so model import, service installation, and health checks
        # cannot run. Only the first checksum is adapted to fixture bytes.
        self.stub("sudo", 'printf "sudo\\n" >> "$INSTALL_TEST_LOG"')
        self.stub("python3", """
for dest; do :; done
mkdir -p "$dest/bin"
printf '%s\\n' '#!/bin/sh' 'exit 0' > "$dest/bin/python"
chmod 700 "$dest/bin/python"
""")
        self.stub("sha256sum", """
IFS= read -r record
[ "${record%% *}" = 9b09cc8bf347f0fc8a5f7657480587f25db09b34bf33b0652110fb03a8ad4fef ] || exit 98
path=${record#*  }
printf '%s  %s\\n' "$(printf complete | /usr/bin/sha256sum | cut -d' ' -f1)" "$path" | /usr/bin/sha256sum "$@"
""")
        self.stub("curl", """
while [ "$#" -gt 0 ]; do
    case "$1" in
        -o) shift; dst=$1 ;;
    esac
    shift
done
[ "$dst" = "models/yolo26n.pt.part" ] || exit 97
printf 'curl-first:%s\\n' "$(cat "$dst" 2>/dev/null || true)" >> "$INSTALL_TEST_LOG"
case "$DOWNLOAD_MODE" in
    interrupted) printf comp > "$dst"; exit 56 ;;
    corrupt) printf corrupt > "$dst" ;;
    ok)
        if [ ! -e "$dst" ]; then printf complete > "$dst";
        elif [ "$(cat "$dst")" = comp ]; then printf lete >> "$dst";
        else exit 33;
        fi ;;
    *) exit 98 ;;
esac
""")
        self.final = self.checkout / "models/yolo26n.pt"
        self.part = self.final.with_suffix(".pt.part")
        self.final.parent.mkdir()
        self.env["DOWNLOAD_MODE"] = "ok"

    def test_completed_corrupt_transfer_can_be_retried(self):
        self.enable_download_stage()
        self.env["DOWNLOAD_MODE"] = "corrupt"
        result = self.invoke()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.final.exists())
        self.assertFalse(self.part.exists(), "bad completed .part must not poison retry")
        self.env["DOWNLOAD_MODE"] = "ok"
        result = self.invoke()
        self.assertEqual(result.returncode, 97, result.stdout + result.stderr)
        self.assertEqual(self.final.read_text(), "complete")
        self.assertFalse(self.part.exists())

    def test_interrupted_transfer_preserves_prefix_and_can_resume(self):
        self.enable_download_stage()
        self.env["DOWNLOAD_MODE"] = "interrupted"
        result = self.invoke()
        self.assertEqual(result.returncode, 56, result.stdout + result.stderr)
        self.assertEqual(self.part.read_text(), "comp")
        self.assertFalse(self.final.exists())
        self.env["DOWNLOAD_MODE"] = "ok"
        result = self.invoke()
        self.assertEqual(result.returncode, 97, result.stdout + result.stderr)
        self.assertEqual(self.final.read_text(), "complete")
        self.assertFalse(self.part.exists())
        self.assertIn("curl-first:comp", self.log.read_text())

    def test_valid_completed_part_promoted_without_another_download(self):
        self.enable_download_stage()
        self.part.write_text("complete")
        result = self.invoke()
        self.assertEqual(result.returncode, 97, result.stdout + result.stderr)
        self.assertEqual(self.final.read_text(), "complete")
        self.assertFalse(self.part.exists())
        self.assertNotIn("curl-first:", self.log.read_text())

    def test_existing_corrupt_final_is_preserved_and_not_redownloaded(self):
        self.enable_download_stage()
        self.final.write_text("existing broken final")
        self.part.write_text("existing partial")
        result = self.invoke()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.final.read_text(), "existing broken final")
        self.assertEqual(self.part.read_text(), "existing partial")
        self.assertNotIn("curl-first:", self.log.read_text())

    def test_unresumable_partial_can_be_retried(self):
        self.enable_download_stage()
        self.part.write_text("bad old partial")
        result = self.invoke()
        self.assertEqual(result.returncode, 33, result.stdout + result.stderr)
        self.assertFalse(self.part.exists())
        self.assertFalse(self.final.exists())
        result = self.invoke()
        self.assertEqual(result.returncode, 97, result.stdout + result.stderr)
        self.assertEqual(self.final.read_text(), "complete")
