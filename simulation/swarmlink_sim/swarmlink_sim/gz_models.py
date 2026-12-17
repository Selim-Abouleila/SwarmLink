"""Génère ce dont Gazebo a besoin pour N TurtleBot3 Burger : un SDF par robot, un monde, un bridge ROS.

Dans la branche Jazzy de turtlebot3_gazebo, les topics du modèle sont globaux (/scan, /cmd_vel, /odom) :
deux robots se marcheraient dessus. On part donc du SDF officiel installé chez toi et on préfixe
chaque topic par le nom du robot. Si ce SDF change de forme, on échoue bruyamment plutôt que de
produire un robot mal câblé.
"""
from __future__ import annotations

import re
from xml.etree import ElementTree

from .world import World


def ros_name(robot_id: str) -> str:
    """Les noms de topics ROS n'acceptent pas « - » : robot-01 -> robot_01."""
    return robot_id.replace("-", "_")


def _sub_exact(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise ValueError(f"SDF TurtleBot3 inattendu : {old!r} trouvé {text.count(old)} fois (attendu 1)")
    return text.replace(old, new)


def robot_sdf(official_sdf: str, name: str, show_lidar_rays: bool = False) -> str:
    sdf = official_sdf.replace("\r\n", "\n")
    sdf = _sub_exact(sdf, '<model name="turtlebot3_burger">', f'<model name="{name}">')
    # IMU inutile pour l'essaim : on retire le capteur (et son coût CPU)
    sdf, n = re.subn(r'<sensor name="tb3_imu" type="imu">.*?</sensor>', "", sdf, flags=re.S)
    if n != 1:
        raise ValueError("SDF TurtleBot3 inattendu : capteur IMU introuvable")
    for topic in ("scan", "cmd_vel", "joint_states"):
        sdf = _sub_exact(sdf, f"<topic>{topic}</topic>", f"<topic>/{name}/{topic}</topic>")
    sdf = _sub_exact(sdf, "<odom_topic>odom</odom_topic>", f"<odom_topic>/{name}/odom</odom_topic>")
    sdf = _sub_exact(sdf, "<frame_id>odom</frame_id>", f"<frame_id>{name}/odom</frame_id>")
    sdf = _sub_exact(sdf, "<child_frame_id>base_footprint</child_frame_id>", f"<child_frame_id>{name}/base_footprint</child_frame_id>")
    sdf = _sub_exact(sdf, "<tf_topic>/tf</tf_topic>", f"<tf_topic>/{name}/tf</tf_topic>")
    sdf = _sub_exact(sdf, "<gz_frame_id>base_scan</gz_frame_id>", f"<gz_frame_id>{name}/base_scan</gz_frame_id>")
    # Vérité terrain : pose réelle du robot dans le monde (repère commun, sans dérive de roues).
    ground_truth = (f"""
    <plugin filename="gz-sim-odometry-publisher-system" name="gz::sim::systems::OdometryPublisher">
      <odom_frame>world</odom_frame>
      <robot_base_frame>{name}/base_footprint</robot_base_frame>
      <dimensions>2</dimensions>
      <odom_publish_frequency>20</odom_publish_frequency>
      <odom_topic>/{name}/ground_truth</odom_topic>
      <tf_topic>/{name}/ground_truth_tf</tf_topic>
    </plugin>
  </model>""")
    sdf = _sub_exact(sdf, "</model>", ground_truth)
    if not show_lidar_rays:
        sdf = _sub_exact(sdf, "<visualize>true</visualize>", "<visualize>false</visualize>")
    ElementTree.fromstring(sdf)  # doit rester du XML valide
    return sdf


def bridge_yaml(names: list[str]) -> str:
    def entry(ros, gz, ros_type, gz_type, direction):
        return (f'- ros_topic_name: "{ros}"\n  gz_topic_name: "{gz}"\n  ros_type_name: "{ros_type}"\n'
                f'  gz_type_name: "{gz_type}"\n  direction: {direction}\n')
    out = [entry("clock", "clock", "rosgraph_msgs/msg/Clock", "gz.msgs.Clock", "GZ_TO_ROS")]
    for n in names:
        out += [entry(f"/{n}/scan", f"/{n}/scan", "sensor_msgs/msg/LaserScan", "gz.msgs.LaserScan", "GZ_TO_ROS"),
                entry(f"/{n}/odom", f"/{n}/odom", "nav_msgs/msg/Odometry", "gz.msgs.Odometry", "GZ_TO_ROS"),
                entry(f"/{n}/ground_truth", f"/{n}/ground_truth", "nav_msgs/msg/Odometry", "gz.msgs.Odometry", "GZ_TO_ROS"),
                # Jazzy : le pont attend un TwistStamped (comme le teleop officiel)
                entry(f"/{n}/cmd_vel", f"/{n}/cmd_vel", "geometry_msgs/msg/TwistStamped", "gz.msgs.Twist", "ROS_TO_GZ")]
    return "\n".join(out)


def world_sdf(world: World | None = None, step: float = 0.004) -> str:
    w = world or World()
    hx, hy, t, h = w.half_x, w.half_y, 0.1, 0.3

    def box(name, x, y, sx, sy):
        return (f'<model name="{name}"><static>true</static><pose>{x} {y} {h / 2} 0 0 0</pose><link name="l">'
                f'<collision name="c"><geometry><box><size>{sx} {sy} {h}</size></box></geometry></collision>'
                f'<visual name="v"><geometry><box><size>{sx} {sy} {h}</size></box></geometry>'
                f'<material><ambient>0.6 0.6 0.65 1</ambient><diffuse>0.6 0.6 0.65 1</diffuse></material></visual></link></model>')

    def pillar(i, x, y, r):
        return (f'<model name="pillar_{i}"><static>true</static><pose>{x} {y} {h / 2} 0 0 0</pose><link name="l">'
                f'<collision name="c"><geometry><cylinder><radius>{r}</radius><length>{h}</length></cylinder></geometry></collision>'
                f'<visual name="v"><geometry><cylinder><radius>{r}</radius><length>{h}</length></cylinder></geometry>'
                f'<material><ambient>0.8 0.35 0.2 1</ambient><diffuse>0.8 0.35 0.2 1</diffuse></material></visual></link></model>')

    walls = [box("wall_s", 0, -hy - t / 2, 2 * hx + 2 * t, t), box("wall_n", 0, hy + t / 2, 2 * hx + 2 * t, t),
             box("wall_w", -hx - t / 2, 0, t, 2 * hy), box("wall_e", hx + t / 2, 0, t, 2 * hy)]
    pillars = [pillar(i, *p) for i, p in enumerate(w.pillars)]
    return f'''<?xml version="1.0"?>
<sdf version="1.8">
  <world name="swarm_arena">
    <physics type="ode">
      <real_time_update_rate>{round(1 / step)}</real_time_update_rate>
      <max_step_size>{step}</max_step_size>
      <real_time_factor>1</real_time_factor>
    </physics>
    <plugin filename="gz-sim-physics-system" name="gz::sim::systems::Physics"/>
    <plugin filename="gz-sim-user-commands-system" name="gz::sim::systems::UserCommands"/>
    <plugin filename="gz-sim-scene-broadcaster-system" name="gz::sim::systems::SceneBroadcaster"/>
    <plugin filename="gz-sim-sensors-system" name="gz::sim::systems::Sensors"><render_engine>ogre2</render_engine></plugin>
    <scene><shadows>false</shadows></scene>
    <light type="directional" name="sun"><cast_shadows>false</cast_shadows><pose>0 0 10 0 0 0</pose>
      <diffuse>0.9 0.9 0.9 1</diffuse><specular>0.2 0.2 0.2 1</specular><direction>-0.4 0.2 -1</direction></light>
    <model name="ground"><static>true</static><link name="l">
      <collision name="c"><geometry><plane><normal>0 0 1</normal><size>{2 * hx + 4} {2 * hy + 4}</size></plane></geometry></collision>
      <visual name="v"><geometry><plane><normal>0 0 1</normal><size>{2 * hx + 4} {2 * hy + 4}</size></plane></geometry>
        <material><ambient>0.85 0.85 0.85 1</ambient><diffuse>0.85 0.85 0.85 1</diffuse></material></visual></link></model>
    {"".join(walls)}
    {"".join(pillars)}
    <gui fullscreen="0"><camera name="user_camera"><pose>0 0 11 0 1.5708 0</pose><view_controller>orbit</view_controller><projection_type>perspective</projection_type></camera></gui>
  </world>
</sdf>
'''


def spawn_poses(n: int):
    """Même colonne de départ que le mini-simulateur : (x, y, yaw)."""
    return [(-3.4 + 0.3 * (i % 2), -1.0 + 0.5 * i, 0.0) for i in range(n)]
