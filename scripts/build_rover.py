"""Create a portable zipapp with no local secrets, generated files or additional packages."""

import argparse
import io
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP = b"""import sys

if sys.version_info < (3, 10):
    raise SystemExit("Python 3.10+ required")

if sys.argv[1:2] == ["host"]:
    from robot.host import main
    del sys.argv[1]
elif sys.argv[1:2] == ["lidar"]:
    from robot.lidar import main
    del sys.argv[1]
else:
    from robot.station import main

try:
    main()
except KeyboardInterrupt:
    pass
"""


def build(destination):
    target = Path(destination)
    if target.suffix != ".pyz":
        raise ValueError("output must have a .pyz suffix")
    files = {"__main__.py": BOOTSTRAP}
    package = ROOT / "robot"
    for name in ("laser_mlp.json", "bom.csv"):
        files["robot/data/" + name] = (package / "data" / name).read_bytes()
    for path in [*package.glob("*.py"), *(package / "web").iterdir()]:
        if (
            path.is_file()
            and not path.is_symlink()
            and path.suffix in {".py", ".html", ".js", ".css", ".svg"}
        ):
            files[path.relative_to(ROOT).as_posix()] = path.read_bytes()
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as bundle:
        for name in sorted(files):
            bundle.writestr(ZipInfo(name), files[name], compress_type=ZIP_DEFLATED)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(buffer.getvalue())
    print(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "output", type=Path, nargs="?", default=ROOT / ".runtime" / "PiLens-Rover.pyz"
    )
    build(parser.parse_args().output)
