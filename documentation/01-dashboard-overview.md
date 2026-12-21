# Document 01 - SwarmLink dashboard overview

SwarmLink shows where robots are, how fast they move and what their laser sensors (LiDAR) see. You can watch real TurtleBots or run a simulation.

## Open the dashboard

On a new Windows laptop, follow the [Python setup](../data-engineering/README.md#start-the-dashboard) once. Then double-click [Start Dashboard.exe](../data-engineering/Start%20Dashboard.exe) in `data-engineering/`. The dashboard opens in your browser.

**To try it without a robot**, select **Simulation → Local 2D → Start**. Five robots start on patrol. Select a robot card to see its speed and LiDAR scan. Try **Scatter** to spread the robots out, then **Gather** to bring them together.

![Five robots spreading out in Local 2D](images/dashboard-local-2d.png)

## Choose a data source

| View | How it works |
| --- | --- |
| [Real Life](02-live-robot-guide.md) | [Set up each robot](07-new-robot-setup.md) once. Its card appears when it sends readings to the laptop over the network. |
| [Simulation → Local 2D](11-local-simulation.md) | Run 2–8 robots on the laptop without ROS, Docker or Gazebo. You can pause, resume, crash a robot and bring it back. |
| [Simulation → External Gazebo](09-run-gazebo.md) | Start Gazebo on the simulation computer and connect it to the dashboard. Use the Gazebo terminal to change how the robots move. |

Each view has its own runs, counters and exports. Switching views keeps the other sources running. You can open two tabs to watch them side by side.

## Read the dashboard

| Top card | What it means |
| --- | --- |
| Robots online | How many robots sent fresh readings. After six seconds without fresh data, a robot shows as **Stale**. This can happen when you pause Local 2D. |
| Ingestion rate | How many events the laptop accepted per second, averaged over the last 10 seconds. |
| P95 event age | How old events were when they arrived. For example, 200 ms means about 95% arrived within 200 ms. The clocks must agree for this to be useful. |
| Session events | How many unique events this source has recorded since the dashboard started, across all runs. |

- **The fleet** shows each robot's speed and battery level when available. **Motion over time** shows how speed changes.
- **Fleet position** shows each robot's path. Robots appear together when they share the same map. **Rotate 180°** only flips the selected physical robot's arrow on screen.
- **Event stream** lists recent messages. In a simulation, tick **Only decisions and faults** to follow a [leader change after a crash](11-local-simulation.md#test-a-crash).
- **Pipeline health** shows accepted, repeated and rejected messages.
- **Experiment evidence** shows message delivery and how long robots took to detect a fault or recover. Results stay blank until the robots report those events.

## How readings reach the screen

For real robots and Gazebo, a [Python agent](../data-engineering/agents/ros2_agent.py) reads ROS 2 sensor messages. It sends them to the laptop using a separate key for each robot. [Local 2D](../data-engineering/swarmlink_data/local_sim.py) sends readings directly from the simulator.

The [collector](../data-engineering/swarmlink_data/app.py) checks incoming messages. The [storage code](../data-engineering/swarmlink_data/store.py) saves them and counts each event once, even after a retry. The [dashboard](../data-engineering/swarmlink_data/static/app.mjs) updates about once a second.

## Save a run and stop

Choose a run under **Experiment**, then select **Export** for CSV or Parquet. The download includes data from the current session. Select **Return to latest** to control Local 2D again.

**Stop** ends the Local 2D run. **Shut down dashboard** stops all collection and Local 2D. Physical robots and external Gazebo keep running.

Refreshing the page keeps the session. Restarting the dashboard clears the view and keeps the [saved data](05-operations.md#local-data-products) on disk.
