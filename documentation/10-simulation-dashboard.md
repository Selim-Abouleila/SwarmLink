# Document 10 - Read the simulation dashboard

Select **Simulation**. Choose [Local 2D](11-local-simulation.md) to run the robots here or [External Gazebo](09-run-gazebo.md) to receive them from Gazebo. Both send position, direction, speed and LiDAR twice a second. Battery is unavailable.

Switching changes only this tab. Try opening a second tab on **Real Life**. Each feed has its own runs, counters and exports. The **Start**, **Pause**, **Stop**, **Crash** and **Recover** buttons only control Local 2D.

## Read the map

| Gather | Scatter |
| --- | --- |
| ![The five arrows cluster together on the dashboard](images/gathering_test/gather-dashboard.png) | ![The five arrows spread out across the dashboard](images/scattering_test/scatter-dashboard.png) |

Each arrow shows a robot and the direction it faces. **LiDAR: all robots** shows or hides all scans on the map. Select a robot card to see just its scan in the lower panel.

Local 2D shows the walls and five pillars. Gazebo uses a shared map called `gazebo-arena`. By default, Gazebo gives exact positions. Add `localization:=odom` to estimate positions from wheel movement. The estimate can drift when wheels slip. **Rotate 180°** is only available on the physical feed.

## Try a Gazebo crash and recovery

Start in patrol mode while the robots are close together. In Terminal 2, stop Robot 01.

```bash
ros2 run swarmlink_sim fault crash robot-01
```

Wait a few simulation seconds. Robot 01 stops moving and sending radio messages. The others can choose a new leader. **Robot 01 may still show Online** because its sensor data comes from a separate program.

Bring it back with this command.

```bash
ros2 run swarmlink_sim fault recover robot-01
```

In **Event stream**, tick **Only decisions and faults** to keep changes visible. Use **Export → Download CSV** to review all events from this run in the current dashboard session.

| Event | Meaning |
| --- | --- |
| `message_sent` and `message_received` | A robot sent a radio message or another robot received it. |
| `fault_injected` | We started the crash. |
| `fault_detected` | A neighbour stopped hearing the robot. |
| `decision` | A robot changed its leader or movement mode. |
| `fault_ended` | We ended the crash. |
| `recovered` | A neighbour heard the robot again. |

**Experiment evidence** shows message delivery, delay and time to detect or recover from a fault. By default, SwarmLink tracks one in four radio messages. Local 2D uses simulation time. Gazebo events use the computer clock, so a slow Gazebo run can make delays look longer.
