"""Optional one-frame observation from the existing, local PiLens camera app."""

import json
import math
from http.client import HTTPConnection


def observe(port=8766):
    connection = HTTPConnection("127.0.0.1", port, timeout=35)
    try:
        connection.request(
            "POST",
            "/frame",
            json.dumps({"detect": True}),
            {"Content-Type": "application/json", "X-Pi": "1"},
        )
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"PiLens HTTP {response.status}")
        limit = 4 * 1024 * 1024
        raw = response.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("PiLens frame too large")
        frame = json.loads(raw)
        if (
            not isinstance(frame, dict)
            or frame.get("detected") is not True
            or not isinstance(frame.get("boxes"), list)
        ):
            raise ValueError("invalid PiLens frame")
        if len(frame["boxes"]) > 1000 or not isinstance(frame.get("source", "PiLens"), str):
            raise ValueError("invalid PiLens metadata")
        if frame.get("image") is not None:
            if not isinstance(frame["image"], str):
                raise ValueError("invalid PiLens JPEG")
            for box in frame["boxes"]:
                if (
                    not isinstance(box, dict)
                    or not isinstance(box.get("name"), str)
                    or not isinstance(box.get("xy"), list)
                    or len(box["xy"]) != 4
                    or not all(
                        type(x) in (float, int) and abs(x) <= 1e6 and math.isfinite(x)
                        for x in box["xy"]
                    )
                    or type(box.get("score")) not in (float, int)
                    or not 0 <= box["score"] <= 1
                ):
                    raise ValueError("invalid PiLens detection")
        # Reject invalid UTF-8 and non-finite fields before the HTTP reply is written.
        json.dumps(frame, allow_nan=False, ensure_ascii=False).encode("utf-8")
        return {
            "boxes": frame["boxes"],
            "image": frame.get("image"),
            "source": frame.get("source", "PiLens"),
        }
    finally:
        connection.close()


def detect(port=8766):
    return observe(port)["boxes"]
