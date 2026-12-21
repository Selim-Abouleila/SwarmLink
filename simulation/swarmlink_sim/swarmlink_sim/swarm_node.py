#!/usr/bin/env python3
"""Nœud ROS 2 d'un robot de l'essaim : lit odom/scan/radio, publie cmd_vel et les balises.

Toute la logique est dans core/agent.py (testée sans ROS). Ce fichier ne fait que brancher
les topics ROS dessus et envoyer les événements à SwarmLink.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import rclpy
from geometry_msgs.msg import TwistStamped
from nav_msgs.msg import Odometry
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan
from std_msgs.msg import String

from swarmlink_sim.core import protocol
from swarmlink_sim.core.agent import SwarmAgent
from swarmlink_sim.core.controller import SwarmParams, scan_to_body_points
from swarmlink_sim.core.geometry import Pose2D, odom_to_world


class Trace:
    """Envoie les événements du protocole au collecteur SwarmLink (source « protocol »)."""

    def __init__(self, log, robot_id, run_id, protocol_name, scenario, collector, keys_file, swarmlink_dir, outbox):
        sys.path.insert(0, swarmlink_dir)
        sys.path.insert(0, str(Path(swarmlink_dir) / "examples"))
        from protocol_adapter import ProtocolEvents  # noqa: E402  (examples/protocol_adapter.py)
        from swarmlink_data.edge import Outbox, Publisher  # noqa: E402
        token = json.loads(Path(keys_file).expanduser().read_text())[robot_id]
        Path(outbox).parent.mkdir(parents=True, exist_ok=True)
        self.log, self.outbox = log, Outbox(outbox)
        self.events = ProtocolEvents(self.outbox, robot_id, run_id, protocol_name, scenario=scenario)
        self.worker = Publisher(self.outbox, collector, robot_id, token, lambda m: log.warning(m))
        self.worker.start()

    def emit(self, kind, payload):
        try:
            self.events.emit(kind, payload)
        except BufferError as exc:  # file d'attente pleine : on le dit, on ne l'avale pas
            self.log.error(str(exc))

    def close(self):
        self.worker.stop()
        self.outbox.close()


class SwarmNode(Node):
    def __init__(self):
        super().__init__("swarm")
        p = self.declare_parameter
        self.robot_id = p("robot_id", "").value
        fleet = list(p("fleet", [""]).value)
        spawn = list(p("spawn", [0.0, 0.0, 0.0]).value)
        flat = list(p("waypoints", [-2.6, -1.8, 2.6, -1.8, 2.6, 1.8, -2.6, 1.8]).value)
        beacon_hz, control_hz = p("beacon_hz", 4.0).value, p("control_hz", 10.0).value
        collector = p("collector", "").value
        if not self.robot_id or len(fleet) < 2:
            raise SystemExit("paramètres robot_id et fleet (au moins 2 robots) obligatoires")
        # « ground_truth » : pose réelle fournie par Gazebo, déjà dans le repère monde.
        # « odom » : odométrie des roues (démarre à 0 au point d'apparition ; dérive en cas de patinage).
        self.pose_source = p("pose_source", "ground_truth").value
        if self.pose_source not in ("ground_truth", "odom"):
            raise SystemExit("pose_source doit valoir ground_truth ou odom")
        self.origin = Pose2D(0.0, 0.0, 0.0) if self.pose_source == "ground_truth" else Pose2D(*spawn)
        self.agent = SwarmAgent(self.robot_id, fleet, list(zip(flat[0::2], flat[1::2])),
                                SwarmParams(max_v=p("max_v", SwarmParams.max_v).value), p("timeout_s", 2.0).value,
                                int(p("trace_every", 4).value))
        self.trace = None
        if collector:
            self.trace = Trace(self.get_logger(), self.robot_id, p("run_id", "sim").value, p("protocol_name", "swarm-leader-v1").value,
                               p("scenario", "gazebo-sim").value, collector, p("keys_file", "").value,
                               p("swarmlink_dir", "").value, p("outbox", "").value)
        self.pose = None
        self.speed = 0.0
        self.scan_points = []
        self.cmd_pub = self.create_publisher(TwistStamped, "cmd_vel", 10)
        self.tx_pub = self.create_publisher(String, "radio_tx", 10)
        self.create_subscription(Odometry, "ground_truth" if self.pose_source == "ground_truth" else "odom", self.on_odom, qos_profile_sensor_data)
        self.create_subscription(LaserScan, "scan", self.on_scan, qos_profile_sensor_data)
        self.create_subscription(String, "radio_rx", self.on_radio, 50)
        self.create_subscription(String, "fault_cmd", self.on_fault_cmd, 10)
        self.create_subscription(String, "/swarm/fault_episodes", self.on_episode, 10)
        self.create_subscription(String, "/swarm/mode", self.on_mode, 10)
        self.create_timer(1 / control_hz, self.control)
        self.create_timer(1 / beacon_hz, self.beacon)
        self.get_logger().info(f"{self.robot_id} prêt (pose={self.pose_source}, spawn={spawn}, SwarmLink={'oui' if self.trace else 'non'})")

    def now(self) -> float:
        return self.get_clock().now().nanoseconds * 1e-9

    def emit(self, events):
        for kind, payload in events:
            if kind == "decision":
                self.get_logger().info(f"décision : {payload['value']}")
            elif kind in ("fault_injected", "fault_detected", "recovered", "fault_ended"):
                self.get_logger().warning(f"{kind} : {payload['target_id']} ({payload['fault_id']})")
            if self.trace:
                self.trace.emit(kind, payload)

    def on_odom(self, msg: Odometry):
        q, p = msg.pose.pose.orientation, msg.pose.pose.position
        yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
        self.pose = odom_to_world(Pose2D(p.x, p.y, yaw), self.origin)
        self.speed = msg.twist.twist.linear.x

    def on_scan(self, msg: LaserScan):
        self.scan_points = scan_to_body_points(msg.ranges, msg.angle_min, msg.angle_increment, msg.range_min, msg.range_max)

    def on_radio(self, msg: String):
        decoded = protocol.decode(msg.data)
        if decoded:
            self.emit(self.agent.receive(decoded, self.now()))

    def on_episode(self, msg: String):
        try:
            data = json.loads(msg.data)
            self.agent.label_fault(str(data["target"]), str(data["fault_id"]))
        except (ValueError, KeyError, TypeError):
            self.get_logger().warning("épisode de panne illisible, ignoré")

    def on_mode(self, msg: String):
        """Ordre opérateur : {"mode": "gather|scatter|patrol", "seq": int, "point": [x, y] | null}.
        Même si un seul robot l'entend, les autres l'apprennent par les balises."""
        try:
            data = json.loads(msg.data)
            mode, seq = str(data["mode"]), int(data["seq"])
            point = data.get("point")
            if point is not None:
                point = (float(point[0]), float(point[1]))
        except (ValueError, KeyError, TypeError, IndexError):
            self.get_logger().warning("ordre de mode illisible, ignoré")
            return
        self.emit(self.agent.set_mode(mode, seq, point))

    def on_fault_cmd(self, msg: String):
        try:
            data = json.loads(msg.data)
            action = data["action"]
        except (ValueError, KeyError, TypeError):
            self.get_logger().warning("commande de panne illisible, ignorée")
            return
        if action == "crash":
            self.emit(self.agent.inject(str(data.get("fault_id", f"crash-{self.robot_id}")), "commande manuelle"))
            self.publish_cmd(0.0, 0.0)
        elif action == "recover":
            self.emit(self.agent.recover())

    def publish_cmd(self, v: float, w: float):
        msg = TwistStamped()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.twist.linear.x, msg.twist.angular.z = float(v), float(w)
        self.cmd_pub.publish(msg)

    def control(self):
        if self.pose is None:
            return
        cmd, events = self.agent.tick(self.now(), self.pose, self.scan_points)
        self.publish_cmd(cmd.v, cmd.w)
        self.emit(events)

    def beacon(self):
        if self.pose is None:
            return
        out = self.agent.make_beacon(self.now(), self.pose, self.speed)
        if out:
            msg, events = out
            self.tx_pub.publish(String(data=protocol.encode(msg)))
            self.emit(events)

    def destroy_node(self):
        try:
            self.publish_cmd(0.0, 0.0)
        except Exception:  # noqa: BLE001  (arrêt : le contexte ROS peut déjà être fermé)
            pass
        if self.trace:
            self.trace.close()
        super().destroy_node()


def main():
    rclpy.init()
    node = SwarmNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
