"""Small, bounded 2-D test site. World X east, Y north, yaw CCW in radians."""

from dataclasses import asdict, dataclass
from functools import lru_cache
from heapq import heappop, heappush
from math import atan2, cos, dist, hypot, isfinite, pi, sin

Point = tuple[float, float]
Box = tuple[float, float, float, float]  # west, south, east, north
WIDTH, HEIGHT = 14, 9
GRID = 0.25
RADIUS = 0.24
MARGIN = 0.18
INFLATION = RADIUS + MARGIN
TRACK = 0.38
BEAMS = 180
MAX_RANGE = 8.0
LANDMARKS = {
    "H": (1.5, 1.5),
    "A": (2.0, 7.0),
    "B": (7.0, 7.5),
    "C": (12.0, 6.5),
    "D": (11.5, 1.5),
}
SHELVES = (
    (3.25, 5.00, 5.25, 7.50),
    (3.25, 1.75, 5.25, 3.50),
    (6.75, 3.00, 8.25, 6.00),
    (9.75, 5.50, 10.75, 7.50),
    (9.75, 1.50, 10.50, 3.75),
)


LAYOUTS = {
    "warehouse": {"name": "仓储区", "boxes": SHELVES},
    "slalom": {
        "name": "交错通道",
        "boxes": (
            (3.25, 0.00, 4.00, 5.50),
            (6.00, 3.50, 6.50, 9.00),
            (8.75, 0.00, 9.25, 5.50),
            (10.5, 5.5, 11.0, 9.00),
        ),
    },
    "yard": {"name": "开阔场", "boxes": ()},
}


def angle(value: float) -> float:
    return (value + pi) % (2 * pi) - pi


@dataclass
class Pose:
    x: float = LANDMARKS["H"][0]
    y: float = LANDMARKS["H"][1]
    yaw: float = pi / 2

    @property
    def xy(self) -> Point:
        return (self.x, self.y)

    def integrate(self, v: float, w: float, dt: float) -> "Pose":
        # Exact differential-drive arc, with a stable straight-line limit.
        half = w * dt / 2
        ds = v * dt * (sin(half) / half if half else 1)
        return Pose(
            self.x + ds * cos(self.yaw + half),
            self.y + ds * sin(self.yaw + half),
            angle(self.yaw + 2 * half),
        )

    def json(self):
        return {k: round(v, 5) for k, v in asdict(self).items()}


def entry(origin: Point, direction: Point, box: Box, limit: float, pad=0.0):
    """First contact along a ray/segment. Parallel rays can miss a slab entirely."""
    near, far = 0.0, limit
    for axis in (0, 1):
        low, high = box[axis] - pad, box[axis + 2] + pad
        value, delta = origin[axis], direction[axis]
        if abs(delta) < 1e-12:
            if not low <= value <= high:
                return None
            continue
        t0, t1 = (low - value) / delta, (high - value) / delta
        if t0 > t1:
            t0, t1 = t1, t0
        near, far = max(near, t0), min(far, t1)
        if near > far:
            return None
    return near


@dataclass(frozen=True)
class Site:
    extra: tuple[Box, ...] = ()
    layout: str = "warehouse"

    @property
    def boxes(self):
        return LAYOUTS[self.layout]["boxes"] + self.extra

    def free(self, p: Point, pad=INFLATION):
        x, y = p
        return (
            pad < x < WIDTH - pad
            and pad < y < HEIGHT - pad
            and not any(
                a - pad <= x <= c + pad and b - pad <= y <= d + pad for a, b, c, d in self.boxes
            )
        )

    def clear(self, p: Point, q: Point, pad=INFLATION):
        delta = (q[0] - p[0], q[1] - p[1])
        return (
            self.free(p, pad)
            and self.free(q, pad)
            and all(entry(p, delta, box, 1, pad) is None for box in self.boxes)
        )

    def scan(self, pose: Pose) -> list[float]:
        result = []
        bounds = (
            (0, 0, 0, HEIGHT),
            (WIDTH, 0, WIDTH, HEIGHT),
            (0, 0, WIDTH, 0),
            (0, HEIGHT, WIDTH, HEIGHT),
        )
        boxes = self.boxes + bounds
        for i in range(BEAMS):
            heading = pose.yaw + i * (2 * pi / BEAMS)
            direction = (cos(heading), sin(heading))
            length = MAX_RANGE
            for box in boxes:
                hit = entry(pose.xy, direction, box, length)
                if hit is not None:
                    length = hit
            result.append(round(length, 4))
        return result

    def route(self, start: Point, goal: Point) -> list[Point]:
        """A* on an inflated map. Attach off-grid endpoints by visibility."""
        if not self.free(start) or not self.free(goal):
            raise ValueError("目标或起点太靠近障碍物和边界，请重新选点")
        if self.clear(start, goal):
            return [start, goal]
        todo, costs, parent = [], {}, {}
        x, y = (round(c / GRID) * GRID for c in start)
        for dx in (-GRID, 0, GRID):
            for dy in (-GRID, 0, GRID):
                p = (x + dx, y + dy)
                if self.clear(start, p):
                    costs[p] = dist(start, p)
                    parent[p] = None
                    heappush(todo, (costs[p] + dist(p, goal), costs[p], p))
        while todo:
            _, cost, p = heappop(todo)
            if cost > costs[p]:
                continue
            if self.clear(p, goal):
                path = [goal]
                while p is not None:
                    path.append(p)
                    p = parent[p]
                path.append(start)
                # Pull straight segments taut without crossing inflated corners.
                out = [path.pop()]
                while path:
                    idx = next(i for i, q in enumerate(path) if self.clear(out[-1], q))
                    out.append(path[idx])
                    del path[idx:]
                return out
            for q, step in _neighbors(self, p):
                candidate = cost + step
                if candidate < costs.get(q, float("inf")):
                    costs[q], parent[q] = candidate, p
                    heappush(todo, (candidate + dist(q, goal), candidate, q))
        raise ValueError("没有可通行的路线，请移除临时障碍或修改任务")


@lru_cache(maxsize=8192)
def _neighbors(site: Site, p: Point):
    result = []
    for dx in (-GRID, 0, GRID):
        for dy in (-GRID, 0, GRID):
            q = p[0] + dx, p[1] + dy
            if (dx or dy) and site.clear(p, q):
                result.append((q, hypot(dx, dy)))
    return tuple(result)


def approach(value, goal, delta):
    return max(value - delta, min(value + delta, goal))


def drive_rates(current_v, current_w, v, w, dt):
    return approach(current_v, v, dt * 1.6), approach(current_w, w, dt * 5)


def steering(pose: Pose, target: Point, speed: float) -> tuple[float, float]:
    dx, dy = target[0] - pose.x, target[1] - pose.y
    error = angle(atan2(dy, dx) - pose.yaw)
    # Pivot at bends before accelerating. Slow down near each corner.
    w = max(-1.8, min(1.8, error * 5))
    v = 0 if abs(error) > 0.08 else min(speed, hypot(dx, dy) * 4)
    return v, w


def laser_scan(ranges: list[float], **extra) -> dict:
    return dict(
        angle_min=0.0,
        angle_increment=2 * pi / BEAMS,
        range_min=0.02,
        range_max=MAX_RANGE,
        ranges=ranges,
        **extra,
    )


def decode_scan(data: dict) -> dict:
    """Read-only ROS LaserScan JSON subset. No map or control authority."""
    if not isinstance(data, dict):
        raise ValueError("需要 LaserScan 对象")
    fields = ("angle_min", "angle_increment", "range_min", "range_max")
    values = [data.get(key) for key in fields]
    ranges = data.get("ranges")
    if not isinstance(ranges, list) or not 2 <= len(ranges) <= 4096:
        raise ValueError("每帧需要 2 到 4096 个测距值")
    if not all(
        type(x) in (float, int) and abs(x) <= 10000 and isfinite(x)
        for x in values + [r for r in ranges if r is not None]
    ):
        raise ValueError("请用有限数值表示角度和距离，无回波用 null")
    start, inc, low, high = values
    if not (
        abs(start) <= 2 * pi
        and 0 < abs(inc) * (len(ranges) - 1) <= 2 * pi + 1e-5
        and 0 <= low < high <= 500
    ):
        raise ValueError("请检查角度跨度（弧度）和量程（米）")
    if not any(r is not None and low <= r <= high for r in ranges):
        raise ValueError("没有有效回波")
    return {
        **dict(zip(fields, values, strict=True)),
        "ranges": [r if r is not None and low <= r <= high else None for r in ranges],
    }
