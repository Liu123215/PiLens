import argparse
import json
import math
import time

from .core import Controller
from .vision import detect


class Simulator:
    """Straight corridor with a stationary wall and ideal braking."""

    def __init__(self, distance):
        self.distance = distance
        self.velocity = 0
        self.last = time.monotonic()

    def read(self):
        now = time.monotonic()
        self.distance = max(0, self.distance - self.velocity * (now - self.last))
        self.last = now
        return self.distance

    def write(self, left, right):
        self.read()
        self.velocity = (left + right) / 2


def main():
    parser = argparse.ArgumentParser(description="PiLens 机器人仿真与视觉检查")
    parser.add_argument("--vision", action="store_true", help="仅请求一次本地 PiLens 检测")
    parser.add_argument("--distance", type=float, default=0.5, help="初始距离（米）")
    parser.add_argument("--speed", type=float, default=0.15, help="前进速度（米/秒）")
    args = parser.parse_args()
    if args.vision:
        print(json.dumps(detect(), ensure_ascii=False))
        return
    if any(not math.isfinite(x) or x < 0 for x in (args.distance, args.speed)):
        parser.error("距离与速度须为非负有限数")
    sim = Simulator(args.distance)
    controller = Controller(sim)
    controller.run(
        sim,
        args.speed,
        50,
        report=lambda state: print(
            f"{state:8} distance={sim.distance:.3f} m speed={sim.velocity:.2f} m/s"
        ),
    )
    print(f"locked   speed={sim.velocity:.2f} m/s")


if __name__ == "__main__":
    main()
