import math

import pytest

from swarmlink_sim.core import protocol
from swarmlink_sim.core.controller import (SwarmParams, front_blocked, leader_goal, scan_to_body_points,
                                           velocity_to_cmd, Neighbor, desired_velocity)
from swarmlink_sim.core.geometry import Pose2D, odom_to_world, wrap
from swarmlink_sim.core.membership import Membership
from swarmlink_sim.core.radio import RadioChannel


def test_odom_to_world_applies_spawn_origin():
    origin = Pose2D(2.0, 1.0, math.pi / 2)
    out = odom_to_world(Pose2D(1.0, 0.0, 0.0), origin)  # 1 m « devant » un robot tourné vers +y
    assert (round(out.x, 6), round(out.y, 6), round(out.yaw, 6)) == (2.0, 2.0, round(math.pi / 2, 6))


def test_scan_ignores_inf_and_out_of_range():
    pts = scan_to_body_points([math.inf, 1.0, 0.05, 3.5, None, float("nan")], 0.0, math.pi / 2, 0.12, 3.5)
    assert len(pts) == 1 and pts[0][0] == pytest.approx(-0.032 + math.cos(math.pi / 2), abs=1e-9)


def test_obstacle_ahead_pushes_back_and_sideways():
    params = SwarmParams()
    pose = Pose2D(0, 0, 0)
    vx, vy = desired_velocity(pose, [], [(0.4, 0.0)], (5.0, 0.0), params)
    assert vx < params.max_v * 0.5          # le but est loin devant mais l'obstacle freine
    assert abs(vy) > 0.02                    # et le robot contourne (swirl)


def test_velocity_to_cmd_turns_in_place_when_goal_behind():
    v, w = velocity_to_cmd(-0.1, 0.0, 0.0, False, SwarmParams())
    assert v == 0 and abs(w) > 0


def test_front_blocked_stops_forward_motion():
    params = SwarmParams()
    assert front_blocked([(0.1, 0.0)], params) and not front_blocked([(0.1, 0.5)], params)
    assert velocity_to_cmd(0.1, 0.0, 0.0, True, params)[0] == 0


def test_cmd_respects_burger_limits():
    params = SwarmParams()
    for vx, vy, yaw in [(1, 0, 0), (0, 1, 0), (-1, -1, 3), (0.2, 0.1, -2)]:
        v, w = velocity_to_cmd(vx, vy, yaw, False, params)
        assert 0 <= v <= 0.22 and abs(w) <= 2.84


def test_waypoint_counter_only_increases():
    params = SwarmParams()
    goal, idx = leader_goal(Pose2D(0, 0, 0), [(0.1, 0), (3, 0)], 0, params)
    assert idx == 1 and goal == (3, 0)


def test_membership_leader_failover_and_return():
    m = Membership("robot-02", timeout_s=2.0)
    for t in (0.0, 0.5):
        m.heard("robot-01", t); m.heard("robot-03", t)
    assert m.update(0.5).leader == ("robot-02", "robot-01")
    m.heard("robot-03", 2.0)
    change = m.update(3.0)
    assert change.lost == ["robot-01"] and change.leader == ("robot-01", "robot-02")
    m.heard("robot-01", 3.2)
    assert m.update(3.2).leader == ("robot-02", "robot-01")


def test_radio_range_and_loss():
    radio = RadioChannel(range_m=3.0, loss=0.0, seed=1)
    out = radio.route((0, 0), {"a": (1, 0), "b": (5, 0)}, 10.0)
    assert [d.receiver for d in out] == ["a"] and out[0].deliver_at >= 10.0
    lossy = RadioChannel(range_m=3.0, loss=0.5, seed=2)
    got = sum(len(lossy.route((0, 0), {"a": (1, 0)}, 0)) for _ in range(2000))
    assert 850 < got < 1150


def test_protocol_rejects_garbage():
    for bad in ["", "not json", "[]", '{"id":1}', '{"id":"x","sender":"r","type":"beacon","pos":[1],"vel":[0,0],"wp":0,"leader":"r"}',
                '{"id":"x","sender":"r","type":"beacon","pos":[NaN,1],"vel":[0,0],"wp":0,"leader":"r"}', "x" * 5000]:
        assert protocol.decode(bad) is None
    good = protocol.make_beacon("a-1", "robot-01", 1.0, (1, 2), 0.1, (0.1, 0), "robot-01", 3, True)
    assert protocol.decode(protocol.encode(good))["wp"] == 3


def test_wrap():
    assert wrap(3 * math.pi) == pytest.approx(math.pi, abs=1e-9) or wrap(3 * math.pi) == pytest.approx(-math.pi, abs=1e-9)


# ---- nouveaux comportements ------------------------------------------------------------------
from swarmlink_sim.core.controller import (formation_goal, gather_velocity, leader_wait_factor, mask_known_robots,
                                           scatter_velocity, slot_offset)


def test_slots_form_a_symmetric_v_behind_the_leader():
    (b0, l0), (b1, l1), (b2, l2) = (slot_offset(k, 0.6) for k in range(3))
    assert l0 > 0 > l1 and b0 == b1 and b2 > b0 and l2 > l0
    leader = Neighbor("robot-01", 0.0, 0.0, 0.1, 0.0, 0.0)  # cap +x
    gx, gy = formation_goal(leader, 0, SwarmParams())
    assert gx < 0 and gy > 0


def test_leader_waits_for_stragglers():
    p = SwarmParams()
    near = [Neighbor("a", -0.5, 0, 0, 0)]
    far = [Neighbor("a", -0.5, 0, 0, 0), Neighbor("b", -3.0, 0, 0, 0)]
    assert leader_wait_factor(Pose2D(0, 0, 0), near, p) == 1.0
    assert leader_wait_factor(Pose2D(0, 0, 0), far, p) == 0.0


def test_known_robots_are_masked_from_lidar_but_walls_are_not():
    pts = [(1.0, 0.0), (1.1, 0.05), (3.0, 0.0)]
    kept = mask_known_robots(pts, [Neighbor("r", 1.05, 0.0, 0, 0)], 0.26)
    assert kept == [(3.0, 0.0)]


def test_gather_moves_toward_centroid_and_scatter_away():
    p = SwarmParams()
    nbs = [Neighbor("a", 2.0, 0.0, 0, 0), Neighbor("b", 2.0, 1.0, 0, 0)]
    gx, _ = gather_velocity(Pose2D(0, 0, 0), nbs, [], None, p)
    sx, _ = scatter_velocity(Pose2D(0, 0, 0), nbs, [], p)
    assert gx > 0.05 and sx < -0.05


def test_scatter_stops_when_nobody_is_in_range():
    assert scatter_velocity(Pose2D(0, 0, 0), [Neighbor("a", 9.0, 0.0, 0, 0)], [], SwarmParams()) == (0.0, 0.0)


def test_mode_sequence_numbers_prevent_stale_orders():
    from swarmlink_sim.core.agent import SwarmAgent
    a = SwarmAgent("robot-01", ["robot-01", "robot-02"], [(0, 0)])
    assert a.set_mode("scatter", 10)[0][1]["value"] == "mode=scatter"
    assert a.set_mode("gather", 9) == [] and a.mode == "scatter"
    assert a.set_mode("nimporte", 11) == [] and a.mode == "scatter"


def test_protocol_rejects_unknown_mode():
    good = protocol.make_beacon("a-1", "robot-01", 1.0, (1, 2), 0.1, (0.1, 0), "robot-01", 3, True, "scatter", 5, (1.0, 2.0))
    assert protocol.decode(protocol.encode(good))["mode"] == "scatter"
    bad = dict(good, mode="rm -rf")
    assert protocol.decode(protocol.encode(bad)) is None
