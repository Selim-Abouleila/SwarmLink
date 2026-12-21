# Document 08 - How the swarm works

We use virtual TurtleBot3 Burgers to test how robots move as a group. Each robot decides where to go using its position, its laser scan (LiDAR) and messages from nearby robots.

We use the same movement rules in two tools. **Local 2D** runs on the dashboard or in a terminal. **Gazebo** shows the robots in a 3D arena and sends their readings to SwarmLink.

## How the robots move

The arena is 8 m long and 6 m wide, with five pillars. LiDAR helps each robot spot walls and obstacles. If something gets too close in front, the robot stops moving forward.

| Mode | What the robots do |
| --- | --- |
| Patrol | The leader follows a route and slows down for robots that fall behind. The others try to form a V. |
| Gather | Robots move towards the centre of their group or a meeting point we choose. |
| Scatter | Robots spread out until they can no longer hear nearby robots. |

| Gather in Gazebo | Scatter in Gazebo |
| --- | --- |
| ![Five robots close together near a wall](images/gathering_test/gather-gazebo.png) | ![Five robots spread around the pillars](images/scattering_test/scatter-gazebo.png) |

## How they choose a leader

Four times a second, each robot shares its position, speed, leader and mode by radio. The default range is 3.5 m. Messages take 20–40 ms to travel. About 5% get lost at close range, and more get lost near the limit.

Each robot compares its own ID with the IDs it hears and picks the lowest one as leader. After two seconds of silence, it treats a neighbour as missing. If the robots move out of radio range, two groups can end up with different leaders.

## Try a quick test without Gazebo

Start in the project folder with Python and NumPy installed. On Linux, use `python3` if needed.

```sh
cd simulation/swarmlink_sim
python -m swarmlink_sim.harness --robots 5 --duration 60 --crash robot-01@20:40 --seed 0
```

Robot 01 stops at 20 seconds and restarts at 40 seconds. In our test, the other four robots chose Robot 02 at 21.9 seconds and switched back to Robot 01 at 40.1 seconds. The simulator counted zero collisions in that run.

This command prints results in the terminal. To watch the same 2D model on the dashboard, follow [Document 11](11-local-simulation.md). For the 3D version, see [Document 09](09-run-gazebo.md).
