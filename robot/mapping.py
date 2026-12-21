"""Occupancy evidence from simulated LaserScan + known pose. No access to site boxes."""

import base64
import io
import math
import zipfile

from .navigation import HEIGHT, MAX_RANGE, WIDTH

CELLS_PER_M = 10
RESOLUTION = 1 / CELLS_PER_M
COLS = WIDTH * CELLS_PER_M + 2
ROWS = HEIGHT * CELLS_PER_M + 2
ORIGIN = [-RESOLUTION, -RESOLUTION, 0.0]


def cell(x, y):
    # Border cells keep returns from the outer wall in the grid.
    return (
        min(COLS - 1, max(0, math.floor(x * CELLS_PER_M) + 1)),
        min(ROWS - 1, max(0, math.floor(y * CELLS_PER_M) + 1)),
    )


def ray(start, end):
    """Bresenham, excluding the last cell, which may contain a hit."""
    x, y = start
    a, b = end
    dx, dy = abs(a - x), -abs(b - y)
    sx, sy = (1 if x < a else -1), (1 if y < b else -1)
    err = dx + dy
    while x != a or y != b:
        yield y * COLS + x
        twice = err * 2
        if twice >= dy:
            err += dy
            x += sx
        if twice <= dx:
            err += dx
            y += sy


class OccupancyGrid:
    def __init__(self):
        self.scores = [0] * (COLS * ROWS)
        self.observed = 0
        self.frames = 0

    def integrate(self, pose, ranges):
        start = cell(pose.x, pose.y)
        free, occupied = set(), set()
        for i, distance in enumerate(ranges):
            theta = pose.yaw + math.tau * i / len(ranges)
            end = cell(pose.x + distance * math.cos(theta), pose.y + distance * math.sin(theta))
            free.update(ray(start, end))
            idx = end[1] * COLS + end[0]
            if distance < MAX_RANGE:
                occupied.add(idx)
            else:
                free.add(idx)
        # Assign at most one vote per cell per scan. Hits win over crossing rays.
        for cells, vote in ((free - occupied, -1), (occupied, 3)):
            for i in cells:
                previous = self.scores[i]
                updated = max(-6, min(6, previous + vote))
                self.scores[i] = updated
                self.observed += int(previous == 0) - int(updated == 0)
        self.frames += 1

    def summary(self):
        return dict(
            frames=self.frames,
            resolution=RESOLUTION,
            coverage=round(self.observed / len(self.scores) * 100, 1),
        )

    def export(self):
        return dict(
            width=COLS,
            height=ROWS,
            origin=ORIGIN,
            data=[100 if v > 0 else 0 if v < 0 else -1 for v in self.scores],
            **self.summary(),
        )


def archive(grid):
    """ROS map_server trinary PGM, top row first, plus matching metadata."""
    width, height = grid["width"], grid["height"]
    header = f"P5\n{width} {height}\n255\n".encode()
    colors = {-1: 205, 0: 254, 100: 0}
    pixels = bytes(
        colors[grid["data"][y * width + x]] for y in reversed(range(height)) for x in range(width)
    )
    metadata = f"""image: pilens.pgm
mode: trinary
resolution: {grid["resolution"]}
origin: {grid["origin"]}
negate: 0
occupied_thresh: 0.65
free_thresh: 0.196
"""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as zipped:
        zipped.writestr("pilens.pgm", header + pixels)
        zipped.writestr("pilens.yaml", metadata)
    return base64.b64encode(buffer.getvalue()).decode("ascii")
