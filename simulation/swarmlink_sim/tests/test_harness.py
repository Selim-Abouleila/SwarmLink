"""Scénarios complets dans le mini-simulateur (sans ROS)."""
import re

from swarmlink_sim import gz_models, harness
from swarmlink_sim.core.controller import SwarmParams


def test_default_start_matches_gazebo():
    for count in range(2, 9):
        sim = harness.Simulation(count)
        poses = [(r.pose.x, r.pose.y, r.pose.yaw) for r in sim.robots.values()]
        assert poses == gz_models.spawn_poses(count)
        assert all(yaw == 0.0 for _, _, yaw in poses)
        assert all(r.agent.params.max_v == 0.15 for r in sim.robots.values())


def test_custom_speed_limit_is_preserved():
    sim = harness.Simulation(2, params=SwarmParams(max_v=0.1))
    assert all(r.agent.params.max_v == 0.1 for r in sim.robots.values())


def test_five_robots_no_collision_and_keep_together():
    for seed in range(3):
        r = harness.run(n=5, duration=180, seed=seed)
        assert r.collisions == 0
        assert r.min_robot_distance > 0.1 and r.min_obstacle_clearance > 0.1
        assert r.mean_spread < 1.3
        assert r.waypoints_reached >= 1


def test_leader_crash_triggers_detection_and_new_leader_then_recovery():
    r = harness.run(n=5, duration=120, seed=4, faults=[(30, 70, "robot-01")])
    assert r.collisions == 0
    kinds = [(k, rid) for _, rid, k, _ in r.events]
    assert ("fault_injected", "robot-01") in kinds
    det = [(t, p) for t, rid, k, p in r.events if k == "fault_detected" and p["target_id"] == "robot-01"]
    assert len(det) == 4 and 30 < det[0][0] < 36 and all(p["fault_id"] == "crash-robot-01-30" for _, p in det)
    assert any(k == "decision" and p["value"] == "leader=robot-02" for _, _, k, p in r.events)
    assert any(k == "fault_ended" for _, _, k, _ in r.events) and any(k == "recovered" for _, _, k, _ in r.events)
    assert set(r.final_leader.values()) == {"robot-01"}


def test_events_match_swarmlink_contract():
    from swarmlink_data.contracts import Event
    from datetime import datetime, timezone
    from uuid import uuid4
    r = harness.run(n=5, duration=60, seed=1, faults=[(20, 40, "robot-03")])
    seen = set()
    for _, rid, kind, payload in r.events:
        Event(event_id=uuid4(), run_id="t1", robot_id=rid, session_id=uuid4(), sequence=0, source="protocol", kind=kind,
              observed_at=datetime.now(timezone.utc), payload=payload)
        seen.add(kind)
        if kind in ("message_sent", "message_received"):
            assert re.match(r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$", payload["message_id"])
    assert {"message_sent", "message_received", "fault_injected", "fault_detected", "decision"} <= seen


def _final(o):
    return o.series[-1]


def test_scatter_spreads_the_swarm_without_collision():
    r = harness.run(n=5, duration=120, seed=0, modes=[(2, "scatter", None, None)])
    assert r.collisions == 0 and _final(r)[2] > 2.5          # distance moyenne au plus proche voisin


def test_order_given_to_one_robot_reaches_everyone_through_beacons():
    r = harness.run(n=5, duration=40, seed=1, modes=[(5, "scatter", None, ["robot-05"])])
    assert set(r.final_modes.values()) == {"scatter"}
    times = [t for t, _, k, p in r.events if k == "decision" and p["value"] == "mode=scatter"]
    assert len(times) == 5 and max(times) - min(times) < 1.0


def test_gather_from_scattered_positions_with_connected_radio():
    ok = 0
    for seed in range(4):
        r = harness.run(n=5, duration=240, seed=seed, layout="scattered", modes=[(2, "gather", None, None)])
        assert r.collisions == 0
        ok += _final(r)[1] < 1.6
    assert ok >= 3


def test_gather_at_rendezvous_point_always_works():
    for seed in range(3):
        r = harness.run(n=5, duration=150, seed=seed, layout="scattered", modes=[(2, "gather", (0.9, 0.0), None)])
        assert r.collisions == 0 and _final(r)[1] < 1.3


def test_patrol_returns_after_scatter_and_gather_sequence():
    r = harness.run(n=5, duration=260, seed=2, modes=[(20, "scatter", None, None), (100, "gather", None, None), (200, "patrol", None, None)])
    assert r.collisions == 0 and set(r.final_modes.values()) == {"patrol"}
