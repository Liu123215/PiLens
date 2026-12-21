"""Repeatable full-sensor simulation study. No wall-clock delays, model or hardware."""

import argparse
import csv
import math
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from robot import mission
from robot.navigation import HEIGHT, LANDMARKS, LAYOUTS, RADIUS, WIDTH
from robot.rover import Rover


def clearance(site, point):
    x, y = point
    distances = [x, y, WIDTH - x, HEIGHT - y]
    for west, south, east, north in site.boxes:
        distances.append(math.hypot(max(0, west - x, x - east), max(0, south - y, y - north)))
    return min(distances) - RADIUS


def trial(options):
    name, speed, seed, metric = options
    rng = random.Random(seed)
    r = Rover()

    def do(action, **args):
        r.command(dict(action=action, permit=r.permit, **args), "study-01")

    try:
        do("reset", layout=name)
        plan = mission.survey(r.site, r.pose.xy, yaw=r.pose.yaw, speed=speed, metric=metric)
        preview = mission.plan(r.site, r.pose.xy, plan["steps"], yaw=r.pose.yaw, speed=speed)
        do("start", steps=plan["steps"], speed=speed)
        minimum = clearance(r.site, r.pose.xy)
        errors = []
        last = 0
        while r.mode == "running":
            if r.now + 0.5 > r.deadline:
                do("heartbeat")
            r.tick(r.now + rng.uniform(0.025, 0.145))
            minimum = min(minimum, clearance(r.site, r.pose.xy))
            if not r.site.free(r.pose.xy, pad=0.30):
                raise AssertionError((options, "clearance", r.pose.xy))
            if r.index != last:
                for step in plan["steps"][last : r.index]:
                    if step["op"] == "goto":
                        errors.append(math.dist(r.pose.xy, mission.target(step)))
                last = r.index
            if r.elapsed > 1200:
                raise AssertionError((options, "overrun"))
        if (
            r.mode != "completed"
            or r.index != 9
            or len(r.results) != 4
            or len(errors) != 5
            or math.dist(r.pose.xy, LANDMARKS["H"]) > 0.026
            or r.velocity
            or r.omega
        ):
            raise AssertionError((options, r.mode, r.reason, r.index, len(r.results)))
        grid = r.grid.summary()
        return dict(
            layout=name,
            metric=metric,
            speed_m_s=speed,
            seed=seed,
            visit_order="".join(plan["order"]) + "H",
            status=r.mode,
            steps=r.index,
            scans=len(r.results),
            frames=grid["frames"],
            planned_m=preview["distance"],
            distance_m=round(r.run_distance, 4),
            eta_s=preview["eta"],
            elapsed_s=round(r.elapsed, 3),
            abs_eta_error_pct=round(abs(preview["eta"] - r.elapsed) / r.elapsed * 100, 3),
            min_edge_gap_m=round(minimum, 4),
            max_goal_error_m=round(max(errors), 4),
            final_offset_m=round(errors[-1], 4),
            known_pct=grid["coverage"],
        )
    finally:
        r.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Optional raw CSV output path.")
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=1)
    parser.add_argument("--repeats", type=int, choices=range(1, 11), default=5)
    parser.add_argument("--metric", choices=["distance", "eta"], default="distance")
    parser.add_argument(
        "--speed", type=float, choices=[0.1, 0.65, 0.9], help="Omit to test all three speeds."
    )
    args = parser.parse_args()
    speeds = [args.speed] if args.speed else [0.1, 0.65, 0.9]
    cases = list(product(LAYOUTS, speeds, range(202612, 202612 + args.repeats), [args.metric]))
    rows = []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for row in pool.map(trial, cases):
            rows.append(row)
            print(
                row["layout"],
                row["speed_m_s"],
                row["seed"],
                row["elapsed_s"],
                row["known_pct"],
                flush=True,
            )
    if args.output:
        args.output.parent.mkdir(exist_ok=True, parents=True)
        with args.output.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    print("PASS", len(rows), "nine-step missions, four scans and stationary return to base")


if __name__ == "__main__":
    main()
