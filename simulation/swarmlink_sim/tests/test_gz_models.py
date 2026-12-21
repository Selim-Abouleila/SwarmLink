import os
from pathlib import Path
from xml.etree import ElementTree

import pytest
import yaml

from swarmlink_sim import gz_models

CANDIDATES = [os.environ.get("TB3_MODEL_SDF", "")]
for prefix in os.environ.get("AMENT_PREFIX_PATH", "/opt/ros/jazzy").split(os.pathsep):
    CANDIDATES.append(Path(prefix) / "share/turtlebot3_gazebo/models/turtlebot3_burger/model.sdf")
OFFICIAL = next((Path(p) for p in CANDIDATES if p and Path(p).exists()), None)


@pytest.mark.skipif(OFFICIAL is None, reason="SDF officiel du Burger introuvable (définir TB3_MODEL_SDF)")
def test_every_robot_topic_is_namespaced():
    sdf = gz_models.robot_sdf(OFFICIAL.read_text(encoding="utf-8"), "robot_02")
    root = ElementTree.fromstring(sdf)
    topics = [e.text for e in root.iter() if e.tag in ("topic", "odom_topic", "tf_topic")]
    assert topics and all(t.startswith("/robot_02/") for t in topics)
    assert root.find("model").attrib["name"] == "robot_02"


def test_unexpected_sdf_fails_loudly():
    with pytest.raises(ValueError):
        gz_models.robot_sdf("<sdf><model name=\"x\"/></sdf>", "robot_01")


def test_bridge_has_cmd_vel_as_twiststamped_and_one_clock():
    entries = yaml.safe_load(gz_models.bridge_yaml(["robot_01", "robot_02"]))
    assert sum(e["ros_topic_name"] == "clock" for e in entries) == 1
    cmd = [e for e in entries if e["ros_topic_name"].endswith("cmd_vel")]
    assert len(cmd) == 2 and all(e["ros_type_name"] == "geometry_msgs/msg/TwistStamped" and e["direction"] == "ROS_TO_GZ" for e in cmd)


def test_ros_names_have_no_hyphen_and_world_is_xml():
    assert gz_models.ros_name("robot-01") == "robot_01"
    ElementTree.fromstring(gz_models.world_sdf())


def test_spawn_poses_are_free_of_obstacles():
    from swarmlink_sim.world import World
    w = World()
    for x, y, _ in gz_models.spawn_poses(8):
        assert abs(x) < w.half_x - 0.3 and abs(y) < w.half_y - 0.3
        assert all(((x - cx) ** 2 + (y - cy) ** 2) ** 0.5 > r + 0.4 for cx, cy, r in w.pillars)


@pytest.mark.skipif(OFFICIAL is None, reason="SDF officiel du Burger introuvable (définir TB3_MODEL_SDF)")
def test_each_robot_publishes_world_ground_truth_on_its_own_topic():
    sdf = gz_models.robot_sdf(OFFICIAL.read_text(encoding="utf-8"), "robot_04")
    root = ElementTree.fromstring(sdf)
    plugin = [p for p in root.iter("plugin") if p.attrib.get("filename") == "gz-sim-odometry-publisher-system"]
    assert len(plugin) == 1
    assert plugin[0].findtext("odom_frame") == "world" and plugin[0].findtext("odom_topic") == "/robot_04/ground_truth"
    entries = yaml.safe_load(gz_models.bridge_yaml(["robot_04"]))
    assert any(e["ros_topic_name"] == "/robot_04/ground_truth" and e["direction"] == "GZ_TO_ROS" for e in entries)
