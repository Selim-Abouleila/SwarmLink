"""Modèle de canal radio : portée limitée, pertes, latence. Pas de ROS ici."""
from __future__ import annotations

import math
import random
from dataclasses import dataclass


@dataclass(frozen=True)
class Delivery:
    receiver: str
    deliver_at: float


class RadioChannel:
    def __init__(self, range_m: float = 3.5, loss: float = 0.05, latency_s: float = 0.02,
                 jitter_s: float = 0.02, seed: int | None = None):
        if range_m <= 0 or not 0 <= loss < 1 or latency_s < 0 or jitter_s < 0:
            raise ValueError("paramètres radio invalides")
        self.range_m, self.loss, self.latency_s, self.jitter_s = range_m, loss, latency_s, jitter_s
        self.rng = random.Random(seed)
        self.sent = self.delivered = self.dropped_range = self.dropped_loss = 0

    def delivery_probability(self, distance: float) -> float:
        """Les derniers 20 % de la portée sont de moins en moins fiables (comme une vraie radio)."""
        if distance > self.range_m:
            return 0.0
        fade = 1.0 if distance <= 0.8 * self.range_m else (self.range_m - distance) / (0.2 * self.range_m)
        return (1 - self.loss) * fade

    def route(self, sender_pos, receivers: dict[str, tuple[float, float]], now: float) -> list[Delivery]:
        out = []
        for rid, pos in receivers.items():
            self.sent += 1
            d = math.dist(sender_pos, pos)
            if d > self.range_m:
                self.dropped_range += 1
            elif self.rng.random() >= self.delivery_probability(d):
                self.dropped_loss += 1
            else:
                self.delivered += 1
                out.append(Delivery(rid, now + self.latency_s + self.rng.uniform(0, self.jitter_s)))
        return out
