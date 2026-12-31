#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
[[ $EUID != 0 && $PWD == "$HOME/PiLens" && $(uname -m) == aarch64 ]] || { echo 'Use your desktop account on ARM64 in ~/PiLens'; exit 1; }
wb="$HOME/pi-workbench"
ai="$HOME/gemma4-e4b"
voice="$HOME/.local/share/pilens/voice"
units="$HOME/.config/systemd/user"
if [[ ${1:-} == --check ]]; then
  bash "$wb/install.sh" --check
  systemctl --user is-active pilens pilens-gemma
  curl -fsS --max-time 10 http://127.0.0.1:8766/manage >/dev/null
  curl -fsS --max-time 15 http://127.0.0.1:8080/v1/models | grep -q gemma-4-e4b
  .venv/bin/python -m unittest discover -s tests -p 'test_*local.py' -q
  .venv/bin/python -c 'import workbench as w; r=w.health(); print(r); assert "需检查" not in r; f=w.devices.fan(); print(w.devices.fan_line(f)); assert not f.get("error")'
  exit
fi
[[ $# == 0 ]] || exit 2
check_settings() {
  if [[ -e settings.env ]]; then
    grep -qx PI_BACKEND=litert settings.env && grep -qx PI_LLM=gemma-4-e4b settings.env || {
      echo 'Review existing settings.env (litert / gemma-4-e4b)' >&2
      exit 1
    }
  fi
}
# Refuse conflicting configuration before package/model downloads or service changes.
check_settings
systemctl --user show-environment >/dev/null
repo=https://github.com/Liu123215/raspberry-pi-workbench.git
if [[ ! -e "$wb" ]]; then git clone --depth 1 --branch main "$repo" "$wb"; fi
[[ $(git -C "$wb" remote get-url origin) == "$repo" && -f "$wb/install.sh" ]] || { echo 'Check existing ~/pi-workbench'; exit 1; }
sudo apt-get update
sudo apt-get install -y --no-upgrade python3-venv python3-picamera2 python3-opencv curl bubblewrap espeak-ng libgomp1 libopenblas0-pthread
mkdir -p models .runtime/{ultralytics,matplotlib} "$ai" "$voice" "$units"
envpip() {
  local dir=$1
  shift
  [[ -x "$dir/bin/python" ]] || python3 -m venv "$dir"
  "$dir/bin/python" -m pip install --retries 5 --timeout 90 "$@"
}
[[ -x .venv/bin/python ]] || python3 -m venv --system-site-packages .venv
envpip .venv 'torch==2.8.0' 'torchvision==0.23.0' 'ultralytics==8.4.182' portalocker
envpip "$ai/venv" 'litert-lm==0.21.0'
envpip "$voice/venv" 'sherpa-onnx==2.0.4' numpy
download() {
  local dst=$1 url=$2 hash=$3
  if [[ ! -f "$dst" ]]; then
    # A previous run may have finished transferring but stopped before mv.
    # Check first instead of requesting a range past the end of the asset.
    if [[ -f "$dst.part" ]] && printf '%s  %s\n' "$hash" "$dst.part" | sha256sum -c --status -; then
      mv "$dst.part" "$dst"
      return
    fi
    local status
    if curl -fL --retry 5 --connect-timeout 30 -C - -o "$dst.part" "$url"; then
      if ! printf '%s  %s\n' "$hash" "$dst.part" | sha256sum -c -; then
        echo "Invalid completed download: $dst.part; retry the installer to start fresh." >&2
        rm -f -- "$dst.part"
        return 1
      fi
    else
      status=$?
      # curl 33 means the requested resume range is unsupported. Keep
      # partial data for ordinary transfer interruption, but not this range.
      if [[ $status == 33 ]]; then
        echo "Cannot resume: $dst.part; retry the installer to start fresh." >&2
        rm -f -- "$dst.part"
      fi
      return "$status"
    fi
    mv "$dst.part" "$dst"
  else
    printf '%s  %s\n' "$hash" "$dst" | sha256sum -c -
  fi
}
hf=${HF_ENDPOINT:-https://huggingface.co}
sv="$hf/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main"
download models/yolo26n.pt https://github.com/ultralytics/assets/releases/download/v8.4.0/yolo26n.pt 9b09cc8bf347f0fc8a5f7657480587f25db09b34bf33b0652110fb03a8ad4fef
download "$voice/model.int8.onnx" "$sv/model.int8.onnx" c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51
download "$voice/tokens.txt" "$sv/tokens.txt" f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc
model="$HOME/.litert-lm/models/gemma-4-e4b/model.litertlm"
hash=5fe10535721076d52470ace26f54952b1648fbbaf5e56f707e5432a74dc5bd1d
if [[ ! -s "$model" ]]; then
  download "$ai/gemma-4-E4B-it.litertlm" "$hf/litert-community/gemma-4-E4B-it-litert-lm/resolve/main/gemma-4-E4B-it.litertlm" "$hash"
  "$ai/venv/bin/litert-lm" import "$ai/gemma-4-E4B-it.litertlm" gemma-4-e4b
fi
printf '%s  %s\n' "$hash" "$model" | sha256sum -c -
check_settings
bash "$wb/install.sh"
if [[ ! -e settings.env ]]; then
  sed -e 's/^PI_BACKEND=.*/PI_BACKEND=litert/' -e 's/^PI_LLM=.*/PI_LLM=gemma-4-e4b/' settings.env.example >settings.env
else
  check_settings
fi
if [[ ! -e "$HOME/pilens-pair" ]]; then
  printf '%s\n' '#!/bin/sh' 'exec "$HOME/PiLens/.venv/bin/python" "$HOME/PiLens/workbench.py"' >"$HOME/pilens-pair"
  chmod 700 "$HOME/pilens-pair"
fi
unit() {
  if [[ ! -e "$units/$1.service" ]]; then
    cat >"$units/$1.service" <<UNIT
[Unit]
Description=$1
$4
[Service]
WorkingDirectory=%h/$2
Environment=PI_HEADLESS=1
ExecStart=$3
Restart=on-failure
RestartSec=8
NoNewPrivileges=yes
UMask=0077
[Install]
WantedBy=default.target
UNIT
  fi
}
unit pilens-gemma gemma4-e4b '%h/gemma4-e4b/venv/bin/litert-lm serve --host 127.0.0.1 --port 8080' ''
unit pilens PiLens '/bin/bash %h/PiLens/start.sh' $'Wants=pilens-gemma.service\nAfter=pilens-gemma.service'
desk=$(xdg-user-dir DESKTOP)
shortcut() {
  [[ -n "$desk" && "$desk" != "$HOME" && ! -e "$desk/PiLens-$1.desktop" ]] || return 0
  printf '%s\n' '[Desktop Entry]' Type=Application "Name=PiLens $2" Icon=camera-photo "Exec=/bin/bash \"$PWD/launch-local.sh\" $1" >"$desk/PiLens-$1.desktop"
  chmod +x "$desk/PiLens-$1.desktop"
}
shortcut manage 管理助手
shortcut camera 视觉工作台
shortcut guide 使用指南
systemctl --user daemon-reload
systemctl --user enable --now pilens
curl -fsS --retry 25 --retry-connrefused --retry-delay 2 http://127.0.0.1:8080/v1/models >/dev/null
curl -fsS --retry 15 --retry-connrefused --retry-delay 1 http://127.0.0.1:8766/manage >/dev/null
bash install-full.sh --check
echo 'Open http://127.0.0.1:8766/manage and run ~/pilens-pair'
