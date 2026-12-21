"""Comportements d'essaim : patrouille en formation, regroupement (gathering), dispersion (scattering).

Tout est local : un robot n'utilise que sa pose, son lidar et les balises reçues.
Sans ROS, donc testable partout.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .geometry import Pose2D, clip_vec, wrap

LIDAR_OFFSET_X = -0.032  # le LDS-01 du Burger est 3,2 cm derrière le centre


@dataclass
class SwarmParams:
    max_v: float = 0.15          # m/s  (le Burger peut 0,22)
    max_w: float = 1.8           # rad/s (le Burger peut 2,84)
    k_heading: float = 2.2
    sep_radius: float = 0.70
    w_sep: float = 1.3
    w_coh: float = 0.7
    w_align: float = 0.25
    w_goal: float = 1.0
    w_obs: float = 1.8
    obs_radius: float = 0.75
    swirl: float = 0.9           # contournement toujours du même côté (évite les blocages face à face)
    goal_tol: float = 0.35
    front_stop_x: float = 0.17   # arrêt d'urgence si un obstacle est à moins de 17 cm du centre
    front_half_width: float = 0.13
    # --- patrouille en formation
    cruise_factor: float = 0.65  # le leader avance à 65 % de la vitesse max : les suiveurs peuvent le rattraper
    slot_spacing: float = 0.60   # écart entre robots dans la formation en V
    follower_coh: float = 0.15   # cohésion réduite : la formation fait le travail
    wait_near: float = 1.0       # le leader ralentit quand un suiveur est à plus de 1,0 m de lui...
    wait_far: float = 2.2        # ...et s'arrête à 2,2 m (synchronisation)
    # --- voisins vus au lidar
    neighbor_mask_radius: float = 0.26  # on ne traite pas un robot connu comme un obstacle
    # --- regroupement / dispersion
    gather_sep_radius: float = 0.42
    gather_deadband: float = 0.12
    scatter_range: float = 3.5   # = portée radio : on se repousse tant qu'on s'entend
    scatter_gain: float = 1.4
    search_delay_s: float = 6.0      # attente avant d'envoyer un éclaireur chercher les robots manquants
    search_max_s: float = 400.0      # on abandonne la recherche après ce délai
    search_speed: float = 0.84       # fraction de max_v pour garder l'éclaireur à 0,126 m/s par défaut


@dataclass(frozen=True)
class Neighbor:
    id: str
    x: float
    y: float
    vx: float
    vy: float
    yaw: float = 0.0


def scan_to_body_points(ranges, angle_min: float, increment: float, range_min: float, range_max: float):
    """Convertit un LaserScan en points (x, y) dans le repère du robot. Ignore inf/NaN/hors portée."""
    pts = []
    for i, r in enumerate(ranges):
        if r is None or not math.isfinite(r) or not range_min <= r < range_max - 1e-3:
            continue
        a = angle_min + i * increment
        pts.append((LIDAR_OFFSET_X + r * math.cos(a), r * math.sin(a)))
    return pts


def body_to_world(points, pose: Pose2D):
    c, s = math.cos(pose.yaw), math.sin(pose.yaw)
    return [(pose.x + c * x - s * y, pose.y + s * x + c * y) for x, y in points]


def mask_known_robots(world_points, neighbors, radius: float):
    """Retire du lidar les points qui sont des robots dont on connaît la position (ils sont gérés par la séparation)."""
    if not neighbors:
        return list(world_points)
    r2 = radius * radius
    return [p for p in world_points if all((p[0] - n.x) ** 2 + (p[1] - n.y) ** 2 > r2 for n in neighbors)]


def front_blocked(body_points, params: SwarmParams) -> bool:
    return any(0 < x < params.front_stop_x and abs(y) < params.front_half_width for x, y in body_points)


def _obstacle_term(pose: Pose2D, world_points, params: SwarmParams):
    near = []
    for px, py in world_points:
        d = math.hypot(pose.x - px, pose.y - py)
        if 1e-6 < d < params.obs_radius:
            near.append((d, (pose.x - px) / d, (pose.y - py) / d))
    if not near:
        return 0.0, 0.0
    dmin = min(d for d, _, _ in near)
    wx = sum((params.obs_radius - d) * ux for d, ux, _ in near)
    wy = sum((params.obs_radius - d) * uy for d, _, uy in near)
    n = math.hypot(wx, wy)
    if n < 1e-9:  # obstacles symétriques : on pousse vers l'arrière du robot
        wx, wy, n = -math.cos(pose.yaw), -math.sin(pose.yaw), 1.0
    ux, uy = wx / n, wy / n
    strength = params.w_obs * params.max_v * (1 - dmin / params.obs_radius)
    # composante radiale (s'éloigner) + composante tangentielle (contourner)
    return strength * (ux - params.swirl * uy), strength * (uy + params.swirl * ux)


def _separation(pose: Pose2D, neighbors, radius: float, gain: float, params: SwarmParams):
    fx = fy = 0.0
    for n in neighbors:
        d = math.hypot(pose.x - n.x, pose.y - n.y)
        if 1e-6 < d < radius:
            s = gain * params.max_v * (radius - d) / radius
            fx, fy = fx + (pose.x - n.x) / d * s, fy + (pose.y - n.y) / d * s
    return fx, fy


def desired_velocity(pose: Pose2D, neighbors: list[Neighbor], world_obstacles, goal, params: SwarmParams,
                     goal_gain: float = 1.0, coh_gain: float = 1.0, align_gain: float = 1.0):
    """Vitesse souhaitée (vx, vy) en m/s dans le repère monde (patrouille / formation)."""
    fx = fy = 0.0
    if goal is not None:
        dx, dy = goal[0] - pose.x, goal[1] - pose.y
        d = math.hypot(dx, dy)
        if d > 1e-6:
            s = params.w_goal * goal_gain * params.max_v * min(1.0, d / 0.6)
            fx, fy = fx + dx / d * s, fy + dy / d * s
    if neighbors:
        cx = sum(n.x for n in neighbors) / len(neighbors) - pose.x
        cy = sum(n.y for n in neighbors) / len(neighbors) - pose.y
        cx, cy = clip_vec(cx, cy, params.max_v)
        k = params.w_coh * coh_gain
        fx, fy = fx + k * cx, fy + k * cy
        avx = sum(n.vx for n in neighbors) / len(neighbors)
        avy = sum(n.vy for n in neighbors) / len(neighbors)
        fx, fy = fx + params.w_align * align_gain * avx, fy + params.w_align * align_gain * avy
        sx, sy = _separation(pose, neighbors, params.sep_radius, params.w_sep, params)
        fx, fy = fx + sx, fy + sy
    fx, fy = clip_vec(fx, fy, params.max_v)
    ox, oy = _obstacle_term(pose, world_obstacles, params)
    return clip_vec(fx + ox, fy + oy, params.max_v)


def gather_velocity(pose: Pose2D, neighbors: list[Neighbor], world_obstacles, point, params: SwarmParams):
    """Regroupement : consensus sur le barycentre des voisins entendus (ou point de rendez-vous commun)."""
    fx = fy = 0.0
    if point is not None:
        dx, dy = point[0] - pose.x, point[1] - pose.y
    elif neighbors:
        n = len(neighbors) + 1
        dx = (sum(m.x for m in neighbors) + pose.x) / n - pose.x
        dy = (sum(m.y for m in neighbors) + pose.y) / n - pose.y
    else:  # isolé : on explore droit devant ; l'évitement le fera tourner aux murs
        dx, dy = math.cos(pose.yaw), math.sin(pose.yaw)
    d = math.hypot(dx, dy)
    if d > params.gather_deadband or not neighbors and point is None:
        gain = params.max_v * min(1.0, d / 0.8) if neighbors or point is not None else 0.6 * params.max_v
        fx, fy = dx / d * gain, dy / d * gain
    sx, sy = _separation(pose, neighbors, params.gather_sep_radius, params.w_sep, params)
    fx, fy = clip_vec(fx + sx, fy + sy, params.max_v)
    ox, oy = _obstacle_term(pose, world_obstacles, params)
    return clip_vec(fx + ox, fy + oy, params.max_v)


def explore_velocity(pose: Pose2D, neighbors: list[Neighbor], world_obstacles, params: SwarmParams, t: float = 0.0, phase: float = 0.0):
    """Éclaireur : avance en serpentant doucement (évite de tourner en rond le long des murs) pour retrouver les robots perdus."""
    heading = pose.yaw + 0.6 * math.sin(0.35 * t + phase)
    fx, fy = params.search_speed * params.max_v * math.cos(heading), params.search_speed * params.max_v * math.sin(heading)
    sx, sy = _separation(pose, neighbors, params.gather_sep_radius, params.w_sep, params)
    ox, oy = _obstacle_term(pose, world_obstacles, params)
    return clip_vec(fx + sx + ox, fy + sy + oy, params.max_v)


def scatter_velocity(pose: Pose2D, neighbors: list[Neighbor], world_obstacles, params: SwarmParams):
    """Dispersion : chaque robot s'éloigne des voisins qu'il entend ; s'arrête quand plus personne n'est à portée."""
    fx = fy = 0.0
    for n in neighbors:
        d = math.hypot(pose.x - n.x, pose.y - n.y)
        if 1e-6 < d < params.scatter_range:
            s = params.scatter_gain * params.max_v * (params.scatter_range - d) / params.scatter_range
            fx, fy = fx + (pose.x - n.x) / d * s, fy + (pose.y - n.y) / d * s
    fx, fy = clip_vec(fx, fy, params.max_v)
    if math.hypot(fx, fy) < 0.02:
        fx = fy = 0.0
    ox, oy = _obstacle_term(pose, world_obstacles, params)
    return clip_vec(fx + ox, fy + oy, params.max_v)


def velocity_to_cmd(vx: float, vy: float, yaw: float, blocked: bool, params: SwarmParams):
    """Convertit un vecteur vitesse en (v, w) pour un robot à 2 roues (unicycle)."""
    speed = math.hypot(vx, vy)
    if speed < 1e-3:
        return 0.0, 0.0
    err = wrap(math.atan2(vy, vx) - yaw)
    w = max(-params.max_w, min(params.max_w, params.k_heading * err))
    v = 0.0 if blocked else min(params.max_v, speed * max(0.0, math.cos(err)))
    return v, w


def leader_goal(pose: Pose2D, waypoints, wp_index: int, params: SwarmParams):
    """Retourne (but, nouvel_index). Le compteur ne fait que croître (on le partage dans les balises)."""
    if not waypoints:
        return None, wp_index
    target = waypoints[wp_index % len(waypoints)]
    if math.hypot(target[0] - pose.x, target[1] - pose.y) < params.goal_tol:
        wp_index += 1
        target = waypoints[wp_index % len(waypoints)]
    return target, wp_index


def slot_offset(rank: int, spacing: float):
    """Position (arrière, latéral) du suiveur n°rank dans la formation en V du leader."""
    pair = rank // 2 + 1
    side = 1.0 if rank % 2 == 0 else -1.0
    return 0.9 * pair * spacing, side * pair * spacing


def formation_goal(leader: Neighbor | None, rank: int, params: SwarmParams):
    """Emplacement du suiveur dans le repère du leader (orienté selon sa vitesse, sinon son cap)."""
    if leader is None:
        return None
    heading = math.atan2(leader.vy, leader.vx) if math.hypot(leader.vx, leader.vy) > 0.04 else leader.yaw
    back, lateral = slot_offset(rank, params.slot_spacing)
    c, s = math.cos(heading), math.sin(heading)
    return leader.x - c * back - s * lateral, leader.y - s * back + c * lateral


def leader_wait_factor(leader_pose: Pose2D, followers: list[Neighbor], params: SwarmParams) -> float:
    """1 = plein régime ; 0 = on attend le groupe. Dépend du suiveur le plus éloigné."""
    if not followers:
        return 1.0
    far = max(math.hypot(f.x - leader_pose.x, f.y - leader_pose.y) for f in followers)
    return max(0.0, min(1.0, (params.wait_far - far) / (params.wait_far - params.wait_near)))
