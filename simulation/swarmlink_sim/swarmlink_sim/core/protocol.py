"""Format des messages radio échangés entre robots (JSON dans un std_msgs/String)."""
from __future__ import annotations

import json
import math
from typing import Any

BEACON = "beacon"
MODES = ("patrol", "gather", "scatter")
MAX_BYTES = 2048


def encode(message: dict[str, Any]) -> str:
    return json.dumps(message, separators=(",", ":"), allow_nan=False)


def size_bytes(text: str) -> int:
    return len(text.encode("utf-8"))


def decode(text: str) -> dict[str, Any] | None:
    """Retourne None pour tout message invalide : un robot ne plante jamais sur un paquet reçu."""
    if len(text) > MAX_BYTES:
        return None
    try:
        msg = json.loads(text)
    except (ValueError, TypeError):
        return None
    if not isinstance(msg, dict) or not isinstance(msg.get("id"), str) or not isinstance(msg.get("sender"), str):
        return None
    if msg.get("type") == BEACON:
        pos, vel = msg.get("pos"), msg.get("vel")
        for vec in (pos, vel):
            if not (isinstance(vec, list) and len(vec) == 2 and all(isinstance(v, (int, float)) and math.isfinite(v) for v in vec)):
                return None
        if not isinstance(msg.get("wp"), int) or not isinstance(msg.get("leader"), str):
            return None
        if "mode" in msg and (msg["mode"] not in MODES or not isinstance(msg.get("mseq"), int)):
            return None
        mpt = msg.get("mpt")
        if mpt is not None and not (isinstance(mpt, list) and len(mpt) == 2 and all(isinstance(v, (int, float)) and math.isfinite(v) for v in mpt)):
            return None
    return msg


def make_beacon(msg_id: str, sender: str, t: float, pos, yaw: float, vel, leader: str, wp: int, trace: bool,
                mode: str = "patrol", mseq: int = 0, mpt=None) -> dict[str, Any]:
    return {"id": msg_id, "type": BEACON, "sender": sender, "t": round(t, 3),
            "pos": [round(pos[0], 3), round(pos[1], 3)], "yaw": round(yaw, 3),
            "vel": [round(vel[0], 3), round(vel[1], 3)], "leader": leader, "wp": int(wp), "trace": bool(trace),
            "mode": mode, "mseq": int(mseq), "mpt": None if mpt is None else [round(mpt[0], 3), round(mpt[1], 3)]}
