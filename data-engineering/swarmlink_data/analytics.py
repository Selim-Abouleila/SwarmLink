"""The same pure functions serve the dashboard, tests, and exported KPIs."""
from __future__ import annotations

import statistics


class ProtocolHistory:
    """Track first delivery per recipient and first detection per fault episode."""

    def __init__(self):
        self.sent = {}
        self.received = {}
        self.faults = {}
        self.detections = {}
        self.endings = {}
        self.recoveries = {}
        self.transmissions = 0
        self.total_bytes = 0

    def add(self, event: dict):
        p, t = event["payload"], event["metric_time"]
        run, robot, kind = event["run_id"], event["robot_id"], event["kind"]
        if kind == "message_sent":
            self.transmissions += 1
            self.total_bytes += p["size_bytes"]
            for recipient in p["recipients"]:
                key = (run, robot, p["message_id"], recipient)
                self.sent[key] = min(t, self.sent.get(key, t))
        elif kind == "message_received" and p["accepted"]:
            key = (run, p["sender_id"], p["message_id"], robot)
            self.received[key] = min(t, self.received.get(key, t))
        elif kind == "fault_injected":
            key = (run, p["fault_id"], p["target_id"])
            self.faults[key] = min(t, self.faults.get(key, t))
        elif kind == "fault_detected":
            key = (run, p["fault_id"], p["target_id"])
            self.detections[key] = min(t, self.detections.get(key, t))
        elif kind == "fault_ended":
            key = (run, p["fault_id"], p["target_id"])
            self.endings[key] = min(t, self.endings.get(key, t))
        elif kind == "recovered":
            key = (run, p["fault_id"], p["target_id"])
            self.recoveries[key] = min(t, self.recoveries.get(key, t))

    def metrics(self) -> dict:
        latencies = []
        unmatched = len(self.received)
        for key, sent_at in self.sent.items():
            received_at = self.received.get(key)
            if received_at is None:
                continue
            unmatched -= 1
            if received_at >= sent_at:
                latencies.append((received_at - sent_at) * 1000)
        detected = [k for k in self.faults if k in self.detections and self.detections[k] >= self.faults[k]]
        delays = [(self.detections[k] - self.faults[k]) * 1000 for k in detected]
        recovery = [(self.recoveries[k] - self.endings[k]) * 1000 for k in self.endings if k in self.recoveries and self.recoveries[k] >= self.endings[k]]
        return {
            "expected_deliveries": len(self.sent), "delivered": len(latencies),
            "delivery_pct": 100 * len(latencies) / len(self.sent) if self.sent else None,
            "delivery_mean_ms": statistics.fmean(latencies) if latencies else None,
            "delivery_median_ms": statistics.median(latencies) if latencies else None,
            "transmissions": self.transmissions, "bytes_sent": self.total_bytes,
            "unmatched_receipts": unmatched,
            "injected_faults": len(self.faults), "detected_faults": len(detected),
            "undetected_faults": len(self.faults) - len(detected),
            "detection_mean_ms": statistics.mean(delays) if delays else None,
            "recovery_mean_ms": statistics.mean(recovery) if recovery else None,
        }


def protocol_metrics(events: list[dict]) -> dict:
    history = ProtocolHistory()
    for event in events:
        history.add(event)
    return history.metrics()


def nearest_obstacle(payload: dict) -> float | None:
    scan = payload.get("scan")
    if not scan:
        return None
    valid = [r for r in scan["ranges_m"] if r is not None]
    return min(valid) if valid else None
