"""Standalone vehicle process, or embedded host for a one-command demo."""

import argparse
import logging
import os
import threading
import time
import webbrowser
from contextlib import contextmanager, suppress
from pathlib import Path

from . import mission
from .diagnostics import runtime
from .history import Journal
from .rover import Rover
from .transport import Server, Unavailable, client_id, port

ROOT = Path(__file__).resolve().parents[1]
# In a .pyz, the parent of robot/ is the archive file itself.
DEFAULT_DB = (ROOT.parent if ROOT.is_file() else ROOT) / ".runtime" / "missions.sqlite3"
ENDPOINTS = {
    "/api/state",
    "/api/command",
    "/api/plan",
    "/api/history",
    "/api/run",
    "/api/config",
    "/api/grid",
    "/api/survey",
}


class Host:
    def __init__(self, journal, clock=time.monotonic):
        self.clock = clock
        self.rover = Rover(journal, self.clock())
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.broken = False
        self.worker = threading.Thread(target=self._loop, daemon=True, name="rover-control")

    def _loop(self):
        while not self.stop.wait(0.025):
            with self.lock:
                try:
                    self.rover.tick(self.clock())
                except Exception:
                    self._fail()
                    return

    def _fail(self):
        self.broken = True
        self.rover.locked = True
        self.rover._release()
        logging.exception("车端内部故障，仿真已锁定")

    def call(self, path, data):
        if path not in ENDPOINTS:
            raise LookupError
        client = client_id(data)
        with self.lock:
            if self.broken or self.stop.is_set():
                raise Unavailable("车端已锁定，请检查日志并重新启动")
            try:
                r = self.rover
                r.tick(self.clock())
                if path == "/api/grid":
                    return r.grid.export()
                if path == "/api/config":
                    return dict(r.config(), roverRuntime=runtime())
                if path == "/api/command":
                    if data.get("action") == "heartbeat" and r.mode not in ("manual", "running"):
                        # Finishing a task can race its last renewal. Never revive the lease.
                        return {"ok": False, "mode": r.mode}
                    r.command(data, client)
                    if data.get("action") == "heartbeat":
                        return {"ok": True}
                if path in ("/api/state", "/api/command"):
                    return r.state(client)
                if path in ("/api/survey", "/api/plan"):
                    # Sites are immutable. Snapshot the start, then release the control lock
                    # before a long search so that braking and heartbeats can still proceed.
                    site, start, yaw = r.site, r.pose.xy, r.pose.yaw
                if path == "/api/history":
                    return {"runs": r.history()}
                if path == "/api/run":
                    key = data.get("id")
                    if type(key) is not int or not 0 < key < 2**63:
                        raise ValueError("任务编号有误")
                    return r.recorded_run(key)
            except ValueError:
                raise
            except Exception:
                self._fail()
                raise Unavailable("车端故障，仿真已锁定") from None

        speed = mission.number(data.get("speed", mission.DEFAULT_SPEED), 0.1, 0.9)
        if path == "/api/survey":
            return mission.survey(
                site, start, yaw=yaw, speed=speed, metric=data.get("metric", "distance")
            )
        return mission.plan(
            site, start, mission.validate(data.get("steps"), site), yaw=yaw, speed=speed
        )

    def __enter__(self):
        self.worker.start()
        return self

    def __exit__(self, *args):
        self.stop.set()
        self.worker.join()
        with self.lock:
            self.rover.close()


@contextmanager
def open_host(path):
    if str(path) == ":memory:":
        with Host(Journal()) as host:
            yield host
        return
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    # A second process must not mark the first owner's live mission interrupted.
    with open(str(path) + ".lock", "a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit("任务库已有主机使用，请用 --db 指定另一个路径") from None
        with Host(Journal(path)) as host:
            yield host


def run(port_number, service, files=None, open_browser=False):
    try:
        server = Server(port_number, service, files)
    except OSError as exc:
        raise SystemExit(
            f"无法监听本机端口 {port_number}，请检查是否已启动或用 --port 另选端口（{exc}）"
        ) from None
    with server:
        label = "母机控制台" if files else "车端主机 API"
        print(f"PiLens {label} · 仅仿真 · http://127.0.0.1:{server.server_port}", flush=True)
        if open_browser:
            url = f"http://127.0.0.1:{server.server_port}/"
            threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
        with suppress(KeyboardInterrupt):
            server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description="PiLens 独立车端（仅仿真）")
    parser.add_argument("--port", default=8791, type=port)
    parser.add_argument("--db", default=DEFAULT_DB)
    args = parser.parse_args()
    with open_host(args.db) as host:
        run(args.port, host)


if __name__ == "__main__":
    main()
