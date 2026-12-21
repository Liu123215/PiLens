"""Closed action vocabulary shared by users, AI proposals, and the rover."""

from itertools import pairwise, permutations
from math import atan2, dist, isfinite, radians

from .navigation import LANDMARKS, Site, angle, drive_rates

MAX_STEPS = 24
DEFAULT_SPEED = 0.65
PATROLS = {
    "环场巡检": ["A", "scan", "B", "C", "scan", "D", "H"],
    "近场扫描": ["A", "scan", "H"],
    "东侧巡检": ["D", "scan", "C", "scan", "H"],
    "原地自检": ["scan", "wait", "turn", "scan"],
}


def named(action):
    if action in LANDMARKS:
        return dict(op="goto", target=action)
    if action == "wait":
        return dict(op="wait", seconds=2)
    if action == "turn":
        return dict(op="turn", degrees=90)
    if action == "scan":
        return dict(op="scan")
    raise ValueError("未知动作")


def number(value, low, high):
    if type(value) not in (int, float) or not low <= value <= high or not isfinite(value):
        raise ValueError(f"参数须为 {low} 到 {high} 之间的数")
    return value


def normalize(step, site=None):
    if not isinstance(step, dict):
        raise ValueError("步骤需要是 JSON 对象")
    op = step.get("op")
    if op == "goto":
        if set(step) == {"op", "target"}:
            name = step["target"]
            if isinstance(name, str) and name in LANDMARKS:
                return named(name)
        if set(step) == {"op", "x", "y"}:
            x, y = (round(number(step[k], 0, 100), 3) for k in ("x", "y"))
            if not (site or Site()).free((x, y)):
                raise ValueError("选点太靠近货架或边界")
            return dict(op=op, x=x, y=y)
    if op == "scan" and len(step) == 1:
        return named("scan")
    if op == "wait" and set(step) == {"op", "seconds"}:
        return dict(op=op, seconds=number(step["seconds"], 0.5, 30))
    if op == "turn" and set(step) == {"op", "degrees"}:
        degrees = number(step["degrees"], -180, 180)
        if abs(degrees) >= 1:
            return dict(op=op, degrees=degrees)
    raise ValueError("不支持的动作、目标或参数")


def validate(steps, site=None):
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        raise ValueError(f"每个任务需要 1 到 {MAX_STEPS} 步")
    return [normalize(item, site) for item in steps]


def target(step):
    return LANDMARKS[step["target"]] if "target" in step else (step["x"], step["y"])


def title(step):
    if step["op"] == "goto":
        label = step.get("target")
        if label == "H":
            return "返回基站"
        return f"前往 {label} 点" if label else f"前往 ({step['x']}, {step['y']})"
    if step["op"] == "wait":
        return f"等待 {step['seconds']} 秒"
    if step["op"] == "turn":
        return f"转向 {step['degrees']}°"
    return "激光扫描"


def length(route):
    return sum(dist(a, b) for a, b in pairwise(route))


def transit_time(distance, delta, speed, *, pivot=False):
    """Approximate one leg with scalar motion. No sensor calls, live commands or clock."""
    remaining = distance
    error = abs(angle(delta))
    v = w = seconds = 0.0
    dt = 0.04
    while error > (0.008 if pivot else 0.08) or remaining > 0.025:
        goal_w = min(1.5, error * 4) if pivot else min(1.8, error * 5)
        goal_v = min(speed, remaining * 4) if error <= 0.08 and not pivot else 0
        v, w = drive_rates(v, w, goal_v, goal_w, dt)
        remaining = max(0, remaining - v * dt)
        error = max(0, error - w * dt)
        seconds += dt
        # Skip the constant-speed middle of long legs.
        if v == speed and remaining > 0.5:
            seconds += (remaining - 0.5) / speed
            remaining = 0.5
            error = w = 0
    return seconds


def plan(site, start, steps, *, yaw=None, speed=DEFAULT_SPEED, _legs=None):
    """When the operator requests a preview, estimate duration using the planned bends."""
    speed = number(speed, 0.1, 0.9)
    route = [start]
    times = []
    for step in steps:
        op = step["op"]
        t = 0.0
        if op == "goto":
            key = (route[-1], target(step))
            if _legs is None:
                leg = site.route(*key)
            else:
                # Local to one survey and one immutable site. Up to 20 directed legs.
                if key not in _legs:
                    _legs[key] = site.route(*key)
                leg = _legs[key]
            route.extend(leg[1:])
            if yaw is not None:
                for a, b in pairwise(leg):
                    if dist(a, b) <= 0.025:
                        continue
                    heading = atan2(b[1] - a[1], b[0] - a[0])
                    t += transit_time(dist(a, b), heading - yaw, speed)
                    yaw = heading
                t += 0.03
        elif op == "turn" and yaw is not None:
            delta = radians(step["degrees"])
            t = transit_time(0, delta, speed, pivot=True)
            yaw += delta
        elif op in ("scan", "wait"):
            t = step.get("seconds", 1)
        times.append(round(t, 2))
    result = dict(route=route, distance=round(length(route), 3), steps=steps)
    if yaw is not None:
        result.update(eta=round(sum(times), 2), durations=times, speed=speed)
    return result


def presets():
    return {name: [named(item) for item in items] for name, items in PATROLS.items()}


def survey_steps(order):
    return [named(op) for name in order for op in (name, "scan")] + [named("H")]


def survey(site, start, *, metric="distance", yaw=None, speed=DEFAULT_SPEED):
    """Compare all 24 orders in this fixed world. No motor commands or live control lock."""
    speed = number(speed, 0.1, 0.9)
    if metric not in ("distance", "eta") or (metric == "eta" and yaw is None):
        raise ValueError("请按行驶距离或预计用时规划")
    costs, legs = {}, {}

    def cost(order):
        p = start
        distance = 0
        for name in (*order, "H"):
            q = LANDMARKS[name]
            if (p, q) not in costs:
                if (p, q) not in legs:
                    legs[p, q] = site.route(p, q)
                costs[p, q] = length(legs[p, q])
            distance += costs[p, q]
            p = q
        return distance

    def priority(order):
        if metric == "distance":
            return cost(order)
        route = plan(site, start, survey_steps(order), yaw=yaw, speed=speed, _legs=legs)
        return route["eta"], cost(order)

    winner = min(permutations("ABCD"), key=priority)
    steps = survey_steps(winner)
    route = plan(site, start, steps, yaw=yaw, speed=speed, _legs=legs)
    return dict(
        steps=steps,
        distance=round(cost(winner), 2),
        order=list(winner),
        metric=metric,
        eta=route.get("eta"),
        speed=speed,
    )
