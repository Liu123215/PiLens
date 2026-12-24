# PiLens

**English** · [简体中文](README.zh-CN.md)　|　[Wiki](https://github.com/Liu123215/PiLens/wiki) · [Setup](https://github.com/Liu123215/PiLens/wiki/Getting-started) · [Configuration](https://github.com/Liu123215/PiLens/wiki/Configuration) · [Troubleshooting](https://github.com/Liu123215/PiLens/wiki/Troubleshooting) · [API & tests](https://github.com/Liu123215/PiLens/wiki/Reference)

Turn a Raspberry Pi and a camera into a local object detection console. Watch a live feed, identify objects with YOLO, save a JPEG or export a CSV of appearances. The interface is in Chinese. The [bilingual control guide](https://github.com/Liu123215/PiLens/wiki) maps each button to its action.

**Start here:** [Run on a Raspberry Pi](#run-on-a-raspberry-pi), or choose **Code → Download ZIP** and open `index.html` from the extracted folder to try the fixed-data preview without a camera or model.

**Robot car simulator** · [PiLens Rover](robot/README.md) adds a Chinese driving console with a separate vehicle host, AI mission proposals, virtual LiDAR, grid mapping and replay. Run `python3 -m robot.station --open` with Python 3.10+. It needs no camera, separate chat model, or motor hardware. [Reproducible study and results (Chinese)](robot/RESEARCH.md) · [Equipment list and budget (Chinese)](robot/BOM.md)

**No Pi handy?** Download the repository and open [index.html](index.html) directly from disk. Move the confidence slider from **45% to 65%**. The phone disappears because its simulated score is 62%. The keyboard and cup remain. This preview uses fixed demo data and needs no camera or model.

## What runs where

```mermaid
flowchart LR
    Cam["CSI or USB camera"] -->|Frame| Pi["PiLens on the Pi"]
    Pi -->|Frame| Y["YOLO on CPU"]
    Y -->|Boxes| Pi
    Pi -->|JPEG and boxes| UI["Browser"]
    UI -->|Controls or text| Pi
    Pi -.->|Text only| L["Optional local LLM"]
    L -.->|Tool names| Pi
```

The browser draws the boxes and handles downloads. The optional assistant selects from three actions — detect objects, take a photo and check device status. Camera frames stay in the Pi and browser pipeline. **Direct controls work without an LLM.**

## Run on a Raspberry Pi

Use 64-bit Raspberry Pi OS with Git, working package sources and internet access for installation. Close other camera apps. For CSI cameras, check that `rpicam-hello --list-cameras` lists your sensor.

```bash
git clone https://github.com/Liu123215/PiLens.git
cd PiLens
bash install.sh
```

[install.sh](install.sh) uses `sudo` for system packages, creates `.venv`, installs Python dependencies and fetches YOLO26n weights. It copies [settings.env.example](settings.env.example) to `settings.env` if missing. For a USB camera, uncomment `PI_USB=0` there and adjust the device index before starting.

```bash
bash start.sh
```

Open <http://127.0.0.1:8766/> on the Pi. **Opening the live page activates the camera** and enables continuous detection. The first detection loads the model. Click **停止摄像头** to release the camera and press `Ctrl+C` in the server terminal to quit.

### Connect from another computer

For a headless Pi, use `PI_HEADLESS=1 bash start.sh` as the launch command. On the client computer, replace `USER` and `PI_HOST` with the Pi’s SSH username and hostname or IP, then keep this tunnel running.

```bash
ssh -N -L 127.0.0.1:8766:127.0.0.1:8766 USER@PI_HOST
```

Open <http://127.0.0.1:8766/> on the client. PiLens has no user login. Keep it bound to loopback and use port 8766 on both ends.

## First session

| Goal | Control | What to expect |
| --- | --- | --- |
| Inspect one frame | Turn off **连续检测**, click **识别一次** | A fresh detection with labels and scores. Adjust **置信度阈值** from 10% to 95%. |
| Save what you see | **保存画面** | A JPEG of the canvas with any visible boxes. Turn detection off and wait one frame for a clean image. |
| Count appearances | **记录目标出现** → **导出 CSV** | A row when a class count rises. An object can be counted again after disappearing. Export before refreshing. |
| Check the Pi | **设备状态** | CPU temperature when available, free memory and disk space. |

The browser keeps the latest **500 events**. Each row contains `time_utc,label,count`. See [how a count of 1 → 3 → 0 → 1 is recorded](https://github.com/Liu123215/PiLens/wiki/Reference).

## Models and settings

Edit `settings.env` and restart with [start.sh](start.sh). The launcher sources this file as shell code. Use trusted settings and weights.

- **Detection** — `PI_YOLO=models/yolo26n.pt` selects the detector. `PI_SIZE=320` controls inference size. To detect custom classes, supply a compatible model trained on them.
- **Assistant** — Start a separate llama.cpp server with JSON schema support at `127.0.0.1:8080` and alias `pi-chat` to match the example. For Ollama on port `11434`, set `PI_BACKEND=ollama` and `PI_LLM` to an installed model name. The installer provisions neither server.
- **Try it** — Send **识别画面里的物品，再查温度** (“Identify objects, then check the temperature”). Expect `detect` followed by `status`. **拍一张照片** requests a fresh photo without overlays.

## Hardware tests

Keep the server running, close all camera clients and run the first command in another terminal on the Pi. The second also checks assistant tool selection.

```bash
.venv/bin/python tests/smoke.py
TEST_AGENT=1 .venv/bin/python tests/smoke.py
```

The [smoke tests](tests/smoke.py) temporarily activate the camera without saving images. They cover capture, reopening, concurrent requests, input validation and cross-origin rejection.

**Previously tested setup** — Raspberry Pi 5, CSI OV5647, 640 × 480 JPEG, Python 3.13, YOLO26n at 320 and Qwen3.5-2B via llama.cpp. The tests do not measure accuracy or verify installation on a clean OS.

Model weights and captured images are excluded from the repository. Review the applicable Ultralytics terms before deployment or redistribution.
