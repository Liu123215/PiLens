"""Single-writer simulated vehicle. The only actuator here is a mathematical pose."""

import math
import secrets
from collections import deque
from copy import deepcopy

from . import mission
from .history import Journal, summary, timestamp
from .mapping import OccupancyGrid
from .navigation import (
    BEAMS,
    HEIGHT,
    INFLATION,
    LANDMARKS,
    LAYOUTS,
    MAX_RANGE,
    RADIUS,
    SHELVES,
    TRACK,
    WIDTH,
    Pose,
    Site,
    angle,
    drive_rates,
    laser_scan,
    steering,
)

MANUAL_TTL = 0.45
TASK_TTL = 2.0
MAX_GAP = 0.5
CONTROL_DT = 0.04
DIRECTIONS = {
    "forward": (1, 0),
    "reverse": (-1, 0),
    "left": (0, 1.5),
    "right": (0, -1.5),
}
ACTIVE = ("running", "paused")


class Rover:
    def __init__(self, journal=None, now=0.0):
        self.journal = journal if journal is not None else Journal()
        self.site = Site()
        self.pose = Pose()
        self.now = now
        self.velocity = self.omega = self.odometer = 0.0
        self.locked = self.fault = False
        self.mode = "idle"
        self.reason = ""
        self.owner = None
        self.permit = secrets.token_hex(12)
        self.deadline = 0.0
        self.jog = (0, 0)
        self.events = deque(maxlen=80)
        self._reset_run()
        self.grid = OccupancyGrid()
        self._scan()
        self.log("车端主机在线，仿真底盘就绪")

    def _reset_run(self):
        self.key = None
        self.steps = []
        self.index = 0
        self.speed = mission.DEFAULT_SPEED
        self.trace = []
        self.results = []
        self.changes = []
        self.run_events = []
        self.elapsed = self.run_distance = 0.0
        self._reset_step()

    def _reset_step(self):
        self.waypoints = []
        self.goal_yaw = None
        self.followed = 0.0
        self.step_time = self.fraction = 0.0

    def log(self, message, level="info"):
        row = dict(at=timestamp(), text=message, level=level)
        self.events.appendleft(row)
        if self.mode in ACTIVE and len(self.run_events) < 200:
            self.run_events.append(dict(row, t=round(self.elapsed, 2)))

    def _record(self):
        return dict(
            format="pilens.rover.v1",
            layout=self.site.layout,
            steps=self.steps,
            speed=self.speed,
            done=self.index,
            distance=round(self.run_distance, 3),
            elapsed=round(self.elapsed, 3),
            trace=self.trace,
            scans=self.results,
            events=self.run_events,
            obstacles=self.site.extra,
            changes=self.changes,
        )

    def history(self):
        rows = self.journal.list()
        if self.mode in ACTIVE:
            for row in rows:
                if row["id"] == self.key:
                    row.update(summary(self._record()), status=self.mode)
        return rows

    def recorded_run(self, key):
        run = self.journal.get(key)
        if self.mode in ACTIVE and key == self.key:
            run.update(deepcopy(self._record()), status=self.mode)
        return run

    def _save(self, status=None):
        if self.key is not None:
            self.journal.update(self.key, self._record(), status or self.mode)

    def _brake(self):
        self.velocity = self.omega = 0.0

    def _release(self):
        self._brake()
        self.permit = secrets.token_hex(12)
        self.owner = None
        self.deadline = 0

    def _pause(self, reason):
        self._release()
        self._scan()
        if self.mode == "running":
            self._sample(force=True)
            self.mode = "paused"
            self.reason = reason
            self.log(reason, "warn")
            self._save()
        elif self.mode == "manual":
            self.mode = "idle"
            self.reason = reason
            self.log(reason)

    def _finish(self, mode, reason):
        self._release()
        self._scan()
        self.log(reason, "success" if mode == "completed" else "info")
        self.mode, self.reason = mode, reason
        self._sample(force=True)
        self._save(mode)

    def close(self):
        self._release()
        if self.mode in ACTIVE:
            self._finish("interrupted", "服务退出，任务已中断")
        self.journal.close()

    def _sample(self, force=False):
        if force or not self.trace or self.elapsed - self.trace[-1][0] >= 0.2:
            self.trace.append(
                [
                    round(self.elapsed, 3),
                    round(self.pose.x, 4),
                    round(self.pose.y, 4),
                    round(self.pose.yaw, 4),
                    round(self.velocity, 4),
                    round(self.omega, 4),
                    self.index,
                ]
            )
            if len(self.trace) > 4500:
                self.trace = self.trace[::2]

    def _scan(self):
        self.ranges = [] if self.fault else self.site.scan(self.pose)
        if len(self.ranges) != BEAMS or any(
            type(r) not in (int, float) or not 0 < r <= MAX_RANGE for r in self.ranges
        ):
            self.fault = True
            self.ranges = []
        else:
            self.grid.integrate(self.pose, self.ranges)
        self.last_scan = self.now

    def _check_ready(self):
        if self.locked:
            raise ValueError("急停已锁定，请先解除急停")
        if self.fault or len(self.ranges) != BEAMS:
            raise ValueError("LiDAR 离线，禁止运动")

    def _authorize(self, data):
        if data.get("permit") != self.permit:
            raise ValueError("车端状态已变化，请查看最新进度后重试")

    def _claim(self, client, mode):
        self._release()
        self.mode, self.owner, self.reason = mode, client, ""
        self.deadline = self.now + (MANUAL_TTL if mode == "manual" else TASK_TTL)

    def _obstacle(self, data):
        if self.mode == "manual":
            raise ValueError("请先松开手动控制")
        if data.get("clear") is True:
            site = Site(layout=self.site.layout)
        else:
            x = mission.number(data.get("x"), 0.5, WIDTH - 0.5)
            y = mission.number(data.get("y"), 0.5, HEIGHT - 0.5)
            if len(self.site.extra) >= 8:
                raise ValueError("最多放置 8 个临时障碍")
            if not self.site.free((x, y), 0.45):
                raise ValueError("障碍物不能覆盖已有货架或边界")
            box = tuple(round(n, 3) for n in (x - 0.4, y - 0.4, x + 0.4, y + 0.4))
            site = Site(self.site.extra + (box,), self.site.layout)
            if not site.free(self.pose.xy):
                raise ValueError("不能把障碍物放在车体附近")
        self.site = site
        # An idle or paused operator might still be looking at a confirmation
        # for the old route. Invalidate that confirmation on every map edit.
        if self.mode == "running":
            self._brake()
        else:
            self._release()
        self._scan()
        self.waypoints = []
        self.log("已清除临时障碍" if not site.extra else "已添加障碍，重新检查路径")
        if self.mode in ACTIVE:
            self._record_site()
            if self.mode == "paused":
                self._save()
        if self.mode == "running":
            try:
                mission.plan(site, self.pose.xy, self.steps[self.index :])
            except ValueError as exc:
                self._pause(str(exc))
            else:
                self.log("已重新规划剩余路线")

    def _record_site(self):
        if len(self.changes) < 500:
            self.changes.append(dict(t=round(self.elapsed, 3), boxes=self.site.extra))

    def command(self, data, client):
        """Commands are serialized with tick(). Never accept raw motor values."""
        action = data.get("action")
        if action == "estop":
            self.locked = True
            self._pause("急停，任务暂停")
            self.log("急停已锁定", "warn")
            return
        if action == "pause":
            self._pause("操作员暂停")
            return
        if action == "release":
            if self.mode == "manual" and self.owner == client:
                self._pause("已松开手动控制")
            elif self.mode not in ACTIVE and self.mode != "manual":
                # A release can arrive before a delayed press.
                self._release()
            return
        self._authorize(data)
        if action == "heartbeat":
            if self.owner != client or self.mode not in ("manual", "running"):
                raise ValueError("当前会话没有控制权")
            self.deadline = self.now + (MANUAL_TTL if self.mode == "manual" else TASK_TTL)
        elif action == "unlock":
            if self.fault:
                raise ValueError("请先恢复 LiDAR")
            if not self.locked:
                raise ValueError("当前未锁定")
            self.locked = False
            self._release()
            self.log("急停已解除，保持静止")
        elif action == "cancel":
            if self.mode not in ACTIVE:
                raise ValueError("没有进行中的任务")
            self._finish("cancelled", "已取消任务")
        elif action == "sensor":
            if type(data.get("online")) is not bool:
                raise ValueError("缺少传感器状态")
            self.fault = not data["online"]
            if self.fault:
                self._pause("LiDAR 信号丢失，已制动")
            self._scan()
            self.log(
                "LiDAR 信号丢失" if self.fault else "LiDAR 已恢复", "warn" if self.fault else "info"
            )
        elif action == "obstacle":
            self._obstacle(data)
        elif action == "reset":
            if self.mode in ACTIVE or self.mode == "manual":
                raise ValueError("请先结束任务和手动控制")
            self._check_ready()
            layout = data.get("layout", self.site.layout)
            if not isinstance(layout, str) or layout not in LAYOUTS:
                raise ValueError("未知场地")
            self._release()
            self.pose, self.site = Pose(), Site(layout=layout)
            self.grid = OccupancyGrid()
            self._reset_run()
            self.mode, self.reason = "idle", ""
            self.odometer = 0.0
            self._scan()
            self.log(LAYOUTS[layout]["name"] + "已复位")
        elif action in ("start", "manual", "resume"):
            self._check_ready()
            if action == "resume":
                if self.mode != "paused":
                    raise ValueError("没有暂停的任务")
                mission.plan(self.site, self.pose.xy, self.steps[self.index :])
                self.waypoints = []
                if self.step_time >= 360:
                    self.step_time = 0
                self._claim(client, "running")
                self.log("任务继续")
                self._save()
                return
            if self.mode in ACTIVE or self.mode == "manual":
                raise ValueError("已有任务或手动控制正在占用底盘")
            speed = mission.number(data.get("speed", mission.DEFAULT_SPEED), 0.1, 0.9)
            if action == "manual":
                direction = data.get("direction")
                if not isinstance(direction, str) or direction not in DIRECTIONS:
                    raise ValueError("方向无效")
                self._reset_run()
                v, w = DIRECTIONS[direction]
                self.jog = (v * min(speed, 0.5), w)
                self._claim(client, "manual")
                self.log("手动接管")
            else:
                steps = mission.validate(data.get("steps"), self.site)
                mission.plan(self.site, self.pose.xy, steps)
                self._reset_run()
                self.steps, self.speed = steps, speed
                self._sample()
                self._record_site()
                self.key = self.journal.begin(self._record())
                self._claim(client, "running")
                self.log(f"任务 #{self.key} 启动，共 {len(steps)} 步")
        else:
            raise ValueError("未知控制指令")

    def _move(self, v, w, dt):
        # Rate limits apply to normal control. A safety stop is immediate in simulation.
        v, w = drive_rates(self.velocity, self.omega, v, w, dt)
        new = self.pose.integrate(v, w, dt)
        if v:
            center = 0 if v > 0 else BEAMS // 2
            front = min(self.ranges[(center + i) % BEAMS] for i in range(-12, 13))
            pad = INFLATION if self.mode == "manual" else RADIUS + 0.06
            if front < RADIUS + 0.03 + abs(v) * 0.10 or not self.site.clear(
                self.pose.xy, new.xy, pad
            ):
                self._pause("障碍或边界过近，已制动")
                return
        self.velocity, self.omega, self.pose = v, w, new
        self.odometer += abs(v * dt)
        if self.mode == "running":
            self.run_distance += abs(v * dt)
            self.followed += abs(v * dt)

    def _execute(self, dt):
        step = self.steps[self.index]
        op = step["op"]
        self.step_time += dt
        self.elapsed += dt
        if self.step_time > 360:
            self._pause("单步运行超时，请检查路线")
            return
        if op == "goto":
            if not self.waypoints:
                self.waypoints = self.site.route(self.pose.xy, mission.target(step))[1:]
            while self.waypoints and math.dist(self.pose.xy, self.waypoints[0]) <= 0.025:
                self.waypoints.pop(0)
                self._brake()
            if self.waypoints:
                remaining = mission.length([self.pose.xy] + self.waypoints)
                self.fraction = max(self.fraction, self.followed / (self.followed + remaining))
                self._move(*steering(self.pose, self.waypoints[0], self.speed), dt)
                return
        elif op == "turn":
            delta = math.radians(step["degrees"])
            if self.goal_yaw is None:
                self.goal_yaw = self.pose.yaw + delta
            error = angle(self.goal_yaw - self.pose.yaw)
            if abs(abs(error) - math.pi) < 1e-7:
                error = delta
            if abs(error) > 0.008:
                self.fraction = max(self.fraction, 1 - abs(error / delta))
                self._move(0, max(-1.5, min(1.5, error * 4)), dt)
                return
        else:
            duration = step.get("seconds", 1.0)
            self.fraction = min(self.step_time / duration, 1.0)
            if self.fraction < 1:
                return
            if op == "scan":
                self._scan()
                if self.fault:
                    self._pause("扫描无效，已制动")
                    return
                self.results.append(
                    laser_scan(
                        self.ranges,
                        pose=self.pose.json(),
                        step=self.index + 1,
                        t=round(self.elapsed, 2),
                    )
                )
        self._brake()
        self.index += 1
        self.log(f"完成 {self.index} · {mission.title(step)}", "success")
        self._reset_step()
        if self.index == len(self.steps):
            self._finish("completed", "全部步骤已完成")
        else:
            self._save()

    def tick(self, now):
        if now <= self.now:
            return
        dt = now - self.now
        self.now = now
        if self.mode not in ("manual", "running"):
            return
        if now >= self.deadline or dt > MAX_GAP:
            self._pause("控制心跳超时，已制动")
            return
        if self.locked or self.fault:
            self._pause("运动联锁，已制动")
            return
        while dt > 1e-9 and self.mode in ("manual", "running"):
            part = min(CONTROL_DT, dt)
            if self.now - dt + part - self.last_scan >= 0.10:
                self._scan()
                self.last_scan = self.now - dt + part
                if self.fault:
                    self._pause("扫描无效，已制动")
                    return
            if self.mode == "manual":
                self._move(*self.jog, part)
            else:
                try:
                    self._execute(part)
                except ValueError as exc:
                    self._pause(str(exc))
                if self.mode == "running":
                    self._sample()
            dt -= part

    def state(self, client):
        progress = (self.index + self.fraction) / len(self.steps) if self.steps else 0
        differential = self.omega * TRACK / 2
        return dict(
            simulation=True,
            layout=self.site.layout,
            permit=self.permit,
            owned=self.owner == client,
            mode=self.mode,
            locked=self.locked,
            fault=self.fault,
            reason=self.reason,
            grid=self.grid.summary(),
            pose=self.pose.json(),
            v=round(self.velocity, 4),
            w=round(self.omega, 4),
            wheels=[round(self.velocity - differential, 4), round(self.velocity + differential, 4)],
            odometer=round(self.odometer, 3),
            ranges=self.ranges,
            extra=self.site.extra,
            events=list(self.events),
            task=dict(
                id=self.key,
                steps=self.steps,
                speed=self.speed,
                done=self.index,
                step_progress=round(self.fraction, 5),
                step_elapsed=round(self.step_time, 2),
                progress=round(progress, 5),
                elapsed=round(self.elapsed, 2),
                distance=round(self.run_distance, 3),
                waypoints=list(self.waypoints),
                scans=len(self.results),
                trail=[p[1:3] for p in self.trace[-250:]],
            ),
        )

    @staticmethod
    def config():
        return dict(
            width=WIDTH,
            height=HEIGHT,
            landmarks=LANDMARKS,
            boxes=SHELVES,
            layouts=LAYOUTS,
            beams=BEAMS,
            maxRange=MAX_RANGE,
            radius=RADIUS,
            track=TRACK,
            presets=mission.presets(),
            maxSteps=mission.MAX_STEPS,
            defaultSpeed=mission.DEFAULT_SPEED,
            manualTTL=MANUAL_TTL,
            taskTTL=TASK_TTL,
        )
