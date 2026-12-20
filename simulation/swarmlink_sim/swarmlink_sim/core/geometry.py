"""Petites fonctions géométriques 2D, sans dépendance (utilisables sans ROS)."""
from __future__ import annotations

import math
from dataclasses import dataclass


def wrap(angle: float) -> float:
    """Ramène un angle dans ]-pi, pi]."""
    return math.atan2(math.sin(angle), math.cos(angle))


def clip_vec(x: float, y: float, limit: float) -> tuple[float, float]:
    n = math.hypot(x, y)
    return (x, y) if n <= limit or n == 0 else (x * limit / n, y * limit / n)


@dataclass(frozen=True)
class Pose2D:
    x: float
    y: float
    yaw: float


def odom_to_world(odom: Pose2D, origin: Pose2D) -> Pose2D:
    """Gazebo démarre l'odométrie à (0,0,0) au point d'apparition du robot.

    `origin` est la pose d'apparition dans le monde : on s'en sert pour que tous
    les robots parlent dans le même repère (la « carte » commune de la simulation).
    """
    c, s = math.cos(origin.yaw), math.sin(origin.yaw)
    return Pose2D(origin.x + c * odom.x - s * odom.y,
                  origin.y + s * odom.x + c * odom.y,
                  wrap(origin.yaw + odom.yaw))
