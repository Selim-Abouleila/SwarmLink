"""Géométrie de l'arène partagée par le mini-simulateur et le monde Gazebo (sans dépendance)."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class World:
    half_x: float = 4.0
    half_y: float = 3.0
    pillars: list[tuple[float, float, float]] = field(default_factory=lambda: [
        (0.0, 0.0, 0.25), (-1.6, 1.2, 0.20), (1.6, -1.2, 0.20), (-1.2, -1.4, 0.20), (1.2, 1.4, 0.20)])

    def walls(self):
        hx, hy = self.half_x, self.half_y
        return [((-hx, -hy), (hx, -hy)), ((hx, -hy), (hx, hy)), ((hx, hy), (-hx, hy)), ((-hx, hy), (-hx, -hy))]
