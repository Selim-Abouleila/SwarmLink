"""Lance Gazebo + N TurtleBot3 Burger + canal radio + cerveaux d'essaim (+ agents SwarmLink).

Exemple :
  ros2 launch swarmlink_sim swarm.launch.py n:=5 run_id:=essai-01
"""
import json
import os
import sys
import time
from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (AppendEnvironmentVariable, DeclareLaunchArgument, ExecuteProcess,
                            IncludeLaunchDescription, OpaqueFunction, TimerAction)
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

from swarmlink_sim import gz_models
from swarmlink_sim.world import World

ARGS = {
    "n": ("5", "nombre de robots (2 à 8)"),
    "run_id": ("", "identifiant de l'expérience (défaut : sim-AAAAMMJJ-HHMMSS)"),
    "gui": ("true", "ouvrir la fenêtre Gazebo"),
    "lidar_rays": ("false", "afficher les rayons lidar dans Gazebo"),
    "swarmlink": ("true", "envoyer télémétrie et événements au collecteur SwarmLink"),
    "collector": ("http://127.0.0.1:8765/gazebo", "URL de la collecte Gazebo de SwarmLink"),
    "keys_file": ("~/swarmlink-sim-keys.json", "fichier de clés généré par `python -m swarmlink_data keys`"),
    "swarmlink_dir": ("~/SwarmLink/data-engineering", "dossier data-engineering du dépôt"),
    "localization": ("ground_truth", "pose utilisée par l'essaim et le dashboard : ground_truth (réelle, Gazebo) ou odom (roues)"),
    "range_m": ("3.5", "portée radio (m)"),
    "loss": ("0.05", "probabilité de perte de paquet"),
    "trace_every": ("4", "1 balise sur N est tracée dans SwarmLink"),
}


def launch_setup(context):
    cfg = {k: LaunchConfiguration(k).perform(context) for k in ARGS}
    n = int(cfg["n"])
    if not 2 <= n <= 8:
        raise RuntimeError("n doit être entre 2 et 8")
    run_id = cfg["run_id"] or time.strftime("sim-%Y%m%d-%H%M%S")
    ids = [f"robot-{i:02d}" for i in range(1, n + 1)]
    names = [gz_models.ros_name(r) for r in ids]
    poses = gz_models.spawn_poses(n)
    tb3 = get_package_share_directory("turtlebot3_gazebo")
    ros_gz_sim = get_package_share_directory("ros_gz_sim")
    work = Path(f"/tmp/swarmlink_sim/{run_id}")
    work.mkdir(parents=True, exist_ok=True)
    official = (Path(tb3) / "models/turtlebot3_burger/model.sdf").read_text(encoding="utf-8")
    (work / "world.sdf").write_text(gz_models.world_sdf(World()))
    (work / "bridge.yaml").write_text(gz_models.bridge_yaml(names))
    for name in names:
        (work / f"{name}.sdf").write_text(gz_models.robot_sdf(official, name, cfg["lidar_rays"] == "true"))

    def gz(args):
        return IncludeLaunchDescription(PythonLaunchDescriptionSource(os.path.join(ros_gz_sim, "launch", "gz_sim.launch.py")),
                                        launch_arguments={"gz_args": args, "on_exit_shutdown": "true"}.items())

    actions = [AppendEnvironmentVariable("GZ_SIM_RESOURCE_PATH", os.path.join(tb3, "models")),
               gz(f"-r -s -v2 {work / 'world.sdf'}")]
    if cfg["gui"] == "true":
        actions.append(gz("-g -v2"))
    actions.append(Node(package="ros_gz_bridge", executable="parameter_bridge", output="screen",
                        parameters=[{"config_file": str(work / "bridge.yaml")}]))
    actions.append(TimerAction(period=5.0, actions=[
        Node(package="ros_gz_sim", executable="create", output="screen",
             arguments=["-name", name, "-file", str(work / f"{name}.sdf"), "-x", str(x), "-y", str(y), "-z", "0.01", "-Y", str(yaw)])
        for name, (x, y, yaw) in zip(names, poses)]))
    actions.append(Node(package="swarmlink_sim", executable="radio_node", output="screen",
                        parameters=[{"use_sim_time": True, "robot_ids": ids, "range_m": float(cfg["range_m"]), "loss": float(cfg["loss"])}]))

    if cfg["localization"] not in ("ground_truth", "odom"):
        raise RuntimeError("localization doit valoir ground_truth ou odom")
    truth = cfg["localization"] == "ground_truth"
    use_swarmlink = cfg["swarmlink"] == "true"
    keys, sl_dir = {}, str(Path(cfg["swarmlink_dir"]).expanduser())
    if use_swarmlink:
        keys = json.loads(Path(cfg["keys_file"]).expanduser().read_text())
        missing = [r for r in ids if r not in keys]
        if missing:
            raise RuntimeError(f"clés manquantes pour {missing} : régénère le fichier avec --robots {n}")
    py = Path(sl_dir) / ".venv/bin/python"
    for rid, name, (x, y, yaw) in zip(ids, names, poses):
        params = {"use_sim_time": True, "robot_id": rid, "fleet": ids, "spawn": [x, y, yaw], "run_id": run_id,
                  "trace_every": int(cfg["trace_every"]), "pose_source": cfg["localization"]}
        if use_swarmlink:
            params.update(collector=cfg["collector"], keys_file=cfg["keys_file"], swarmlink_dir=sl_dir,
                          outbox=str(work / f"{name}-protocol.sqlite"))
        actions.append(Node(package="swarmlink_sim", executable="swarm_node", namespace=name, output="screen", parameters=[params]))
        if use_swarmlink:  # télémétrie (pose, lidar) via l'agent officiel de SwarmLink
            actions.append(ExecuteProcess(
                cmd=[str(py if py.exists() else sys.executable), str(Path(sl_dir) / "agents/ros2_agent.py"),
                     "--robot-id", rid, "--run-id", run_id, "--collector", cfg["collector"], "--scenario", "gazebo-sim",
                     "--protocol", "swarm-leader-v1", "--odom-topic", f"/{name}/{'ground_truth' if truth else 'odom'}", "--scan-topic", f"/{name}/scan",
                     "--battery-topic", f"/{name}/battery_state", "--outbox", str(work / f"{name}-telemetry.sqlite"),
                     "--map-id", "gazebo-arena", "--origin", *(["0", "0", "0"] if truth else [str(x), str(y), str(yaw)]), "--fresh-seconds", "5", "--max-rays", "120"],
                additional_env={"SWARMLINK_ROBOT_TOKEN": keys[rid]}, output="log"))
    print(f"[swarmlink_sim] run_id={run_id}  fichiers générés dans {work}")
    return actions


def generate_launch_description():
    return LaunchDescription([DeclareLaunchArgument(k, default_value=v, description=d) for k, (v, d) in ARGS.items()]
                             + [OpaqueFunction(function=launch_setup)])
