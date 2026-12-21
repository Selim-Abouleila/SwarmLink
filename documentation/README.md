# SwarmLink documentation

To try the dashboard, start with [Local 2D](11-local-simulation.md), [a physical robot](02-live-robot-guide.md) or [Gazebo](09-run-gazebo.md).

- [Document 01 - Dashboard overview](01-dashboard-overview.md) explains the three views, robot readings and exports.
- [Document 02 - Live robot guide](02-live-robot-guide.md): start and stop the dashboard, use its controls, and connect on another network.
- [Document 03 - Robot setup](03-robot-setup.md): manual setup and checks for four robots.
- [Document 04 - Data contract](04-data-contract.md): message fields, units, and validation rules.
- [Document 05 - Operations](05-operations.md): saved data, retries, recovery, and limitations.
- [Document 06 - Validation](06-validation.md): automated checks and tests with the physical robot.
- [Document 07 - Set up a new robot](07-new-robot-setup.md): use the launcher over Ethernet, Wi-Fi, or USB. Includes a direct-cable IP example and simple troubleshooting steps.

## Simulation

- [Document 08 - How the swarm works](08-swarm-simulation.md) explains the three movement modes, radio messages and leader changes. Try a short test without Gazebo.
- [Document 09 - Run Gazebo with SwarmLink](09-run-gazebo.md) shows how to start five robots and change their movement.
- [Document 10 - Read the simulation dashboard](10-simulation-dashboard.md) explains the shared map, LiDAR and a crash and recovery test.
- [Document 11 - Run Local 2D](11-local-simulation.md) shows how to test the swarm on your laptop without Gazebo.
- [Document 12 - Why we added Local 2D](12-why-local-2d.md) explains how we test the dashboard when robots are unavailable.

The code and Windows launchers are in [data-engineering](../data-engineering/README.md). The [root README](../README.md) links to all the guides. The logo is in [images/swarmlink-logo.png](images/swarmlink-logo.png).
