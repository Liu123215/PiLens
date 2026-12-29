#!/bin/bash
set -eu
cd "$HOME/PiLens"
case "${1:-}" in
  guide) exec chromium "file://$PWD/guide.html" ;;
  terminal) systemctl --user start pilens-gemma; exec "$HOME/pi-ai" ;;
  manage|camera) ;;
  *) exit 2 ;;
esac
systemctl --user start pilens-gemma pilens
url=http://127.0.0.1:8766
for i in $(seq 1 30); do
  if curl -fsS --max-time 1 "$url/info" >/dev/null 2>&1; then
    if [ "$1" = manage ]; then
      code=$("$HOME/pilens-pair" | awk '{print $NF}')
      chromium "$url/manage" >/dev/null 2>&1 &
      exec zenity --info --title="PiLens 管理助手" --width=390 --text="请在管理网页输入以下一次性配对码\n\n<span size='xx-large' weight='bold'>$code</span>\n\n5 分钟内有效。请不要分享配对码。再次配对会结束原会话。"
    fi
    exec chromium "$url/"
  fi
  sleep 0.4
done
zenity --error --text="PiLens 没有响应。请打开桌面使用指南查看排障步骤。"
