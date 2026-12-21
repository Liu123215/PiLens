"""Differential drive control. Distances in metres, time in seconds."""

import math
import threading
import time
from typing import Protocol


class Drive(Protocol):
    def write(self, left: float, right: float) -> None:
        """Set wheel speeds in m/s. Hardware must independently expire commands."""
        ...


class RangeSensor(Protocol):
    def read(self) -> float:
        """Return frontal clearance in metres."""
        ...


class Controller:
    def __init__(
        self, drive: Drive, *, clock=time.monotonic, timeout=0.5, limit=0.2, clearance=0.3
    ):
        if not all(math.isfinite(v) and v > 0 for v in (timeout, limit, clearance)):
            raise ValueError("invalid controller limits")
        self.drive, self.clock = drive, clock
        self.timeout, self.limit, self.clearance = timeout, limit, clearance
        self.lock = threading.Lock()
        self.deadline = None
        self.latched = True
        self.generation = 0
        self.arm()

    def _stop(self):
        self.deadline = None
        try:
            self.drive.write(0, 0)
        except BaseException:
            self.latched = True
            raise

    def arm(self):
        with self.lock:
            self._stop()
            self.generation += 1
            self.latched = False

    def emergency_stop(self):
        with self.lock:
            self.latched = True
            self._stop()

    def check(self):
        with self.lock:
            if self.deadline is not None and self.clock() >= self.deadline:
                self._stop()

    def step(self, sensor: RangeSensor, speed: float) -> str:
        # Do not hold the motor lock across potentially slow sensor I/O.
        with self.lock:
            if self.latched:
                return "locked"
            generation = self.generation
        started = self.clock()
        try:
            distance = sensor.read()
            if any(
                type(v) not in (int, float) or not math.isfinite(v) or v < 0
                for v in (speed, distance)
            ):
                raise ValueError("invalid speed or distance")
            with self.lock:
                if self.latched or generation != self.generation:
                    return "locked"
                if self.clock() - started >= self.timeout:
                    self._stop()
                    return "stale"
                velocity = min(speed, self.limit)
                if distance <= self.clearance + velocity * self.timeout or speed == 0:
                    self._stop()
                    return "stopped"
                self.deadline = started + self.timeout
                self.drive.write(velocity, velocity)
                return "moving"
        except BaseException:
            self.emergency_stop()
            raise

    def run(self, sensor, speed, ticks, period=0.1, report=print):
        done = threading.Event()

        def watchdog():
            while not done.wait(min(0.05, self.timeout / 4)):
                self.check()

        worker = threading.Thread(target=watchdog, daemon=True)
        worker.start()
        try:
            for _ in range(ticks):
                state = self.step(sensor, speed)
                report(state)
                if state != "moving":
                    break
                time.sleep(period)
        finally:
            done.set()
            self.emergency_stop()
            worker.join()
