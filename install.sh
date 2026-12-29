#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
case "${1:-}" in
  --full) shift; exec bash install-full.sh "$@" ;;
  --check) exec bash install-full.sh --check ;;
  "") ;;
  *) echo 'Usage: bash install.sh [--full|--check]'; exit 2 ;;
esac
sudo apt-get update
sudo apt-get install -y python3-venv python3-picamera2 python3-opencv
python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install 'ultralytics==8.4.182' portalocker
mkdir -p models .runtime/{ultralytics,matplotlib}
if [ ! -e settings.env ]; then cp settings.env.example settings.env; fi
if [ ! -e models/yolo26n.pt ]; then
    YOLO_CONFIG_DIR="$PWD/.runtime/ultralytics" .venv/bin/python -c 'from ultralytics.utils.downloads import attempt_download_asset; attempt_download_asset("models/yolo26n.pt")'
fi
test -s models/yolo26n.pt
echo 'Run bash start.sh to launch PiLens.'
