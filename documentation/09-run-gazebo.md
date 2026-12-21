# Document 09 - Run Gazebo with SwarmLink

Use this guide if you have a computer running Gazebo. For a test on Windows without Gazebo, use [Local 2D](11-local-simulation.md).

## On the dashboard laptop

1. Open **Start Dashboard.exe** and select **Simulation → External Gazebo**.
2. The launcher creates `data-engineering/.runtime/simulation-keys.json` once. Copy only this private file to the Gazebo computer as `~/swarmlink-sim-keys.json`. Back up any existing file first. Keep the physical robot keys on the laptop.
3. Use `ipconfig` to find the laptop address that the Gazebo computer can reach. Both computers need a working network connection to each other.

## On the Gazebo computer

Use Ubuntu 24.04, either directly or through WSL2. The commands assume the project is in `~/SwarmLink` on Linux.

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

Set up the Python environment for the agents once.

```bash
cd ~/SwarmLink/data-engineering
/usr/bin/python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install -e .
```

## Terminal 1 — Start the robots

Replace `LAPTOP_IP` with the dashboard address. Check that the reply lists `"gazebo":true`. Only one collector needs to run.

```bash
export DASHBOARD=http://LAPTOP_IP:8765
curl --max-time 5 "$DASHBOARD/api/health"
source /opt/ros/jazzy/setup.bash
source ~/swarm_ws/install/setup.bash
ros2 launch swarmlink_sim swarm.launch.py n:=5 collector:="$DASHBOARD/gazebo"
```

On the laptop, leave **Latest run** selected. Look for five robot cards and the shared map. If no data arrives, check the address, the `/gazebo` suffix and the simulation keys.

The launch script supports 2–8 robots. The default simulation key file covers all eight. To test a weaker radio connection, add `range_m:=2.0 loss:=0.2` to the launch command.

## Terminal 2 — Change the movement

Load ROS in this terminal too. Try one mode at a time and watch the robots move.

```bash
source /opt/ros/jazzy/setup.bash
source ~/swarm_ws/install/setup.bash
ros2 run swarmlink_sim mode scatter
```

Run `ros2 run swarmlink_sim mode gather` to bring them together. Add `0.9 0.0` after `gather` to pick a meeting point in metres. Use `ros2 run swarmlink_sim mode patrol` to resume the route.

Try the [crash test in Document 10](10-simulation-dashboard.md). To stop Gazebo, press **Ctrl+C** in Terminal 1. The dashboard can keep collecting from the other feeds.
