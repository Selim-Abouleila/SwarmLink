#!/usr/bin/env python3
"""Injecte une panne : `ros2 run swarmlink_sim fault crash robot-01` puis `... fault recover robot-01`."""
from __future__ import annotations

import json
import sys
import time

import rclpy
from rclpy.node import Node
from std_msgs.msg import String

from swarmlink_sim.gz_models import ros_name



def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2 or args[0] not in ("crash", "recover"):
        print("usage : ros2 run swarmlink_sim fault (crash|recover) robot-01")
        raise SystemExit(2)
    action, robot = args
    rclpy.init()
    node = Node("fault_injector")
    episodes = node.create_publisher(String, "/swarm/fault_episodes", 10)
    cmd = node.create_publisher(String, f"/{ros_name(robot)}/fault_cmd", 10)
    deadline = time.monotonic() + 5
    while cmd.get_subscription_count() == 0 and time.monotonic() < deadline:
        rclpy.spin_once(node, timeout_sec=0.1)
    if cmd.get_subscription_count() == 0:
        node.get_logger().error(f"aucun nœud n'écoute {robot} : la simulation tourne-t-elle ?")
        raise SystemExit(1)
    payload = {"action": action}
    if action == "crash":
        payload["fault_id"] = f"crash-{robot}-{int(time.time())}"
        episodes.publish(String(data=json.dumps({"target": robot, "fault_id": payload["fault_id"]})))
        time.sleep(0.3)  # les étiquettes d'épisode arrivent avant la panne
    cmd.publish(String(data=json.dumps(payload)))
    time.sleep(0.5)
    node.get_logger().info(f"{action} envoyé à {robot}")
    node.destroy_node()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
