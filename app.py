"""Local camera console. Only named Python actions are exposed to the model."""
import workbench
import base64
import json
import os
import re
import shutil
import threading
import time
import webbrowser
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
PORT = 8766
MODEL = os.getenv("PI_LLM", "qwen3.5:2b")
BACKEND = os.getenv("PI_BACKEND", "ollama")
WEIGHTS = os.getenv("PI_YOLO", "models/yolov8n.pt")
lock = threading.Lock()
camera = detector = None
source = "未启动"


def close_camera():
    global camera, source
    if camera is not None:
        if source == "CSI":
            camera.close()
        else:
            camera.release()
        camera = None
    source = "未启动"


last_use = 0.0


def idle_cleanup():
    while True:
        time.sleep(3)
        with lock:
            if camera is not None and time.monotonic() - last_use > 12:
                close_camera()


def capture():
    global camera, source
    import cv2
    if camera is None:
        if "PI_USB" in os.environ:
            camera = cv2.VideoCapture(int(os.environ["PI_USB"]))
            source = "USB"
        else:
            from picamera2 import Picamera2
            camera = Picamera2()
            source = "CSI"
            config = camera.create_video_configuration(main={"size": (640, 480), "format": "RGB888"})
            camera.configure(config)
            camera.start()
            time.sleep(0.6)
    if source == "CSI":
        return camera.capture_array()
    ok, frame = camera.read()
    if not ok:
        raise RuntimeError("USB 摄像头无画面，请检查 PI_USB 编号")
    return frame


def frame_data(detect, threshold):
    global detector, last_use
    import cv2
    with lock:
        try:
            last_use = time.monotonic()
            frame = capture()
        except Exception:
            close_camera()
            raise
        boxes = []
        if detect:
            if detector is None:
                if not Path(WEIGHTS).exists():
                    raise RuntimeError("缺少模型 " + WEIGHTS + "，请运行安装脚本或检查 PI_YOLO")
                from ultralytics import YOLO
                detector = YOLO(WEIGHTS, task="detect")
            result = detector.predict(frame, imgsz=int(os.getenv("PI_SIZE", "320")),
                                      conf=threshold, device="cpu", verbose=False)[0]
            for box in result.boxes:
                boxes.append(dict(name=result.names[int(box.cls.item())],
                                  score=round(box.conf.item(), 3), xy=box.xyxy[0].tolist()))
        ok, jpeg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 83])
        if not ok:
            raise RuntimeError("画面编码失败")
        last_use = time.monotonic()
        return dict(image=base64.b64encode(jpeg).decode(), boxes=boxes, source=source, detected=detect)


def status():
    parts = []
    temp = Path("/sys/class/thermal/thermal_zone0/temp")
    if temp.exists():
        parts.append(f"CPU {int(temp.read_text()) / 1000:.1f} °C")
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            parts.append(f"可用内存 {int(line.split()[1]) / 1048576:.2f} GiB")
    parts.append(f"磁盘可用 {shutil.disk_usage(ROOT).free / 2**30:.2f} GiB")
    return " · ".join(parts)


def detect(threshold):
    frame = frame_data(True, threshold)
    counts = Counter(b["name"] for b in frame["boxes"])
    summary = "，".join(f"{name} × {n}" for name, n in counts.items())
    return dict(frame=frame, text=summary or "本帧没有达到阈值的目标。")


def snapshot(threshold):
    return dict(frame=frame_data(False, threshold), save=True, text="已拍摄，浏览器将下载原图。")


# New tools take a confidence threshold and return a dict with at least 'text'.
TOOLS = {
    "detect": ("拍摄并用 YOLO 识别物品、查看画面或计数", detect),
    "status": ("查询树莓派温度、内存和磁盘", lambda threshold: dict(text=status())),
    "photo": ("拍照并下载原图", snapshot),
}


def gemma(query, prompt=None, schema=None):
    instruction = prompt or (
        "You are the local PiLens assistant. Reply briefly in the user's language. "
        "In chat you cannot see images or execute system commands. Never invent device readings."
    )
    body = dict(model=MODEL, stream=False, temperature=0 if schema else 0.4,
                reasoning_effort="none", max_tokens=80 if schema else 320,
                messages=[dict(role="system", content=instruction), dict(role="user", content=query)])
    if schema:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "tools", "schema": schema}}
    req = Request("http://127.0.0.1:8080/v1/chat/completions", json.dumps(body).encode(),
                  {"Content-Type": "application/json"})
    with urlopen(req, timeout=210) as response:
        msg = json.load(response)["choices"][0]["message"]["content"]
    if not isinstance(msg, str) or not msg.strip():
        raise ValueError("Gemma did not return text")
    return msg.strip()


def local_actions(query, prompt, schema):
    # Limit camera use to explicit requests, even if the LLM suggests a tool.
    if re.search(r"不要|别拍|别打开|别识别|别检测|不用|禁止|取消|不需要|不拍|do not|don't|never", query, re.I):
        return None
    allowed = []
    if re.search(r"识别|检测物品|画面里|桌上有什么|看一下桌|detect|identify|what.*(see|frame|desk)", query, re.I):
        allowed.append("detect")
    if re.search(r"温度|内存|磁盘|设备状态|系统状态|temperature|memory|disk|status", query, re.I):
        allowed.append("status")
    if re.search(r"拍照|拍一?张|拍个|快照|保存画面|photo|snapshot|take a picture", query, re.I):
        allowed.append("photo")
    if not allowed:
        return None
    answer = json.loads(gemma(query, prompt, schema))
    actions = answer.get("actions")
    if not isinstance(actions, list) or len(actions)>3:
        raise ValueError("Invalid action list")
    return [a for a in actions if a in allowed]


def agent(query, threshold):
    query = query.strip()
    if re.fullmatch(r"(?i)(你好呀?|您好|嗨|哈喽|早上好|晚上好|hello|hi|hey)[！!。，,.？? ]*", query):
        return dict(results=[dict(tool="PiLens", text="你好！我可以识别物品、拍照或查询树莓派状态。")])
    descriptions = {name: item[0] for name, item in TOOLS.items()}
    schema = {"type": "object", "properties": {"actions": {"type": "array",
              "items": {"type": "string", "enum": list(TOOLS)}, "maxItems": 3}},
              "required": ["actions"], "additionalProperties": False}
    prompt = "只选择明确需要的工具，按执行顺序输出 JSON 对象，actions 是工具名数组。不支持则返回空数组。工具：" + json.dumps(descriptions, ensure_ascii=False)
    messages = [dict(role="system", content=prompt), dict(role="user", content=query)]
    if BACKEND == "litert":
        actions = local_actions(query, prompt, schema)
        if actions is None:
            return dict(results=[dict(tool="Gemma", text=gemma(query))])
    else:
        if BACKEND == "llamacpp":
            endpoint = "http://127.0.0.1:8080/v1/chat/completions"
            body = dict(model=MODEL, stream=False, messages=messages, temperature=0,
                        max_tokens=96, json_schema=schema)
        elif BACKEND == "ollama":
            endpoint = "http://127.0.0.1:11434/api/chat"
            body = dict(model=MODEL, stream=False, think=False, format=schema, messages=messages,
                        options=dict(num_ctx=2048, num_predict=96, temperature=0, num_thread=3))
        else:
            raise ValueError("请检查 PI_BACKEND 配置")
        req = Request(endpoint, data=json.dumps(body, ensure_ascii=False).encode(),
                      headers={"Content-Type": "application/json"})
        with urlopen(req, timeout=150) as response:
            payload = json.load(response)
        msg = payload["choices"][0]["message"] if BACKEND == "llamacpp" else payload["message"]
        actions = json.loads(msg["content"])["actions"]
    if not isinstance(actions, list) or len(actions) > 3 or any(
            not isinstance(a, str) or a not in TOOLS for a in actions):
        raise ValueError("工具选择无效")
    # A model suggestion alone must never trigger a photo download.
    photo_request = re.search(r"拍照|拍摄|拍一?张|拍个|拍下|照相|抓拍|快照|保存.*(?:图|画面|照片)|photo|snapshot|take a picture", query, re.I)
    if not photo_request or re.search(r"不要|别拍|不拍|不用|禁止|取消|不需要|do not|don't", query, re.I):
        actions = [a for a in actions if a != "photo"]
    results = []
    for name in dict.fromkeys(actions):
        try:
            results.append(dict(tool=name, **TOOLS[name][1](threshold)))
        except Exception as exc:
            results.append(dict(tool=name, text=f"执行失败：{exc}"))
    return dict(results=results)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30

    def reply(self, data, code=200, mime="application/json"):
        content = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        if getattr(self,"extra_policy",False):
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; media-src data: blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        if self.path == "/guide":
            return self.reply((ROOT / "guide.html").read_bytes(), mime="text/html; charset=utf-8")
        if self.path == "/manage":
            self.extra_policy=True
            return self.reply((ROOT / "manage.html").read_bytes(), mime="text/html; charset=utf-8")
        if self.path == "/":
            return self.reply((ROOT / "index.html").read_bytes(), mime="text/html; charset=utf-8")
        self.reply(dict(model=MODEL, backend=BACKEND, weights=Path(WEIGHTS).name) if self.path == "/info" else {})

    def do_POST(self):
        host = self.headers.get("Host")
        if host not in {f"127.0.0.1:{PORT}", f"localhost:{PORT}"} or self.headers.get(
                "Origin") not in (None, "http://" + host) or self.headers.get("X-Pi") != "1":
            self.close_connection = True
            return self.reply(dict(error="仅允许本机页面操作"), 403)
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= (2200000 if self.path=="/workbench" else 4096):
                self.close_connection = True
                raise ValueError("请求长度无效")
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError("请求体应为 JSON 对象")
            if self.path == "/agent" and (not isinstance(data.get("query"), str) or not data["query"].strip()):
                raise ValueError("请提供非空文本指令")
            threshold = float(data.get("threshold", 0.45))
            if not 0.1 <= threshold <= 0.95:
                raise ValueError("阈值超出范围")
        except (ValueError, TypeError, OverflowError, RecursionError) as exc:
            self.close_connection = True
            message = str(exc) if type(exc) is ValueError and str(exc) in ("请求体应为 JSON 对象", "请提供非空文本指令", "请求长度无效", "阈值超出范围") else "请求格式错误"
            return self.reply(dict(error=message), 400)
        try:
            if self.path == "/workbench":
                try:
                    result=workbench.api(data,self.headers.get("X-Pi-Session",""))
                except PermissionError as exc:
                    return self.reply(dict(error=str(exc)),403)
                except (ValueError, KeyError, TypeError) as exc:
                    return self.reply(dict(error=str(exc)),400)
            elif self.path == "/frame":
                result = frame_data(data.get("detect") is True, threshold)
            elif self.path == "/stop":
                with lock:
                    close_camera()
                result = {}
            elif self.path == "/agent":
                result = agent(data["query"][:500], threshold)
            elif self.path[1:] in TOOLS:
                result = TOOLS[self.path[1:]][1](threshold)
            else:
                return self.reply(dict(error="未知操作"), 404)
        except Exception as exc:
            return self.reply(dict(error=str(exc) or type(exc).__name__), 503)
        self.reply(result)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=idle_cleanup, daemon=True).start()
    url = f"http://127.0.0.1:{PORT}/"
    print("PiLens 已启动", url, "按 Ctrl+C 退出", flush=True)
    if os.getenv("PI_HEADLESS") != "1" and (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        threading.Timer(1, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        with lock:
            close_camera()
        server.server_close()
