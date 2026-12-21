<img src="documentation/images/swarmlink-logo.png" alt="SwarmLink logo" width="100">

# SwarmLink

SwarmLink shows live positions, speed and LiDAR readings from real or simulated TurtleBots. Our goal is to run at least four physical robots together. So far, we have tested one TurtleBot3 Burger.

![Five robots running in the SwarmLink Local 2D simulation](documentation/images/dashboard-local-2d.png)

Read the [dashboard overview](documentation/01-dashboard-overview.md) to choose a data source and understand the readings.

## Open the dashboard

On Windows, follow the [Python setup](data-engineering/README.md#start-the-dashboard) once. Then double-click **[Start Dashboard.exe](data-engineering/Start%20Dashboard.exe)** in `data-engineering`.

- **Simulation → Local 2D → Start** runs five robots on your laptop. [Try it without Gazebo](documentation/11-local-simulation.md).
- **Simulation → External Gazebo** shows the swarm running on a [Gazebo computer](documentation/09-run-gazebo.md).
- **Real Life** shows prepared robots on the same reachable network as your laptop.

Switching views leaves each feed running. The red **Shut down dashboard** button stops collection and Local 2D. Physical robots and external Gazebo keep running.

Restarting clears the dashboard and keeps the archive on disk. Refreshing the page keeps the current session.

To add a physical robot, open **[SETUP NEW ROBOT.cmd](data-engineering/SETUP%20NEW%20ROBOT.cmd)** and follow [Document 07](documentation/07-new-robot-setup.md). Once paired, the robot appears when it sends data.

## Architecture

![TurtleBots and Gazebo publish to separate HTTP endpoints. Local 2D runs inside FastAPI. Each feed has its own JSONL and SQLite archive, and the dashboard reads one feed per tab.](documentation/images/swarmlink-architecture.png)

The collector streams live readings over WebSocket and serves CSV and Parquet downloads over HTTP. Open the dashboard on the collector computer to use Local 2D controls or shut it down.

[Full-size PNG](documentation/images/swarmlink-architecture.png) · [Graphviz source](documentation/swarmlink-architecture.dot) · [Storage and API details](documentation/05-operations.md)

## Documentation

| Number | Document | What it explains |
| --- | --- | --- |
| 01 | [Dashboard overview](documentation/01-dashboard-overview.md) | Choose a data source, read the dashboard and export a run. |
| 02 | [Live robot guide](documentation/02-live-robot-guide.md) | Starting, stopping, fresh sessions, and changing networks. |
| 03 | [Robot setup](documentation/03-robot-setup.md) | Preparing each additional robot to send its data. |
| 04 | [Data contract](documentation/04-data-contract.md) | Message fields, units, and validation rules. |
| 05 | [Operations](documentation/05-operations.md) | Storage, exports, retries, recovery, and troubleshooting. |
| 06 | [Validation](documentation/06-validation.md) | Automated checks, physical tests, and remaining checks. |
| 07 | [Set up a new robot](documentation/07-new-robot-setup.md) | Ethernet, Wi-Fi, or USB setup with the guided launcher. |
| 08 | [How the swarm works](documentation/08-swarm-simulation.md) | Patrol, gather, scatter and a quick test without Gazebo. |
| 09 | [Run Gazebo with SwarmLink](documentation/09-run-gazebo.md) | Start five simulated robots and see them on the dashboard. |
| 10 | [Read the simulation dashboard](documentation/10-simulation-dashboard.md) | Read the shared map and test what happens when a robot stops. |
| 11 | [Run Local 2D](documentation/11-local-simulation.md) | Start a swarm on Windows, change its movement and test a crash. |
| 12 | [Why we added Local 2D](documentation/12-why-local-2d.md) | What we can test on a laptop and when we need Gazebo or real robots. |

## Folder structure

| Folder | What you'll find |
| --- | --- |
| [data-engineering/](data-engineering/) | Windows launchers for the dashboard and robot setup |
| ↳ [agents/](data-engineering/agents/) and [deployment/robot/](data-engineering/deployment/robot/) | Code that reads sensors and starts services on a robot |
| ↳ [swarmlink_data/](data-engineering/swarmlink_data/) | Data collection, storage, exports and the [dashboard interface](data-engineering/swarmlink_data/static/) |
| [simulation/](simulation/README.md) | Setup instructions for the 2D simulator and Gazebo |
| ↳ [swarmlink_sim/](simulation/swarmlink_sim/) | Local 2D simulator, [swarm rules](simulation/swarmlink_sim/swarmlink_sim/core/) and [Gazebo launch files](simulation/swarmlink_sim/launch/) |
| [documentation/](documentation/README.md) | Numbered guides, [screenshots and logo](documentation/images/) |

Both [data engineering](data-engineering/tests/) and [simulation](simulation/swarmlink_sim/tests/) have their own tests. The dashboard saves keys and recordings locally in `data-engineering/.runtime/`. Git ignores this folder.
