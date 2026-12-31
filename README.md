# PiLens

## Full installation on Raspberry Pi OS 64-bit Desktop (Trixie)

Use Raspberry Pi 5 (8 GB recommended), an ARM64 desktop user session and at least 20 GiB free. The full installation expects the checkout at `~/PiLens`; use a fresh checkout or review an existing one before resuming. Review the scripts and [Gemma terms](https://ai.google.dev/gemma/terms) first. The installer includes Pi Workbench, offline speech, Gemma 4 E4B, YOLO and restricted sudo helpers for fan, cache, package and power operations.

```bash
sudo apt-get update && sudo apt-get install -y git && cd "$HOME" && git clone --depth 1 --branch main https://github.com/Liu123215/PiLens.git PiLens && bash "$HOME/PiLens/install.sh" --full
```

Resume with `bash ~/PiLens/install.sh --full`. Existing settings are preserved; if the model configuration conflicts, the full installer stops before package or model downloads and service changes. Review the existing settings rather than overwriting them. Model downloads support resuming and SHA-256 verification. A verified complete partial download is reused; an incomplete transfer is retained for retry. If a completed partial fails its checksum or curl reports an unsupported resume range (error 33), the installer discards only that temporary `.part` file and stops: rerun to download it afresh. An existing final model file with a bad checksum is left untouched for manual review. Verify the full installation with `bash ~/PiLens/install.sh --check`; existing services, the model endpoint, offline local tests and device health are checked. The installer enables the PiLens user service, which starts the Gemma service. SSH and Raspberry Pi Connect setup are separate.

Open the desktop manager or run `~/pilens-pair` and visit <http://127.0.0.1:8766/manage>. Enter the one-time pairing code. For camera-only setup, see the basic installation below. [Chinese instructions](README.zh-CN.md).

**Local management** · [Gemma and Pi Workbench setup](LOCAL-GEMMA.md) · Open `/manage` to check devices, diagnose faults or confirm fan speed changes. Use the full installer above for models and services.

**English** · [简体中文](README.zh-CN.md)　|　[Wiki](https://github.com/Liu123215/PiLens/wiki) · [Setup](https://github.com/Liu123215/PiLens/wiki/Getting-started) · [Configuration](https://github.com/Liu123215/PiLens/wiki/Configuration) · [Troubleshooting](https://github.com/Liu123215/PiLens/wiki/Troubleshooting) · [API & tests](https://github.com/Liu123215/PiLens/wiki/Reference)

Turn a Raspberry Pi and a camera into a local object detection console. Watch a live feed, identify objects with YOLO, save a JPEG or export a CSV of appearances. The interface is in Chinese. The [bilingual control guide](https://github.com/Liu123215/PiLens/wiki) maps each button to its action.

## Start here

- **Live camera on a Raspberry Pi:** [Run on a Raspberry Pi](#run-on-a-raspberry-pi) for camera-based detection.
- **Fixed-data preview:** Choose **Code → Download ZIP**, extract it, and open [index.html](index.html) from disk. No Pi, camera or model is needed. Move the confidence slider from **45% to 65%**: the phone disappears because its simulated score is 62%; the keyboard and cup remain.
- **Rover simulator:** [PiLens Rover](robot/README.md) provides a Chinese driving console, separate vehicle host, AI mission proposals, virtual LiDAR, grid mapping and replay. With Python 3.10+, run `python3 -m robot.station --open`; no camera, separate chat model or motor hardware is needed. [Study and results (Chinese)](robot/RESEARCH.md) · [Equipment and budget (Chinese)](robot/BOM.md).

## Recorded functional baseline and current full-install target

| Item | Recorded configuration |
| --- | --- |
| Hardware and camera | Raspberry Pi 5, CSI OV5647 |
| Image and detection | 640 × 480 JPEG; YOLO26n, inference size 320 |
| Earlier functional smoke-test assistant | Python 3.13; llama.cpp + Qwen3.5-2B |
| Current full-install target | Raspberry Pi OS 64-bit Desktop (Trixie), LiteRT-LM 0.21.0 + Gemma 4 E4B, YOLO26n |

The hardware test below is a functional smoke test, not an accuracy evaluation or a clean-system installation test. The full installer requires validation on a fresh physical system. The on-screen FPS measures the browser's completed refresh cadence, not YOLO-only inference FPS. Frame API throughput and latency are separate measurements; do not treat them as browser FPS or compare results across different backends, workloads or image sizes without controlled tests.

## Security and data

The visual console has no user login; management actions at `/manage` require a separate one-time pairing code (valid for 5 minutes, consumed even on incorrect entry) and a session valid for up to 8 hours. A new successful pairing invalidates the previous session. Device changes require confirmation; system upgrade, reboot and shutdown also require the displayed confirmation phrase. Both pages listen on loopback, not publicly; use the SSH tunnel below for remote access. Camera frames travel between the Pi and the connected browser; saved frames and exported CSVs are downloaded by the browser. Visual-console assistant text is sent to the configured model service. The paired management console can explicitly send a selected image to the local Gemma service. Do not expose either page publicly or share the pairing code.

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

The browser draws the boxes and handles downloads. The optional visual assistant selects from three actions — detect objects, take a photo and check device status. Gemma mode also answers text questions. The paired management console has its own restricted device tools and confirmation flow. Camera frames stay in the Pi and browser pipeline. **Direct controls work without an LLM.**

## Run on a Raspberry Pi

For basic vision only (no Gemma, Workbench or offline speech provisioning), use 64-bit Raspberry Pi OS with Git, working package sources and internet access for installation. Close other camera apps. For CSI cameras, check that `rpicam-hello --list-cameras` lists your sensor.

```bash
git clone https://github.com/Liu123215/PiLens.git
cd PiLens
bash install.sh
```

[install.sh](install.sh) uses `sudo` for system packages, creates `.venv`, installs Python dependencies and fetches YOLO26n weights. It copies [settings.env.example](settings.env.example) to `settings.env` if missing. For a USB camera, uncomment `PI_USB=0` there and adjust the device index before starting.

```bash
bash start.sh
```

Open <http://127.0.0.1:8766/> on the Pi. **The camera starts in standby.** Click **启动摄像头** to start the preview, or **识别一次** to capture and detect once. Continuous detection is checked by default but only runs after starting the preview. The first detection loads the model. Click **停止摄像头** to release the camera and press `Ctrl+C` in the server terminal to quit.

### Startup check and quick troubleshooting

After startup, click **启动摄像头** to show the camera feed. Continuous detection is enabled by default for an active preview; detected objects show boxes and confidence scores. The first detection loads the model.

| Symptom | Check first |
| --- | --- |
| Camera not found | Close other camera apps. For CSI, run `rpicam-hello --list-cameras`; for USB, check the `PI_USB` index. |
| Weights download fails | Check the network and installer output, then retry the download. |
| Port 8766 is in use | Check services and terminal logs on the Pi; stop the other service using that port and retry. |
| SSH tunnel is unreachable | Check the username, host, active tunnel and port 8766 on both ends, then open the local address. |

See the [Wiki troubleshooting guide](https://github.com/Liu123215/PiLens/wiki/Troubleshooting) for more steps.

### Connect from another computer

For a headless Pi, use `PI_HEADLESS=1 bash start.sh` as the launch command. On the client computer, replace `USER` and `PI_HOST` with the Pi’s SSH username and hostname or IP, then keep this tunnel running.

```bash
ssh -N -L 127.0.0.1:8766:127.0.0.1:8766 USER@PI_HOST
```

Open <http://127.0.0.1:8766/> on the client. The visual console has no user login; keep it bound to loopback and use port 8766 on both ends. To use management, generate a pairing code in the Pi's SSH session and visit `/manage` over the same tunnel.

## First session

| Goal | Control | What to expect |
| --- | --- | --- |
| Inspect one frame | Turn off **连续检测** (continuous detection), click **识别一次** (detect once) | A fresh detection with labels and scores. Adjust **置信度阈值** (confidence threshold) from 10% to 95%. |
| Save what you see | **保存画面** (save frame) | A JPEG of the canvas with any visible boxes. Turn detection off and wait one frame for a clean image. |
| Count appearances | **记录目标出现** (record appearances) → **导出 CSV** (export CSV) | A row when a class count rises. An object can be counted again after disappearing. Export before refreshing. |
| Check the Pi | **设备状态** (device status) | CPU temperature when available, free memory and disk space. |

The browser keeps the latest **500 events**. Each row contains `time_utc,label,count`. See [how a count of 1 → 3 → 0 → 1 is recorded](https://github.com/Liu123215/PiLens/wiki/Reference).

## Models and settings

Edit `settings.env` and restart with [start.sh](start.sh). The launcher sources this file as shell code. Use trusted settings and weights.

- **Detection** — `PI_YOLO=models/yolo26n.pt` selects the detector. `PI_SIZE=320` controls inference size. To detect custom classes, supply a compatible model trained on them.
- **Full-install assistant** — `PI_BACKEND=litert` and `PI_LLM=gemma-4-e4b` connect to the local LiteRT-LM service at `127.0.0.1:8080`. The full installer provides the model and service. See [LOCAL-GEMMA.md](LOCAL-GEMMA.md).
- **Optional basic-install backends** — Start a separate llama.cpp server with JSON schema support at `127.0.0.1:8080` and alias `pi-chat` to match the example. For Ollama on port `11434`, set `PI_BACKEND=ollama` and `PI_LLM` to an installed model name. The basic installer provisions neither server.
- **Try it** — Send **识别画面里的物品，再查温度** (“Identify objects, then check the temperature”). Expect `detect` followed by `status`. **拍一张照片** requests a fresh photo without overlays.

## Hardware tests

Keep the server running, close all camera clients and run the first command in another terminal on the Pi. The second also checks assistant tool selection.

```bash
.venv/bin/python tests/smoke.py
TEST_AGENT=1 .venv/bin/python tests/smoke.py
```

The [smoke tests](tests/smoke.py) temporarily activate the camera without saving images. They cover capture, reopening, concurrent requests, input validation and cross-origin rejection.

For hardware-free regression tests, run `python3 -m unittest discover -s tests -v` from the project root; these tests use isolated simulations or mocks where needed and do not verify the physical camera, fan or clean-system installation. See the [recorded baseline](#recorded-functional-baseline-and-current-full-install-target) for scope.

## Licensing and third-party components

The repository excludes model weights and captured images. No project LICENSE file was found at the repository root; ask the maintainer about authorization before using or redistributing the project code.

Model weights and dependencies have their own terms. Before deployment or redistribution, review [Gemma terms](https://ai.google.dev/gemma/terms), [Ultralytics licensing](https://www.ultralytics.com/license), the [Qwen3.5-2B model card](https://huggingface.co/Qwen/Qwen3.5-2B), and the [llama.cpp license](https://github.com/ggml-org/llama.cpp/blob/master/LICENSE). For other dependencies, see the [installer](install.sh) and each project's license.
