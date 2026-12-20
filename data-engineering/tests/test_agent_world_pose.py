import math

import pytest

from agents.ros2_agent import world_pose


def test_world_pose_identity_without_origin():
    assert world_pose(1.0, 2.0, 0.5, (0, 0, 0)) == pytest.approx((1.0, 2.0, 0.5))


def test_world_pose_places_robot_from_its_spawn_point():
    x, y, yaw = world_pose(1.0, 0.0, 0.0, (-3.4, -1.0, math.pi / 2))
    assert (x, y) == pytest.approx((-3.4, 0.0)) and yaw == pytest.approx(math.pi / 2)


def test_world_pose_wraps_yaw():
    assert abs(world_pose(0, 0, 3.0, (0, 0, 3.0))[2]) <= math.pi
