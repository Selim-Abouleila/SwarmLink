"""Run the team's 2D swarm at wall-clock speed and record its observations."""
from __future__ import annotations

import logging
import math
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .store import Store

# The simulation package lives in the same checkout. No ROS workspace is needed.
simulation_dir = Path(__file__).resolve().parents[2] / "simulation" / "swarmlink_sim"
if simulation_dir.is_dir() and str(simulation_dir) not in sys.path:
    sys.path.insert(0, str(simulation_dir))

from swarmlink_sim.core.protocol import MODES
from swarmlink_sim.harness import DT, N_RAYS, RANGE_MAX, RANGE_MIN, Simulation, SimRobot
from swarmlink_sim.world import World

MAP_ID = "local-2d-arena"
SAMPLE_TICKS = round(0.5 / DT)


def telemetry(robot: SimRobot, now: float) -> dict:
    """Keep 120 evenly spaced rays, as in the Gazebo launcher."""
    stride = math.ceil(N_RAYS / 120)
    ranges = [distance if math.isfinite(distance) else None for distance in robot.ranges[::stride]]
    return {
        "pose": {"x_m": robot.pose.x, "y_m": robot.pose.y, "yaw_rad": robot.pose.yaw,
                 "frame_id": MAP_ID, "map_id": MAP_ID},
        "linear_m_s": robot.v, "angular_rad_s": robot.w,
        "scan": {"angle_min_rad": 0.0, "angle_increment_rad": math.tau * stride / N_RAYS,
                 "range_min_m": RANGE_MIN, "range_max_m": RANGE_MAX,
                 "original_count": N_RAYS, "ranges_m": ranges, "stamp_s": robot.scan_time},
        "topic_age_s": {"odom": 0.0, "scan": now - robot.scan_time, "battery": None},
    }


class LocalSimulation:
    """One clock for all tabs. Commands and writes finish between physics steps."""

    def __init__(self, store: Store):
        if store.environment != "local":
            raise ValueError("Local 2D requires its own simulation store")
        self.store = store
        self.world = World()
        self.sim = None
        self.status = "idle"
        self.run_id = None
        self.mode = "patrol"
        self.error = None
        self._closed = False
        self._condition = threading.Condition()
        self._worker = threading.Thread(target=self._run, name="local-2d", daemon=True)
        self._worker.start()

    def snapshot(self, run_id: str | None = None) -> dict:
        # Another tab may stop or start a run. Keep its controls and readings together.
        with self._condition:
            data = self.store.snapshot(run_id)
            data["simulation"] = self.state()
            return data

    def state(self) -> dict:
        with self._condition:
            robots = self.sim.robots if self.sim else {}
            return {
                "status": self.status, "run_id": self.run_id, "robots": len(robots) if robots else 5,
                "mode": self.mode, "time_s": round(self.sim.now, 2) if self.sim else 0.0,
                "crashed": [rid for rid, robot in robots.items() if robot.agent.crashed],
                "arena": {"half_x": self.world.half_x, "half_y": self.world.half_y,
                          "pillars": [list(pillar) for pillar in self.world.pillars]},
                "error": self.error,
            }

    def command(self, action: str, *, robots=None, mode=None, robot_id=None, run_id=None) -> dict:
        if action not in ("start", "pause", "resume", "stop", "mode", "crash", "recover"):
            raise ValueError("Unknown simulation action")
        if robots is not None and (action != "start" or type(robots) is not int or not 2 <= robots <= 8):
            raise ValueError("Start a simulation with 2 to 8 robots")
        if mode is not None and action not in ("start", "mode"):
            raise ValueError("Set the mode with start or mode")
        if (mode is not None or action == "mode") and mode not in MODES:
            raise ValueError("Choose patrol, gather or scatter")
        if robot_id is not None and action not in ("crash", "recover"):
            raise ValueError("Choose a robot only for crash or recover")

        with self._condition:
            if self._closed:
                raise RuntimeError("The simulation is shutting down")
            if run_id is not None and run_id != self.run_id:
                raise RuntimeError("The simulation changed. Check the latest run before trying again.")
            if action == "start":
                if self.status in ("running", "paused"):
                    raise RuntimeError("Stop the current simulation first")
                self._start(robots or 5, mode or "patrol")
            elif action == "stop" and self.status in ("running", "paused"):
                self.status = "stopped"
            elif action == "resume" and self.status == "paused":
                self.status = "running"
                self._next_tick = time.monotonic() + DT
            elif self.status != "running" or action == "resume":
                raise RuntimeError(f"Cannot {action} while the simulation is {self.status}")
            elif action == "pause":
                self.status = "paused"
            elif action == "mode":
                self.mode = mode
                self._mode_seq += 1
                self._write(self.sim.set_mode(mode, self._mode_seq))
            else:
                self._fault(action, robot_id)
            self._condition.notify()
            return self.state()

    def _start(self, count, mode):
        self.sim = Simulation(count, seed=0, world=self.world)
        self.run_id = f"2d-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-{uuid4().hex[:8]}"
        self._sessions = {rid: str(uuid4()) for rid in self.sim.robots}
        self._sequences = dict.fromkeys(self.sim.robots, 0)
        self._mode_seq = 1
        self.mode = mode
        self.error = None
        self._step(self.sim.set_mode(mode, self._mode_seq))
        self._next_tick = time.monotonic() + DT
        self.status = "running"

    def _fault(self, action, robot_id):
        if not isinstance(robot_id, str) or robot_id not in self.sim.robots:
            raise ValueError("Select a robot in this simulation")
        crashed = self.sim.robots[robot_id].agent.crashed
        if action == "crash":
            if crashed:
                raise RuntimeError("This robot has already crashed")
            self._write(self.sim.crash(robot_id, f"crash-{robot_id}-{uuid4().hex[:12]}"))
        else:
            if not crashed:
                raise RuntimeError("This robot has not crashed")
            self._write(self.sim.recover(robot_id))

    def _step(self, events=None):
        changes, _ = self.sim.step()
        if events:
            changes = events + changes
        if (self.sim.ticks - 1) % SAMPLE_TICKS == 0:
            for rid, robot in self.sim.robots.items():
                changes.append((self.sim.now, rid, "telemetry", telemetry(robot, self.sim.now)))
        if changes:
            self._write(changes)

    def _write(self, events):
        stamp = datetime.now(timezone.utc).isoformat()
        batch = []
        for t, rid, kind, payload in events:
            batch.append({
                "schema_version": 1, "event_id": str(uuid4()), "run_id": self.run_id,
                "robot_id": rid, "session_id": self._sessions[rid], "sequence": self._sequences[rid],
                "source": "simulation", "kind": kind, "scenario": "local-2d",
                "protocol": "swarm-leader-v1", "seed": 0, "payload": payload,
                "observed_at": stamp, "sim_time_s": t,
            })
            self._sequences[rid] += 1
        try:
            for index in range(0, len(batch), 100):
                receipts = self.store.ingest_batch(batch[index:index + 100])
                for receipt in receipts:
                    if receipt["status"] == "rejected":
                        raise ValueError(receipt["reason"])
        except Exception as exc:
            logging.exception("Could not save local simulation events")
            self.status = "error"
            self.error = "Unable to record the simulation. Check the dashboard log."
            raise RuntimeError(self.error) from exc

    def _run(self):
        with self._condition:
            while not self._closed:
                if self.status != "running":
                    self._condition.wait()
                    continue
                delay = self._next_tick - time.monotonic()
                if delay > 0:
                    self._condition.wait(delay)
                    continue
                try:
                    self._step()
                except Exception:
                    if self.status != "error":
                        logging.exception("Local 2D simulation stopped")
                        self.status = "error"
                        self.error = "Local 2D stopped unexpectedly. Check the dashboard log."
                self._next_tick += DT
                now = time.monotonic()
                if self._next_tick < now:
                    # Catch up after a snapshot held the store lock, never after a long sleep.
                    self._next_tick = max(self._next_tick, now - 0.25)
                    self._condition.wait(0.001)

    def close(self):
        with self._condition:
            self._closed = True
            if self.status in ("running", "paused"):
                self.status = "stopped"
            self._condition.notify()
        self._worker.join()
