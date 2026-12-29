"""Documentation regression checks for the basic/full install boundary."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ReadmeContract(unittest.TestCase):
    def test_install_modes(self):
        for name in ("README.md", "README.zh-CN.md"):
            with self.subTest(document=name):
                text = (ROOT / name).read_text(encoding="utf-8")
                for value in ("--full", "--check", "PI_BACKEND=litert",
                              "PI_LLM=gemma-4-e4b", "PI_BACKEND=ollama",
                              "bash install.sh", "~/pilens-pair"):
                    self.assertIn(value, text)

    def test_camera_starts_only_on_request(self):
        cases = {
            "README.md": ("Opening the live page activates the camera", "camera starts in standby"),
            "README.zh-CN.md": ("打开实机页面就会启动摄像头", "摄像头默认待机"),
        }
        for name, (obsolete, current) in cases.items():
            with self.subTest(document=name):
                text = (ROOT / name).read_text(encoding="utf-8")
                self.assertNotIn(obsolete, text)
                self.assertIn(current, text)

    def test_pairing_boundary(self):
        cases = {
            "README.md": ("PiLens has no login authentication", "5 minutes", "8 hours"),
            "README.zh-CN.md": ("PiLens 没有登录验证", "5 分钟", "8 小时"),
        }
        for name, (obsolete, validity, session) in cases.items():
            with self.subTest(document=name):
                text = (ROOT / name).read_text(encoding="utf-8")
                self.assertNotIn(obsolete, text)
                self.assertIn(validity, text)
                self.assertIn(session, text)
