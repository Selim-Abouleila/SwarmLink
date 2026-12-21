"""Mini-simulateur 2D sans ROS pour valider/régler les algorithmes en quelques secondes.

Même timing que Gazebo : physique 20 Hz, contrôle 10 Hz, lidar 5 Hz (360 rayons, 0,12-3,5 m),
balises 4 Hz. Les robots sont des unicycles (2 roues) avec limites d'accélération.
Les résultats ne remplacent pas Gazebo : ils servent à itérer vite avant d'y passer.
"""
from __future__ import annotations

import heapq
import math
import random
from dataclasses import dataclass, field

import numpy as np

from .core import protocol
from .core.agent import SwarmAgent
from .core.controller import SwarmParams, scan_to_body_points
from .core.geometry import Pose2D
from .core.radio import RadioChannel
from .gz_models import spawn_poses
from .world import World

ROBOT_RADIUS = 0.105
RANGE_MIN, RANGE_MAX, N_RAYS = 0.12, 3.5, 360
DT, CONTROL_DT, LIDAR_DT, BEACON_DT = 0.05, 0.1, 0.2, 0.25
WARMUP_S = 30.0  # on mesure la cohésion après la mise en formation initiale


def raycast(origin, yaw, world: World, others: list[tuple[float, float]], rng: np.random.Generator):
    """Lidar 360° simulé : murs, piliers, autres robots. Retourne une liste (inf si rien)."""
    ang = yaw + np.arange(N_RAYS) * (2 * math.pi / N_RAYS)
    dx, dy = np.cos(ang), np.sin(ang)
    best = np.full(N_RAYS, np.inf)
    ox, oy = origin
    circles = list(world.pillars) + [(x, y, ROBOT_RADIUS) for x, y in others]
    for cx, cy, r in circles:
        fx, fy = ox - cx, oy - cy
        b = fx * dx + fy * dy
        c = fx * fx + fy * fy - r * r
        disc = b * b - c
        ok = disc >= 0
        t = np.where(ok, -b - np.sqrt(np.where(ok, disc, 0)), np.inf)
        best = np.where((t > 0) & (t < best), t, best)
    for (x1, y1), (x2, y2) in world.walls():
        ex, ey = x2 - x1, y2 - y1
        den = dx * ey - dy * ex
        with np.errstate(divide="ignore", invalid="ignore"):
            t = ((x1 - ox) * ey - (y1 - oy) * ex) / den
            u = ((x1 - ox) * dy - (y1 - oy) * dx) / den
        ok = (np.abs(den) > 1e-9) & (t > 0) & (u >= 0) & (u <= 1)
        best = np.where(ok & (t < best), t, best)
    best = best + rng.normal(0, 0.01, N_RAYS)
    return [float(r) if RANGE_MIN <= r < RANGE_MAX else math.inf for r in best]


class SimRobot:
    def __init__(self, rid: str, pose: Pose2D, agent: SwarmAgent):
        self.id, self.pose, self.agent = rid, pose, agent
        self.v = self.w = 0.0
        self.cmd_v = self.cmd_w = 0.0
        self.scan_points: list = []
        self.ranges: list[float] = []
        self.scan_time = 0.0
        self.trail: list[tuple[float, float]] = []

    def step(self, dt: float):
        # limites d'accélération comme le plugin DiffDrive (1 m/s²) et des roues réalistes
        self.v += max(-1.0 * dt, min(1.0 * dt, self.cmd_v - self.v))
        self.w += max(-4.0 * dt, min(4.0 * dt, self.cmd_w - self.w))
        yaw = self.pose.yaw + self.w * dt
        self.pose = Pose2D(self.pose.x + self.v * math.cos(yaw) * dt, self.pose.y + self.v * math.sin(yaw) * dt, yaw)


@dataclass
class Result:
    collisions: int
    min_robot_distance: float
    min_obstacle_clearance: float
    max_spread: float
    mean_spread: float
    waypoints_reached: int
    leaders: list[tuple[float, str]]
    events: list[tuple[float, str, str, dict]]
    trails: dict[str, list[tuple[float, float]]]
    radio: RadioChannel
    final_leader: dict[str, str]
    series: list[tuple[float, float, float]] = field(default_factory=list)  # (t, diamètre, distance_min_au_plus_proche)
    final_modes: dict[str, str] = field(default_factory=dict)
    final_positions: dict[str, tuple[float, float]] = field(default_factory=dict)


def default_waypoints():
    return [(-2.6, -1.8), (2.6, -1.8), (2.6, 1.8), (-2.6, 1.8)]


def _spawn(n, seed, waypoints, params, world, layout):
    rng = random.Random(seed)
    ids = [f"robot-{i:02d}" for i in range(1, n + 1)]
    wps = waypoints or default_waypoints()
    poses = spawn_poses(n)
    robots = {}
    placed: list[tuple[float, float]] = []
    for i, rid in enumerate(ids):
        if layout == "scattered":
            while True:
                x, y = rng.uniform(-world.half_x + 0.5, world.half_x - 0.5), rng.uniform(-world.half_y + 0.5, world.half_y - 0.5)
                if all(math.hypot(x - cx, y - cy) > r + 0.45 for cx, cy, r in world.pillars) and all(math.hypot(x - px, y - py) > 0.8 for px, py in placed):
                    break
            placed.append((x, y))
            pose = Pose2D(x, y, rng.uniform(-math.pi, math.pi))
        else:  # colonne à gauche, tournée vers l'est
            pose = Pose2D(*poses[i])
        robots[rid] = SimRobot(rid, pose, SwarmAgent(rid, ids, wps, params))
    return robots


class Simulation:
    """One shared simulation loop. Only the offline runner keeps a full history."""

    def __init__(self, n, seed=0, waypoints=None, params=None, radio=None, world=None, layout="column"):
        self.world = world or World()
        self.robots = _spawn(n, seed, waypoints, params, self.world, layout)
        self.radio = radio or RadioChannel(seed=seed)
        self.rng = np.random.default_rng(seed)
        self.queue = []
        self.counter = 0
        self.ticks = 0

    @property
    def now(self) -> float:
        return self.ticks * DT

    def set_mode(self, mode, seq, point=None, targets=None):
        events = []
        for r in self.robots.values():
            if targets is None or r.id in targets:
                for ev in r.agent.set_mode(mode, seq, point):
                    events.append((self.now, r.id, *ev))
        return events

    def crash(self, rid, fault_id):
        for other in self.robots.values():
            other.agent.label_fault(rid, fault_id)
        return [(self.now, rid, *ev) for ev in self.robots[rid].agent.inject(fault_id, "harness")]

    def recover(self, rid):
        return [(self.now, rid, *ev) for ev in self.robots[rid].agent.recover()]

    def step(self):
        k, now = self.ticks, self.now
        robots, queue = self.robots, self.queue
        events, leaders = [], []
        while queue and queue[0][0] <= now:
            _, _, rid, msg = heapq.heappop(queue)
            for ev in robots[rid].agent.receive(msg, now):
                events.append((now, rid, *ev))
        if k % int(LIDAR_DT / DT) == 0:
            for r in robots.values():
                others = [(o.pose.x, o.pose.y) for o in robots.values() if o is not r]
                r.ranges = raycast((r.pose.x, r.pose.y), r.pose.yaw, self.world, others, self.rng)
                r.scan_time = now
                r.scan_points = scan_to_body_points(r.ranges, 0.0, 2 * math.pi / N_RAYS, RANGE_MIN, RANGE_MAX)
        if k % int(CONTROL_DT / DT) == 0:
            for r in robots.values():
                before = r.agent.leader
                cmd, evs = r.agent.tick(now, r.pose, r.scan_points)
                r.cmd_v, r.cmd_w = cmd.v, cmd.w
                for ev in evs:
                    events.append((now, r.id, *ev))
                if r.agent.leader != before:
                    leaders.append((now, f"{r.id}->{r.agent.leader}"))
        if k % int(BEACON_DT / DT) == 0:
            for r in robots.values():
                out = r.agent.make_beacon(now, r.pose, r.v)
                if out is None:
                    continue
                msg, evs = out
                for ev in evs:
                    events.append((now, r.id, *ev))
                recv = {o.id: (o.pose.x, o.pose.y) for o in robots.values() if o is not r}
                for d in self.radio.route((r.pose.x, r.pose.y), recv, now):
                    self.counter += 1
                    heapq.heappush(queue, (d.deliver_at, self.counter, d.receiver, protocol.decode(protocol.encode(msg))))
        for r in robots.values():
            r.step(DT)
        self.ticks += 1
        return events, leaders


def run(n: int = 5, duration: float = 180.0, seed: int = 0, waypoints=None, params: SwarmParams | None = None,
        radio: RadioChannel | None = None, faults: list[tuple[float, float | None, str]] | None = None,
        world: World | None = None, layout: str = "column", modes: list | None = None) -> Result:
    """`faults` : liste de (t_panne, t_reprise|None, robot_id).
    `modes` : liste de (t, mode, point|None, cibles|None) ; cibles=None -> tous les robots reçoivent l'ordre
    (sinon seulement ceux listés : les autres l'apprennent par les balises).
    `layout` : "column" (départ en colonne) ou "scattered" (positions aléatoires libres)."""
    sim = Simulation(n, seed, waypoints, params, radio, world, layout)
    robots, world, radio = sim.robots, sim.world, sim.radio
    pending_modes = sorted(modes or [], key=lambda m: m[0])
    series: list = []
    events: list = []
    leaders: list = []
    collisions, in_contact = 0, set()
    min_rr, min_ro, max_spread = math.inf, math.inf, 0.0
    spread_sum, spread_n = 0.0, 0
    pending = sorted(faults or [])
    schedule = []
    for t0, t1, rid in pending:
        schedule.append((t0, "inject", rid))
        if t1 is not None:
            schedule.append((t1, "recover", rid))
    schedule.sort()
    steps = int(duration / DT)
    for k in range(steps):
        now = sim.now
        while pending_modes and pending_modes[0][0] <= now:
            _, mode, point, targets = pending_modes.pop(0)
            events.extend(sim.set_mode(mode, int(now) + 1000, point, targets))
        while schedule and schedule[0][0] <= now:
            _, action, rid = schedule.pop(0)
            if action == "inject":
                events.extend(sim.crash(rid, f"crash-{rid}-{int(now)}"))
            else:
                events.extend(sim.recover(rid))
        step_events, changes = sim.step()
        events.extend(step_events)
        leaders.extend(changes)
        if k % 4 == 0:
            for r in robots.values():
                r.trail.append((r.pose.x, r.pose.y))
        # métriques
        rl = list(robots.values())
        for i, a in enumerate(rl):
            for c in world.pillars:
                d = math.hypot(a.pose.x - c[0], a.pose.y - c[1]) - c[2] - ROBOT_RADIUS
                min_ro = min(min_ro, d)
                key = (a.id, "p", c[:2])
                if d < 0 and key not in in_contact:
                    collisions += 1; in_contact.add(key)
                elif d >= 0.02:
                    in_contact.discard(key)
            wall = min(world.half_x - abs(a.pose.x), world.half_y - abs(a.pose.y)) - ROBOT_RADIUS
            min_ro = min(min_ro, wall)
            key = (a.id, "w")
            if wall < 0 and key not in in_contact:
                collisions += 1; in_contact.add(key)
            elif wall >= 0.02:
                in_contact.discard(key)
            for b in rl[i + 1:]:
                d = math.hypot(a.pose.x - b.pose.x, a.pose.y - b.pose.y) - 2 * ROBOT_RADIUS
                if not (a.agent.crashed and b.agent.crashed):
                    min_rr = min(min_rr, d)
                key = (a.id, b.id)
                if d < 0 and key not in in_contact:
                    collisions += 1; in_contact.add(key)
                elif d >= 0.02:
                    in_contact.discard(key)
        alive = [r for r in rl if not r.agent.crashed]
        if k % int(1.0 / DT) == 0 and len(alive) > 1:
            pts = [(r.pose.x, r.pose.y) for r in alive]
            diameter = max(math.dist(p, q) for i, p in enumerate(pts) for q in pts[i + 1:])
            nn = [min(math.dist(p, q) for j, q in enumerate(pts) if j != i) for i, p in enumerate(pts)]
            series.append((now, diameter, sum(nn) / len(nn)))
        if alive and now >= WARMUP_S:
            cx = sum(r.pose.x for r in alive) / len(alive)
            cy = sum(r.pose.y for r in alive) / len(alive)
            sp = max(math.hypot(r.pose.x - cx, r.pose.y - cy) for r in alive)
            max_spread, spread_sum, spread_n = max(max_spread, sp), spread_sum + sp, spread_n + 1
    return Result(collisions, min_rr, min_ro, max_spread, spread_sum / max(1, spread_n), max(r.agent.wp for r in robots.values()), leaders, events,
                  {rid: r.trail for rid, r in robots.items()}, radio, {rid: r.agent.leader for rid, r in robots.items()},
                  series, {rid: r.agent.mode for rid, r in robots.items()}, {rid: (r.pose.x, r.pose.y) for rid, r in robots.items()})


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Mini-simulateur d'essaim (sans ROS)")
    parser.add_argument("--robots", type=int, default=5)
    parser.add_argument("--duration", type=float, default=180)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--crash", action="append", default=[], metavar="ROBOT@T[:T_REPRISE]",
                        help="ex. robot-01@60 ou robot-01@60:120 (répétable)")
    parser.add_argument("--mode", action="append", default=[], metavar="T:MODE[:X,Y]",
                        help="ex. 20:scatter  100:gather  100:gather:0.9,0  200:patrol (répétable)")
    parser.add_argument("--layout", choices=("column", "scattered"), default="column")
    parser.add_argument("--plot", help="écrit un PNG des trajectoires")
    args = parser.parse_args()
    faults = []
    for spec in args.crash:
        rid, _, times = spec.partition("@")
        start, _, end = times.partition(":")
        faults.append((float(start), float(end) if end else None, rid))
    modes = []
    for spec in args.mode:
        parts = spec.split(":")
        point = tuple(float(v) for v in parts[2].split(",")) if len(parts) > 2 else None
        modes.append((float(parts[0]), parts[1], point, None))
    r = run(args.robots, args.duration, args.seed, faults=faults, modes=modes, layout=args.layout)
    print(f"collisions={r.collisions}  distance_min_robots={r.min_robot_distance:.2f} m  "
          f"distance_min_obstacle={r.min_obstacle_clearance:.2f} m  dispersion_moyenne={r.mean_spread:.2f} m  "
          f"waypoints={r.waypoints_reached}  radio={r.radio.delivered}/{r.radio.sent}")
    if r.series:
        print(f"final : diamètre de l'essaim={r.series[-1][1]:.2f} m  distance moyenne au plus proche voisin={r.series[-1][2]:.2f} m")
    for t, change in r.leaders:
        if t > 1:
            print(f"  t={t:6.1f}s  leader : {change}")
    if args.plot:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        w = World()
        fig, ax = plt.subplots(figsize=(8, 6))
        ax.set_xlim(-w.half_x, w.half_x); ax.set_ylim(-w.half_y, w.half_y); ax.set_aspect("equal")
        for cx, cy, rad in w.pillars:
            ax.add_patch(plt.Circle((cx, cy), rad, color="gray"))
        for rid, trail in r.trails.items():
            xs, ys = zip(*trail)
            ax.plot(xs, ys, lw=1, label=rid); ax.plot(xs[-1], ys[-1], "o")
        ax.legend(fontsize=7)
        fig.savefig(args.plot, dpi=110)
        print("trajectoires :", args.plot)


if __name__ == "__main__":
    main()
