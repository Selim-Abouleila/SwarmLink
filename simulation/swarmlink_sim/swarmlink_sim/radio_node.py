#!/usr/bin/env python3
"""Canal radio simulé : relaie les balises d'un robot vers les autres selon portée, pertes et latence.

Les robots ne s'écoutent JAMAIS directement : tout passe ici. Simplification assumée : la position
utilisée pour la portée est celle déclarée dans la balise (odométrie parfaite en simulation).
"""
from __future__ import annotations

import heapq

import rclpy
from rclpy.node import Node
from std_msgs.msg import String

from swarmlink_sim.core import protocol
from swarmlink_sim.core.radio import RadioChannel
from swarmlink_sim.gz_models import ros_name


class RadioNode(Node):
    def __init__(self):
        super().__init__("radio_channel")
        p = self.declare_parameter
        ids = [i for i in p("robot_ids", [""]).value if i]
        if len(ids) < 2:
            raise SystemExit("paramètre robot_ids obligatoire (au moins 2 robots)")
        self.channel = RadioChannel(p("range_m", 3.5).value, p("loss", 0.05).value,
                                    p("latency_ms", 20.0).value / 1000, p("jitter_ms", 20.0).value / 1000,
                                    int(p("seed", 0).value))
        self.positions: dict[str, tuple[float, float]] = {}
        self.queue: list = []
        self.counter = 0
        self.out = {}
        for rid in ids:
            ns = ros_name(rid)
            self.out[rid] = self.create_publisher(String, f"/{ns}/radio_rx", 50)
            self.create_subscription(String, f"/{ns}/radio_tx", lambda m, r=rid: self.on_tx(r, m), 50)
        self.create_timer(0.01, self.flush)
        self.create_timer(10.0, self.report)
        self.get_logger().info(f"canal radio : {len(ids)} robots, portée {self.channel.range_m} m, pertes {self.channel.loss:.0%}")

    def now(self) -> float:
        return self.get_clock().now().nanoseconds * 1e-9

    def on_tx(self, sender: str, msg: String):
        data = protocol.decode(msg.data)
        if not data or data.get("sender") != sender:  # on ne relaie ni le bruit ni les usurpations
            return
        if data.get("type") == protocol.BEACON:
            self.positions[sender] = (data["pos"][0], data["pos"][1])
        if sender not in self.positions:
            return
        others = {r: pos for r, pos in self.positions.items() if r != sender}
        for d in self.channel.route(self.positions[sender], others, self.now()):
            self.counter += 1
            heapq.heappush(self.queue, (d.deliver_at, self.counter, d.receiver, msg.data))

    def flush(self):
        now = self.now()
        while self.queue and self.queue[0][0] <= now:
            _, _, rid, payload = heapq.heappop(self.queue)
            self.out[rid].publish(String(data=payload))

    def report(self):
        c = self.channel
        self.get_logger().info(f"radio : {c.delivered}/{c.sent} livrés ({c.dropped_range} hors portée, {c.dropped_loss} perdus)")


def main():
    rclpy.init()
    node = RadioNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
