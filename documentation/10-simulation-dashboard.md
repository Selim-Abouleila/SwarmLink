# Document 10 - Read the simulation dashboard

After you [start Gazebo](09-run-gazebo.md), each simulated robot sends its position, direction, speed and LiDAR readings to SwarmLink twice a second. Battery stays blank because the simulation sends no battery readings.

Gazebo and physical robots both use **LIVE COLLECTOR**. Look for `gazebo-sim` in **Experiment evidence** to identify a Gazebo run. There is no source switch on the dashboard yet. The separate `--demo` option generates sample data.

## Read the map

| Gather | Scatter |
| --- | --- |
| ![The five arrows cluster together on the dashboard](images/gathering_test/gather-dashboard.png) | ![The five arrows spread out across the dashboard](images/scattering_test/scatter-dashboard.png) |

Each arrow shows a robot and the direction it faces. **LiDAR: all robots** shows or hides all scans on the map. Select a robot card to see just its scan in the lower panel.

All robots share one map called `gazebo-arena`. By default, Gazebo gives their exact positions. Add `localization:=odom` to the launch command to estimate positions from wheel movement instead. The estimate can drift when the wheels slip. Gazebo already gives the correct heading, so the 180° flip for physical Robot 01 is off.

## Try a crash and recovery

Start in patrol mode while the robots are close together. In Terminal 3, stop Robot 01.

```bash
ros2 run swarmlink_sim fault crash robot-01
```

Wait a few simulation seconds. Robot 01 stops moving and sending radio messages. The others can choose a new leader. **Robot 01 may still show Online** because its sensor data comes from a separate program.

Bring it back with this command.

```bash
ros2 run swarmlink_sim fault recover robot-01
```

Check **Event stream** for recent events. Use **Export → CSV** to review the whole run from this dashboard session.

| Event | Meaning |
| --- | --- |
| `message_sent` and `message_received` | A robot sent a radio message or another robot received it. |
| `fault_injected` | We started the crash. |
| `fault_detected` | A neighbour stopped hearing the robot. |
| `decision` | A robot changed its leader or movement mode. |
| `fault_ended` | We ended the crash. |
| `recovered` | A neighbour heard the robot again. |

**Experiment evidence** shows message delivery, delay and time to detect or recover from a fault. By default, SwarmLink tracks one in four radio messages. The dashboard measures elapsed time using the computer's clock, so a slow Gazebo run can make delays look longer.
