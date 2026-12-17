#!/bin/bash
set -eu
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  echo '请先运行 bash install.sh'
  exit 1
fi
if [ -f settings.env ]; then
  set -a
  source settings.env
  set +a
fi
export YOLO_CONFIG_DIR="$PWD/.runtime/ultralytics" MPLCONFIGDIR="$PWD/.runtime/matplotlib"
export YOLO_AUTOINSTALL=false YOLO_OFFLINE=true
export OMP_NUM_THREADS=3
export OPENBLAS_NUM_THREADS=1
exec .venv/bin/python app.py
