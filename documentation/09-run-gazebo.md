# Document 09 - Run Gazebo with SwarmLink

This example puts five simulated robots on the dashboard. Use Ubuntu 24.04, either directly or through WSL2 on Windows. The commands assume the project is in `~/SwarmLink` on Linux.

You need ROS 2 Jazzy, Gazebo Harmonic, the ROS–Gazebo bridge, TurtleBot3 Gazebo, `colcon` and Python with `venv`. The [simulation README](../simulation/README.md) lists the installation commands.

## First setup

Build the simulation once in a new ROS workspace.

```bash
source /opt/ros/jazzy/setup.bash
mkdir -p ~/swarm_ws/src
ln -s ~/SwarmLink/simulation/swarmlink_sim ~/swarm_ws/src/swarmlink_sim
cd ~/swarm_ws
colcon build --symlink-install --packages-select swarmlink_sim
```

Set up the dashboard in Linux and create separate keys for the five simulated robots. If you already have this environment and key file, skip this step.

```bash
cd ~/SwarmLink/data-engineering
/usr/bin/python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m swarmlink_data keys --robots 5 --output ~/swarmlink-sim-keys.json
```

## Terminal 1 — Start the dashboard

If another dashboard is using port 8765, click **Shut down dashboard** first. This command saves simulation data in its own folder and turns off network discovery.

```bash
cd ~/SwarmLink/data-engineering
.venv/bin/python -m swarmlink_data serve --robots 5 \
  --keys ~/swarmlink-sim-keys.json --discovery-port 0 --data .runtime/sim
```

## Terminal 2 — Start the robots

```bash
source /opt/ros/jazzy/setup.bash
source ~/swarm_ws/install/setup.bash
ros2 launch swarmlink_sim swarm.launch.py n:=5
```

Open [the dashboard](http://127.0.0.1:8765) and select **Latest run**. Look for five robot cards and the shared map.

The launch script supports 2–8 robots. Match `--robots` and `n` and give each robot a key. To test a weaker radio connection, add `range_m:=2.0 loss:=0.2` to the launch command.

## Terminal 3 — Change the movement

Load ROS in this terminal too. Try one mode at a time and watch the robots move.

```bash
source /opt/ros/jazzy/setup.bash
source ~/swarm_ws/install/setup.bash
ros2 run swarmlink_sim mode scatter
```

Run `ros2 run swarmlink_sim mode gather` to bring them together. Add `0.9 0.0` after `gather` to pick a meeting point in metres. Use `ros2 run swarmlink_sim mode patrol` to resume the route.

Try the [crash test in Document 10](10-simulation-dashboard.md) while Gazebo is running. To finish, press **Ctrl+C** in Terminal 2, then in Terminal 1.
