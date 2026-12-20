"""Cerveau d'un robot (sans ROS) : reçoit des balises, lit le lidar, décide la vitesse.

Le même objet tourne dans le mini-simulateur de test ET dans le nœud ROS 2, donc ce
qui est validé par les tests est exactement ce qui pilote le robot dans Gazebo.
Les « événements » retournés (kind, payload) suivent le contrat de SwarmLink.
"""
from __future__ import annotations

import math
import uuid
from dataclasses import dataclass

from . import protocol
from .controller import (Neighbor, SwarmParams, body_to_world, desired_velocity, formation_goal, front_blocked,
                         explore_velocity, gather_velocity, leader_goal, leader_wait_factor, mask_known_robots, scatter_velocity,
                         velocity_to_cmd)
from .geometry import Pose2D
from .membership import Membership

Event = tuple[str, dict]


@dataclass
class Command:
    v: float
    w: float


class SwarmAgent:
    def __init__(self, robot_id: str, fleet: list[str], waypoints, params: SwarmParams | None = None,
                 timeout_s: float = 2.0, trace_every: int = 4):
        self.id, self.fleet = robot_id, [r for r in fleet if r != robot_id]
        self.waypoints = [tuple(w) for w in waypoints]
        self.params = params or SwarmParams()
        self.membership = Membership(robot_id, timeout_s)
        self.neighbors: dict[str, Neighbor] = {}
        self.neighbor_wp: dict[str, int] = {}
        self.wp = 0
        self.leader = robot_id
        self.epoch = 0
        self.crashed = False
        self.fault_id: str | None = None
        self.trace_every = max(1, trace_every)
        self._session = uuid.uuid4().hex[:8]
        self._beacons = 0
        self._decisions = 0
        self._labels: dict[str, str] = {}      # target -> fault_id (étiquette d'observabilité seulement)
        self._open_detections: dict[str, str] = {}
        self._suspects = 0
        self.last_cmd = Command(0.0, 0.0)
        self.mode, self.mseq, self.mode_point = "patrol", 0, None
        self._vdes = (0.0, 0.0)
        self._mode_seen, self._mode_t0 = (self.mode, self.mseq), 0.0
        self._phase = (sum(map(ord, robot_id)) % 628) / 100  # déphase les serpentins des éclaireurs

    # ---- modes (patrouille / regroupement / dispersion) -------------------------------------
    def set_mode(self, mode: str, seq: int, point=None) -> list[Event]:
        """Adopte un mode si son numéro de séquence est plus récent. Le numéro circule par les balises (gossip)."""
        if mode not in protocol.MODES or seq <= self.mseq:
            return []
        self.mode, self.mseq = mode, seq
        self.mode_point = None if point is None else (float(point[0]), float(point[1]))
        return [("decision", {"decision_id": f"mode-{self.id}-{seq}", "value": f"mode={mode}"})]

    # ---- radio -------------------------------------------------------------------
    def receive(self, msg: dict, now: float) -> list[Event]:
        """Traite un paquet décodé. Un robot en panne n'entend rien."""
        if self.crashed or msg.get("sender") == self.id or msg.get("type") != protocol.BEACON:
            return []
        sender = msg["sender"]
        self.membership.heard(sender, now)
        (x, y), (vx, vy) = msg["pos"], msg["vel"]
        self.neighbors[sender] = Neighbor(sender, x, y, vx, vy, msg.get("yaw", 0.0))
        self.neighbor_wp[sender] = msg["wp"]
        self.wp = max(self.wp, msg["wp"])
        events: list[Event] = []
        if msg.get("trace"):
            events.append(("message_received", {"message_id": msg["id"], "sender_id": sender, "accepted": True}))
        if "mode" in msg:
            events += self.set_mode(msg["mode"], msg["mseq"], msg.get("mpt"))
        return events

    def make_beacon(self, now: float, pose: Pose2D, speed: float):
        """Retourne (message, événements) ou None si le robot est en panne (il se tait)."""
        if self.crashed:
            return None
        self._beacons += 1
        trace = self._beacons % self.trace_every == 1 % self.trace_every
        msg = protocol.make_beacon(f"{self.id}-{self._session}-{self._beacons}", self.id, now, (pose.x, pose.y), pose.yaw,
                                   (speed * math.cos(pose.yaw), speed * math.sin(pose.yaw)), self.leader, self.wp, trace,
                                   self.mode, self.mseq, self.mode_point)
        events: list[Event] = []
        if trace and self.fleet:
            events.append(("message_sent", {"message_id": msg["id"], "recipients": list(self.fleet), "message_type": "beacon",
                                            "size_bytes": protocol.size_bytes(protocol.encode(msg)), "attempt": 1}))
        return msg, events

    # ---- pannes ------------------------------------------------------------------
    def label_fault(self, target: str, fault_id: str) -> None:
        """Reçoit l'identifiant de l'épisode (canal d'observabilité, jamais utilisé pour décider)."""
        self._labels[target] = fault_id

    def inject(self, fault_id: str, detail: str = "") -> list[Event]:
        self.crashed, self.fault_id = True, fault_id
        return [("fault_injected", {"fault_id": fault_id, "target_id": self.id, "fault_type": "crash", "detail": detail})]

    def recover(self) -> list[Event]:
        if not self.crashed:
            return []
        self.crashed, fid, self.fault_id = False, self.fault_id, None
        # après une panne, on repart avec des voisins « inconnus » : il faut les réentendre
        self.neighbors.clear()
        self.membership.last_heard.clear()
        self.membership._alive.clear()
        return [("fault_ended", {"fault_id": fid, "target_id": self.id, "fault_type": "crash", "detail": "restart"})]

    # ---- boucle de contrôle ------------------------------------------------------
    def tick(self, now: float, pose: Pose2D, body_points) -> tuple[Command, list[Event]]:
        if self.crashed:
            self.last_cmd = Command(0.0, 0.0)
            return self.last_cmd, []
        events: list[Event] = []
        change = self.membership.update(now)
        for rid in change.lost:
            fid = self._labels.get(rid)
            if fid is None:
                self._suspects += 1
                fid = f"suspect-{rid}-{self.id}-{self._suspects}"
            self._open_detections[rid] = fid
            self.neighbors.pop(rid, None)
            events.append(("fault_detected", {"fault_id": fid, "target_id": rid, "fault_type": "crash", "detail": "beacon timeout"}))
        for rid in change.found:
            fid = self._open_detections.pop(rid, None)
            if fid is not None:
                events.append(("recovered", {"fault_id": fid, "target_id": rid, "fault_type": "crash", "detail": "beacon resumed"}))
        if change.leader:
            self.epoch += 1
            self.leader = change.leader[1]
            events.append(("decision", {"decision_id": f"leader-{self.id}-{self.epoch}", "value": f"leader={self.leader}"}))

        alive = set(self.membership.alive_ids(now))
        fresh = [n for rid, n in self.neighbors.items() if rid in alive]
        world_pts = mask_known_robots(body_to_world(body_points, pose), fresh, self.params.neighbor_mask_radius)
        if (self.mode, self.mseq) != self._mode_seen:
            self._mode_seen, self._mode_t0 = (self.mode, self.mseq), now
        if self.mode == "gather":
            missing = len(self.fleet) - len(fresh) - len(self._open_detections)
            searching = (self.mode_point is None and missing > 0 and self.id == min(alive)
                         and self.params.search_delay_s < now - self._mode_t0 < self.params.search_max_s)
            if searching:  # le plus petit ID du groupe part chercher les robots absents ; les autres le suivent par consensus
                vx, vy = explore_velocity(pose, fresh, world_pts, self.params, now, self._phase)
            else:
                vx, vy = gather_velocity(pose, fresh, world_pts, self.mode_point, self.params)
        elif self.mode == "scatter":
            vx, vy = scatter_velocity(pose, fresh, world_pts, self.params)
        elif self.leader == self.id:
            goal, self.wp = leader_goal(pose, self.waypoints, self.wp, self.params)
            gain = self.params.cruise_factor * leader_wait_factor(pose, fresh, self.params)
            vx, vy = desired_velocity(pose, fresh, world_pts, goal, self.params, goal_gain=gain, coh_gain=0.0, align_gain=0.0)
        else:
            followers = sorted(rid for rid in alive if rid != self.leader)
            rank = followers.index(self.id) if self.id in followers else 0
            goal = formation_goal(self.neighbors.get(self.leader), rank, self.params)
            vx, vy = desired_velocity(pose, fresh, world_pts, goal, self.params, coh_gain=self.params.follower_coh / self.params.w_coh)
        # filtre passe-bas : moins de tremblements, des trajectoires plus lisses
        vx, vy = 0.5 * vx + 0.5 * self._vdes[0], 0.5 * vy + 0.5 * self._vdes[1]
        self._vdes = (vx, vy)
        v, w = velocity_to_cmd(vx, vy, pose.yaw, front_blocked(body_points, self.params), self.params)
        self.last_cmd = Command(v, w)
        return self.last_cmd, events
