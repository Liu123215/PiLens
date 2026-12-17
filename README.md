# PiLens

A local Raspberry Pi camera console with YOLO object detection, JPEG snapshots, CSV event export and a Chinese-language assistant. Inference runs on the Pi. The assistant sends text to a local language model and can select detection, photo or device status. Camera frames stay in the local camera pipeline and connected browser.

## Quick start

Open index.html directly for a simulated preview. For live use, start with 64-bit Raspberry Pi OS, a supported camera, working Raspberry Pi OS package sources and network access for setup. Verify the camera with `rpicam-hello --list-cameras`. Close other camera applications.

```bash
bash install.sh
bash start.sh
```

Open http://127.0.0.1:8766/ on the Pi. Opening the live page activates the camera. Use the stop button to release it. To access from another computer, keep this command running there, replacing USER and PI_HOST with your own values.

```bash
ssh -N -L 127.0.0.1:8766:127.0.0.1:8766 USER@PI_HOST
```

Keep the server on loopback. It has no user login. Avoid untrusted models and settings files. The installer uses sudo for OS packages, creates a virtual environment and fetches YOLO26n weights. Check the Ultralytics terms before redistributing or deploying. No model weights or captured images are included.

## Configuration

Edit settings.env and restart. The default example expects an independently running llama.cpp server at 127.0.0.1:8080 with alias pi-chat and JSON schema support. The tested model was Qwen3.5-2B. Alternatively set PI_BACKEND=ollama and PI_LLM to an installed Ollama model on port 11434. Installation does not provision either LLM. The camera and device controls work independently.

Use PI_USB=0 for a USB camera. PI_SIZE controls inference resolution. For a compatible custom detector, change PI_YOLO to a trusted local model path. Detection confidence is adjustable from 10% to 95%. The event log counts appearances and increases per class, so reappearing objects can be counted again. Export before refreshing.

## 树莓派实机使用

在项目目录依次运行上面的安装和启动命令。在本机浏览器打开页面即可取景。首次推理需要加载模型。助手可尝试“识别画面里的物品，再查温度”。拍照会触发浏览器下载。若只需取景、识别或查看设备状态，可直接点按钮，无需启动语言模型。退出前点击停止摄像头。

## Hardware tests

With the server running and no other camera clients, run the following in another terminal on the Pi. The suite temporarily activates and stops the camera without saving images.

```bash
.venv/bin/python tests/smoke.py
TEST_AGENT=1 .venv/bin/python tests/smoke.py
```

Tested on an existing Raspberry Pi 5 installation with CSI OV5647, 640×480 JPEG output, Python 3.13, YOLO26n at 320 and llama.cpp. The tests cover capture, reopening, concurrent inference, validation, cross-origin rejection and optional tool selection. They do not measure detection accuracy or verify a clean OS installation.
