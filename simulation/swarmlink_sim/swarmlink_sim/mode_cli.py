#!/usr/bin/env python3
"""Change le comportement de l'essaim.

  ros2 run swarmlink_sim mode patrol            # leader + formation en V (défaut)
  ros2 run swarmlink_sim mode gather            # regroupement par consensus
  ros2 run swarmlink_sim mode gather 0.9 0.0    # regroupement vers un point de rendez-vous commun
  ros2 run swarmlink_sim mode scatter           # dispersion
"""
from __future__ import annotations

import json
import sys
import time

import rclpy
from rclpy.node import Node
from std_msgs.msg import String


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] not in ("patrol", "gather", "scatter") or len(args) not in (1, 3):
        print(__doc__)
        raise SystemExit(2)
    point = None
    if len(args) == 3:
        try:
            point = [float(args[1]), float(args[2])]
        except ValueError:
            print("le point doit être deux nombres : x y")
            raise SystemExit(2)
    rclpy.init()
    node = Node("mode_commander")
    pub = node.create_publisher(String, "/swarm/mode", 10)
    deadline = time.monotonic() + 5
    while pub.get_subscription_count() == 0 and time.monotonic() < deadline:
        rclpy.spin_once(node, timeout_sec=0.1)
    if pub.get_subscription_count() == 0:
        node.get_logger().error("aucun robot n'écoute : la simulation tourne-t-elle ?")
        raise SystemExit(1)
    msg = String(data=json.dumps({"mode": args[0], "seq": int(time.time()), "point": point}))
    for _ in range(3):  # le même numéro de séquence est ignoré s'il est déjà connu : on peut répéter sans risque
        pub.publish(msg)
        time.sleep(0.2)
    node.get_logger().info(f"mode {args[0]} envoyé" + (f" (rendez-vous {point})" if point else ""))
    node.destroy_node()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
