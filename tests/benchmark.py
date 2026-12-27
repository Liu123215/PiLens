"""Measure local PiLens frame-request performance with optional llama.cpp load.

Run on the Raspberry Pi, with PiLens already running, and all browser clients
closed. Use a fixed scene without people or private material. In each mode run:
    python3 tests/benchmark.py alone
    python3 tests/benchmark.py idle
    python3 tests/benchmark.py active

alone: stop the LLM server; idle: load/warm Qwen in llama.cpp, then leave it
idle; active: use the same loaded model, with text-only streaming requests.
PiLens stays on 127.0.0.1:8766; llama.cpp on 127.0.0.1:8080 (alias pi-chat).
Keep camera, detector, resolution, confidence, cooling and model settings fixed.
Each mode discards five warmup frames, then measures at least 60 seconds.
Repeat each mode three times, varying order to reduce thermal/order bias.
Close other clients. Camera is temporarily activated and released on exit.
No images, prompts from the user, or generated text are stored.

The JSON output is API-level (one sequential client), not browser FPS or
standalone YOLO kernel speed. Active intervals approximate text decoding from
the first to the last streamed content chunk, not exact GPU/CPU utilization.
An active run without measurable overlap is invalid. Results are not hardware
measurements until this is actually run on the target Pi.
"""

import argparse
import json
import math
import threading
import time
from urllib.request import Request, urlopen

PI = "http://127.0.0.1:8766"
LLM = "http://127.0.0.1:8080"
PROMPT = "Explain how plants use sunlight to grow, in a detailed paragraph."


def request(url, payload, headers=None):
    return urlopen(Request(url, json.dumps(payload).encode(), {
        "Content-Type": "application/json", **(headers or {}),
    }), timeout=180)


def post_frame(path, payload):
    with request(PI + "/" + path, payload,
                 {"Origin": PI, "X-Pi": "1"}) as response:
        return json.load(response)


def frame(threshold):
    data = post_frame("frame", {"detect": True, "threshold": threshold})
    if data.get("detected") is not True or not data.get("image"):
        raise RuntimeError("frame response did not contain a detected image")


def stream_text(model, max_tokens):
    start = time.monotonic()
    first = last = None
    chunks = 0
    finished = False
    with request(LLM + "/v1/chat/completions", {
        "model": model, "messages": [{"role": "user", "content": PROMPT}],
        "max_tokens": max_tokens, "temperature": 0, "stream": True,
    }) as response:
        for line in response:
            if not line.startswith(b"data:"):
                continue
            payload = line[5:].strip()
            if payload == b"[DONE]":
                finished = True
                break
            event = json.loads(payload)
            if event.get("error"):
                raise RuntimeError("LLM streaming request returned an error")
            for choice in event.get("choices", []):
                if choice.get("finish_reason") is not None:
                    finished = True
                delta = choice.get("delta", {})
                if delta.get("content") or delta.get("reasoning_content"):
                    last = time.monotonic()
                    if first is None:
                        first = last
                    chunks += 1
    end = time.monotonic()
    if not finished or first is None:
        raise RuntimeError("Incomplete LLM stream or no text chunks")
    return {"requested": start, "first": first, "last": last, "finished": end,
            "text_chunks": chunks}


def percentile(values, q):
    """Nearest-rank percentile (requires at least one sample)."""
    return sorted(values)[max(0, math.ceil(q * len(values)) - 1)]


def summarize_frames(frames, seconds):
    ms = [(end - start) * 1000 for start, end in frames]
    return {
        "completed_frames": len(frames),
        "frames_per_second": round(len(frames) / seconds, 3) if seconds else None,
        "latency_p50_ms": round(percentile(ms, .5), 2) if ms else None,
        "latency_p95_ms": round(percentile(ms, .95), 2) if ms else None,
    }


def summarize_active(frames, streams, start, end):
    ranges = [(max(start, s["first"]), min(end, s["last"]))
              for s in streams if s["last"] > s["first"]]
    ranges = [(a, b) for a, b in ranges if b > a]
    # One streaming worker means intervals cannot overlap each other.
    active_seconds = sum(b - a for a, b in ranges)
    inside = [(x, y) for x, y in frames if any(a <= x and y <= b for a, b in ranges)]
    overlap = [(x, y) for x, y in frames if any(x < b and y > a for a, b in ranges)]
    complete_requests = [s for s in streams
                         if start <= s["requested"] and s["finished"] <= end]
    result = {
        "observed_decode_seconds": round(active_seconds, 3),
        "decode_fraction": round(active_seconds / (end - start), 3),
        "frames_with_any_decode_overlap": len(overlap),
        "frames_fully_inside_decode": summarize_frames(inside, active_seconds),
        "complete_llm_requests_in_window": len(complete_requests),
    }
    for key, values in (
        ("llm_first_text_ms", [(s["first"] - s["requested"]) * 1000 for s in complete_requests]),
        ("llm_response_ms", [(s["finished"] - s["requested"]) * 1000 for s in complete_requests]),
    ):
        result[key + "_p50"] = round(percentile(values, .5), 2) if values else None
        result[key + "_p95"] = round(percentile(values, .95), 2) if values else None
    if not inside:
        raise RuntimeError("No complete frame inside observed decode intervals; "
                           "increase duration or token limit and repeat")
    return result


def run(args):
    streams, errors, frames = [], [], []
    stop = threading.Event()
    worker = None

    def load():
        try:
            while not stop.is_set():
                streams.append(stream_text(args.model, args.tokens))
        except Exception as error:
            errors.append(error)
            stop.set()

    try:
        if args.mode in ("idle", "active"):
            # Warm up and verify the actual text endpoint before timing.
            stream_text(args.model, args.tokens)
        for _ in range(args.warmup):
            frame(args.threshold)
        start = time.monotonic()
        if args.mode == "active":
            worker = threading.Thread(target=load)
            worker.start()
        while time.monotonic() - start < args.seconds and not stop.is_set():
            before = time.monotonic()
            frame(args.threshold)
            frames.append((before, time.monotonic()))
        end = time.monotonic()
    finally:
        stop.set()
        if worker is not None:
            worker.join()
        post_frame("stop", {})
    if errors:
        raise RuntimeError("LLM load failed") from errors[0]
    if not frames:
        raise RuntimeError("No completed frames")
    elapsed = end - start
    result = {
        "mode": args.mode, "requested_seconds": args.seconds,
        "actual_seconds": round(elapsed, 3), "threshold": args.threshold,
        "warmup_frames": args.warmup, **summarize_frames(frames, elapsed),
    }
    if args.mode in ("idle", "active"):
        result.update(llm_alias=args.model, max_tokens=args.tokens,
                      prompt=PROMPT)
    if args.mode == "active":
        result.update(summarize_active(frames, streams, start, end))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", choices=["alone", "idle", "active"])
    parser.add_argument("--seconds", type=float, default=60)
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--threshold", type=float, default=.45)
    parser.add_argument("--model", default="pi-chat")
    parser.add_argument("--tokens", type=int, default=128)
    args = parser.parse_args()
    if (not math.isfinite(args.seconds) or args.seconds <= 0 or args.warmup < 1
            or not .1 <= args.threshold <= .95 or args.tokens < 1):
        parser.error("require positive seconds/warmup/tokens and .10 <= threshold <= .95")
    print(json.dumps(run(args), indent=2))


if __name__ == "__main__":
    main()
