"""Read-only LaserScan sidecar. Publishes the newest scan atomically, never a command."""

import argparse
import json
import math
import os
import stat
import sys
import tempfile
import time
from contextlib import suppress
from pathlib import Path

from .navigation import decode_scan

LIMIT = 128 * 1024
FRESHNESS = 1.5


def publish(path, frame, stamp=None):
    path = Path(path)
    scan = decode_scan(frame)
    packet = dict(scan=scan, stamp=time.time() if stamp is None else stamp)
    raw = json.dumps(packet, allow_nan=False, separators=(",", ":")).encode()
    if len(raw) > LIMIT:
        raise ValueError("帧超过 128 KiB")
    path.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        try:
            temp.write(raw)
            temp.close()
            os.replace(temp.name, path)
        finally:
            Path(temp.name).unlink(missing_ok=True)


def read_latest(path, now=None):
    path = Path(path)
    # A slow or disconnected scanner must not tie up operator requests.
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError("需要普通文件")
    with path.open("rb") as source:
        raw = source.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError("扫描包过大")
    packet = json.loads(raw)
    if not isinstance(packet, dict) or type(packet.get("stamp")) not in (float, int):
        raise ValueError("缺少采集时间")
    age = (time.time() if now is None else now) - packet["stamp"]
    if not 0 <= age <= FRESHNESS:
        raise ValueError("采集时间过期或来自未来")
    return dict(scan=decode_scan(packet.get("scan")), age=round(age, 3))


def from_ros(message):
    """ROS angles are radians from +X, positive CCW. Invalid returns use JSON null."""
    return dict(
        angle_min=message.angle_min,
        angle_increment=message.angle_increment,
        range_min=message.range_min,
        range_max=message.range_max,
        ranges=[n if math.isfinite(n) else None for n in message.ranges],
    )


def ros_loop(path, topic):
    try:
        import rclpy
        from rclpy.qos import qos_profile_sensor_data
        from sensor_msgs.msg import LaserScan
    except ImportError:
        raise SystemExit("请先加载含 rclpy 和 sensor_msgs 的 ROS 2 环境") from None

    rclpy.init(args=[])
    node = rclpy.create_node("pilens_rover_lidar")

    def receive(msg):
        stamp = msg.header.stamp.sec + msg.header.stamp.nanosec / 1e9
        try:
            publish(path, from_ros(msg), stamp)
        except ValueError as exc:
            node.get_logger().warning(str(exc), throttle_duration_sec=5)

    node.create_subscription(LaserScan, topic, receive, qos_profile_sensor_data)
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


def main():
    parser = argparse.ArgumentParser(
        description="只读 LiDAR 桥。默认从标准输入逐行接收 LaserScan JSON"
    )
    parser.add_argument("--output", type=Path, required=True, help="专用临时文件，更新时覆盖")
    parser.add_argument("--ros-topic", help="改用已安装的 ROS 2 订阅，如 /scan")
    args = parser.parse_args()
    if args.ros_topic:
        ros_loop(args.output, args.ros_topic)
    else:
        for line in sys.stdin.buffer:
            try:
                if len(line) > LIMIT:
                    raise ValueError("输入超过 128 KiB")
                publish(args.output, json.loads(line))
            except (ValueError, RecursionError) as exc:
                print(f"跳过无效帧：{exc}", file=sys.stderr)


if __name__ == "__main__":
    with suppress(KeyboardInterrupt):
        main()
