# PiLens performance benchmark / 性能测试

**Status / 状态:** Protocol and offline mock tests only. Physical measurements
for YOLO and Qwen3.5-2B running together have not been collected.
目前仅准备测试方法并通过模拟测试，尚无树莓派实测数字。

## Before testing / 测试准备

Run all three conditions on the **same Raspberry Pi**. Connect the camera and
choose a stable, well-lit tabletop scene (no people or personal data).
Close browser clients and other camera apps; keep capture resolution, detector
weights, inference size, threshold, CPU governor, cooling and power supply
unchanged. Start PiLens locally using the [README](../README.md). The benchmark
temporarily activates the camera, discards warm-up frames, and releases the camera
at the end. It stores no images. Keep both server ports bound to localhost.

在同一台树莓派上固定拍摄场景、光照、YOLO 权重、分辨率、推理尺寸、阈值、
供电和散热，关闭其他摄像头客户端。使用本机终端，不通过浏览器或 SSH 隧道
测量帧接口，避免网络影响。请记录实际配置，不要把默认值当作实测值。

Record before each trial / 每轮记录：

- Pi model / RAM; Raspberry Pi OS version, kernel; Python version.
- Camera, capture resolution, detector weight name/hash, inference size and
  confidence threshold; PyTorch/Ultralytics versions.
- Qwen model file and quantization (e.g. GGUF Q4 variant if actually used),
  llama.cpp version, thread count, context size, and CPU/GPU offload settings.
- Power/cooling, background load, CPU temperature and free memory at start/end;
  check for throttling (if available, `vcgencmd get_throttled`).
- Date and Git commit; run order, any failed/invalid trial.

## Three matched conditions / 三组对照

Use the same options for each run; defaults are a 60-second minimum sampling
window, five warm-up frames and 0.45 threshold. The actual duration is reported
and includes the last synchronous frame request.

1. **YOLO alone / 仅检测:** Stop the separate LLM server normally; confirm no
   model process remains. Do not stop PiLens.
   ```bash
   python3 tests/benchmark.py alone > bench-alone-1.json
   ```
2. **LLM loaded, idle / 模型已加载但空闲:** Start the local llama.cpp service
   configured in the README (alias `pi-chat`); keep it loaded and do not send any
   other prompts. The script warms the text endpoint before measurement.
   ```bash
   python3 tests/benchmark.py idle > bench-idle-1.json
   ```
3. **Concurrent generation / 同时生成:** Use the same loaded service and model.
   The script sends repeated identical text-only streaming prompts with
   `temperature=0`, maximum 128 output tokens and one request at a time.
   It bypasses the PiLens agent, so no extra camera jobs are requested.
   ```bash
   python3 tests/benchmark.py active > bench-active-1.json
   ```

Repeat each condition at least three times; alternate order across repetitions
and let temperature stabilize. Keep the fixed prompt, generation settings and
model/backend identical, and record any caching behavior. For a shorter smoke
test of the script, use `--seconds 5`, but not for a published benchmark.
If active trials have no complete frame within observed text-decoding intervals,
increase the duration or token limit, restart the complete matched set with the
new settings, and report the difference. Never substitute synthetic results.

## Interpreting output / 如何解读

- `frames_per_second`: completed **detected-frame API requests per second**,
  one sequential local client. Not camera sensor FPS, browser-rendered FPS or
  isolated YOLO inference FPS. JPEG encoding, capture and JSON are included.
- `latency_p50_ms` / `latency_p95_ms`: nearest-rank elapsed frame-request
  latency across the entire sampling window. Report sample counts, and beware
  noisy p95 from small samples.
- Active mode records the fraction of time between first and last observed
  text chunks of streaming requests, clipped to the measurement window.
  `frames_fully_inside_decode` includes only frame requests fully contained in
  those intervals, with throughput divided by their total observed duration.
  This is a conservative interval-based approximation, not direct measurement
  of CPU utilization or a token rate. Report this separately from overall
  throughput; a request overlapping only prefill is not proof of decoding.
- LLM first-text and total-response p50/p95 consider complete text requests
  lying wholly inside the measurement window. If none finish within it, these
  statistics are null; rerun for longer. Chunk counts are not tokens.
- A failure or no overlap is an invalid trial, not zero performance. Save
  successful JSON files locally; review before sharing. Do not claim real
  capacity or browser FPS based on the mock tests.

### Results (not measured) / 实测记录（待填写）

| Condition | Trial | Frames | Wall s | API frames/s | p50 ms | p95 ms | Decode fraction | Fully overlapping frames | LLM first-text p50 ms | LLM response p50 ms |
|---|---|---|---|---|---|---|---|---|---|---|
| YOLO alone | 1–3 | | | | | | N/A | N/A | N/A | N/A |
| Loaded idle | 1–3 | | | | | | N/A | N/A | N/A | N/A |
| Active generation | 1–3 | | | | | | | | | |

Use one row per actual trial and summarize median/worst values without
discarding slow valid runs. Each condition must use a matching configuration.
Do not publish unfilled or mock numbers as PiLens performance.

## Offline script check / 无硬件测试

From the repository root:

```bash
python3 tests/test_benchmark.py
```

The unit tests mock frame requests and streaming text events; they validate
mode behavior, overlap handling, invalid-run rejection and percentile
calculation without a camera or model. They don't measure real performance.
