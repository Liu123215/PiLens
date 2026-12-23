"""Mother station. Serves the UI, brokers motion calls and isolates AI and vision."""

import argparse
import csv
import threading
from contextlib import nullcontext
from http.client import HTTPException
from importlib.resources import files
from pathlib import Path

from .assistant import Copilot, ModelFailure
from .diagnostics import check_model, runtime
from .host import DEFAULT_DB, ENDPOINTS, open_host, run
from .lidar import read_latest
from .mapping import archive
from .mission import DEFAULT_SPEED
from .navigation import decode_scan
from .signal_quality import Analyzer
from .transport import Remote, Unavailable, client_id, encode, port
from .vision import observe

WEB = files("robot").joinpath("web")
MATERIALS = files("robot").joinpath("data").joinpath("bom.csv")


def assets():
    # Only the published catalogue is served. The operator's inventory stays in the browser.
    with MATERIALS.open("r", encoding="utf-8-sig", newline="") as stream:
        materials = list(csv.DictReader(stream))
    files = {"/bom.json": (encode(materials), "application/json; charset=utf-8")}
    for path in WEB.iterdir():
        mime = {
            ".html": "text/html",
            ".js": "text/javascript",
            ".css": "text/css",
            ".svg": "image/svg+xml",
        }.get(Path(path.name).suffix)
        if mime and path.is_file():
            route = "/" if path.name == "index.html" else "/" + path.name
            files[route] = path.read_bytes(), mime + "; charset=utf-8"
    return files


class Station:
    def __init__(
        self, host, copilot=None, camera_port=None, lidar_file=None, quality_engine="python"
    ):
        self.host = host
        self.copilot = copilot or Copilot()
        self.camera_port = camera_port
        self.lidar_file = lidar_file
        self.camera_lock = threading.Lock()
        self.analyzer = Analyzer(quality_engine)

    def call(self, path, data):
        client = client_id(data)
        if path == "/api/config":
            return dict(
                self.host.call(path, {"client": client}),
                **self.copilot.config(),
                stationRuntime=runtime(),
                qualityEngine=self.analyzer.engine,
                split=isinstance(self.host, Remote),
                lidar=self.lidar_file is not None,
                camera=self.camera_port is not None,
            )
        if path == "/api/check":
            return check_model(self.copilot, data.get("provider"))
        if path == "/api/chat":
            state = self.host.call("/api/state", {"client": client})
            try:
                proposal = self.copilot.chat(data, state)
            except ModelFailure as exc:
                raise Unavailable(str(exc)) from None
            metric = proposal.pop("survey", None)
            if metric:
                speed = data.get("speed", DEFAULT_SPEED)
                plan = self.host.call(
                    "/api/survey", dict(client=client, metric=metric, speed=speed)
                )
                proposal["speed"] = speed
                proposal["steps"] = plan["steps"]
                order = " → ".join(plan["order"] + ["H"])
                criterion = "用时" if metric == "eta" else "路程"
                proposal["answer"] = (
                    f"比较了 24 种顺序，按{criterion}最短选择 {order}。"
                    f"四点各扫描一次后回站。限速 {speed:.2f} 米/秒，预计 {plan['distance']:.2f} 米、{plan['eta']:.1f} 秒。"
                )
            if proposal["steps"]:
                proposal["review"] = self.review(client, proposal["steps"])
            return proposal
        if path == "/api/map":
            return dict(archive=archive(self.host.call("/api/grid", {"client": client})))
        if path == "/api/lidar":
            if self.lidar_file is None:
                raise ValueError("母机未启用 --lidar-file")
            try:
                return read_latest(self.lidar_file)
            except (OSError, ValueError, RecursionError, OverflowError):
                raise Unavailable("外接扫描不可用，检查数据格式和发布时钟（1.5 秒内）") from None
        if path == "/api/quality":
            return self.analyzer.analyze(data.get("scan"))
        if path == "/api/scan":
            return decode_scan(data.get("scan"))
        if path == "/api/vision":
            if self.camera_port is None:
                raise ValueError("未启用视觉桥，请用 --camera-port 8766 启动母机")
            if not self.camera_lock.acquire(blocking=False):
                raise Unavailable("正在采集，请稍后重试")
            try:
                return observe(self.camera_port)
            except (OSError, HTTPException, RuntimeError, ValueError, RecursionError):
                raise Unavailable("未取得图像，请检查 PiLens 摄像头服务和 YOLO 权重") from None
            finally:
                self.camera_lock.release()
        if path in ENDPOINTS:
            return self.host.call(path, data)
        raise LookupError

    def review(self, client, steps):
        """Chain a proposal into deterministic checks. No model can approve itself."""
        state = self.host.call("/api/state", {"client": client})
        items = [dict(role="dispatcher", ok=True, text=f"已整理 {len(steps)} 个合法步骤")]
        try:
            route = self.host.call("/api/plan", {"client": client, "steps": steps})
            verdict = f"路径可达，预计 {route['distance']:.1f} 米"
        except ValueError as exc:
            route, verdict = None, str(exc)
        items.append(dict(role="navigator", ok=route is not None, text=verdict))
        issues = []
        if state["locked"]:
            issues.append("急停已锁定")
        if state["fault"]:
            issues.append("LiDAR 离线")
        if state["mode"] in ("manual", "running", "paused"):
            issues.append("底盘占用中")
        items.append(
            dict(
                role="safety", ok=not issues, text="、".join(issues) or "仿真联锁正常，启动时将复核"
            )
        )
        scans = sum(s["op"] == "scan" for s in steps)
        wait = sum(s.get("seconds", 0) for s in steps)
        items.append(dict(role="analyst", ok=True, text=f"扫描 {scans} 次，等待 {wait:g} 秒"))
        return items


def main():
    parser = argparse.ArgumentParser(description="PiLens 无人车母机控制台（仅仿真）")
    parser.add_argument("--port", type=port, default=8790)
    parser.add_argument("--open", action="store_true", help="启动后使用默认浏览器打开本机控制台")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--host-port", type=port, help="连接本机或 SSH 转发的独立车端")
    mode.add_argument("--db", default=DEFAULT_DB, help="内置车端数据库，:memory: 不写盘")
    parser.add_argument("--camera-port", type=port, help="显式允许手动请求 PiLens 单帧")
    parser.add_argument("--lidar-file", type=Path, help="读取 LiDAR 桥生成的本机普通文件，仅查看")
    parser.add_argument(
        "--quality-engine",
        choices=("python", "onnx"),
        default="python",
        help="激光单帧诊断，仅观察",
    )
    args = parser.parse_args()
    ports = [p for p in (args.port, args.host_port, args.camera_port) if p]
    if len(set(ports)) != len(ports):
        parser.error("控制台、车端和视觉端口不能重复")
    context = nullcontext(Remote(args.host_port)) if args.host_port else open_host(args.db)
    with context as host:
        try:
            service = Station(
                host,
                camera_port=args.camera_port,
                lidar_file=args.lidar_file,
                quality_engine=args.quality_engine,
            )
        except ImportError:
            parser.error("ONNX 后端需要 numpy、onnx 与 onnxruntime，可先使用默认的 Python 后端")
        run(
            args.port,
            service,
            assets(),
            open_browser=args.open,
        )


if __name__ == "__main__":
    main()
