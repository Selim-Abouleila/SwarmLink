"""Détection de pannes par balises + élection de leader déterministe (plus petit ID vivant)."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Change:
    lost: list[str] = field(default_factory=list)
    found: list[str] = field(default_factory=list)
    leader: tuple[str, str] | None = None  # (ancien, nouveau)


class Membership:
    def __init__(self, self_id: str, timeout_s: float = 2.0):
        self.self_id, self.timeout_s = self_id, timeout_s
        self.last_heard: dict[str, float] = {}
        self._alive: set[str] = set()
        self._leader = self_id

    def heard(self, robot_id: str, now: float) -> None:
        if robot_id != self.self_id:
            self.last_heard[robot_id] = now

    def alive_ids(self, now: float) -> list[str]:
        return sorted({self.self_id, *(r for r, t in self.last_heard.items() if now - t <= self.timeout_s)})

    def leader(self, now: float) -> str:
        return self.alive_ids(now)[0]

    def update(self, now: float) -> Change:
        alive = set(self.alive_ids(now)) - {self.self_id}
        change = Change(lost=sorted(self._alive - alive), found=sorted(alive - self._alive))
        self._alive = alive
        new_leader = self.leader(now)
        if new_leader != self._leader:
            change.leader, self._leader = (self._leader, new_leader), new_leader
        return change
