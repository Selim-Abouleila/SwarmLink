# SwarmLink · data engineering

A runnable local data plane and live dashboard for a fleet of **at least four robots**. It collects useful sensor signals, retains experiment evidence, and exposes data quality instead of treating missing data as a healthy robot.

The implementation and launcher live in `data-engineering/`. Project guides are in the repository's top-level [documentation folder](../documentation/README.md).

For a simple explanation of the first version, read [Document 01](../documentation/01-dashboard-overview.md). All numbered guides are linked in the [root README](../README.md).

**Real robot setup:** `robot-01` has been connected to the live pipeline over Selim's iPhone hotspot. Double-click **[Start Dashboard.exe](Start%20Dashboard.exe)** in this folder to start the live collector and open its page. Use the red **Shut down dashboard** button in the top bar to stop it. See [Document 02 - Live robot guide](../documentation/02-live-robot-guide.md) for details. The existing local credentials are in ignored `.runtime/robot-keys.json`. Demo and live storage remain separate.

Each collector start opens a fresh dashboard session. Previous readings, trails, counters, run choices, and dashboard exports are cleared from the view. Browser refreshes and repeated launcher clicks keep the current session. Raw records stay in the archive for offline export; duplicate detection still includes earlier events.

## Start the dashboard

For the first setup on Windows, use Python **3.11 or 3.12**. Run these commands from the repository root.

```powershell
cd data-engineering
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[analytics,simulation,test]"
```

On Linux/macOS, use `.venv/bin/python` in place of `.\.venv\Scripts\python.exe` (create the environment with `python3 -m venv .venv`).

Double-click **[Start Dashboard.exe](Start%20Dashboard.exe)**. On a PC with no paired robots, choose **Simulation → Local 2D → Start**. No ROS, Gazebo or Docker install is needed for [Local 2D](../documentation/11-local-simulation.md).

| View | Data comes from | Archive |
| --- | --- | --- |
| Real Life | [Paired robots](../documentation/02-live-robot-guide.md) | `.runtime/live` |
| Simulation → Local 2D | Adrian's swarm code running on this PC | `.runtime/sim/2d` |
| Simulation → External Gazebo | [ROS 2 agents on the Gazebo computer](../documentation/09-run-gazebo.md) | `.runtime/sim/gazebo` |

Switching views keeps the other feeds running. Each view has its own runs, counters and exports. The **Stop** button ends a Local 2D run. **Shut down dashboard** stops all collection.

To run from a terminal with simulation only, use `python -m swarmlink_data serve --with-simulation` in the activated environment. Open [the dashboard](http://127.0.0.1:8765). The first start creates eight private Gazebo keys in `.runtime/simulation-keys.json`. To use an existing simulation key file, add `--gazebo-keys PATH`.

## Optional four-robot demo

Stop the dashboard first. Run `python -m swarmlink_data serve --demo` from the activated environment or run `./scripts/start-demo.ps1` on Windows. The demo uses `.runtime/demo`.

The amber **SYNTHETIC FEED** banner is intentional. This is a seeded telemetry fixture, not physical measurements or an implementation of the team's distributed protocol. Four simulated robots emit telemetry at 2 Hz and synthetic message events. The browser receives a snapshot once per second. Select a robot, pause the feed to see staleness, or test a 12-second dropout. Pausing the feed does not pause the freshness clock.

To exercise a larger fixture:

```powershell
python -m swarmlink_data serve --demo --robots 20 --data .runtime/demo-20
```

## What your DE contribution does

| Data product | Useful signals / behavior |
| --- | --- |
| Fleet observability | Robot identity, last sample time, battery percentage/voltage, linear/angular velocity, odometry and recent trajectories |
| LiDAR view | Uniformly sampled ranges with their angular coordinates, null invalid returns, nearest **retained** return; not a collision avoidance system |
| Reliability | A SQLite outbox on each robot, HTTP batch acknowledgements, reconnect retries with unchanged event IDs, duplicate suppression |
| Data quality | Validated schema, rejected-event quarantine, retry counts, sequence gaps, per-topic freshness, visible clock skew |
| Experiment evidence | Run/scenario/protocol/seed metadata, explicit message/fault/decision events, recipient-based delivery and fault/recovery timing |
| Analytics | Raw JSONL receipts, indexed SQLite events, replayable JSONL, CSV and Parquet exports, reproducible KPI functions |

Odometry origins on different robots are usually independent. The dashboard overlays poses **only** when their producer declares the same `map_id`. The supplied ROS agent leaves `map_id` null; it does not invent a shared map or a localization transform.

## Architecture

```mermaid
flowchart LR
    A[ROS 2 topics on robots 01–04] --> B[Read-only Python agents]
    P[Gazebo topics and protocol events] --> B
    B --> C[Local durable outbox]
    C -->|HTTP batches + robot token| D[FastAPI collector]
    L[Local 2D] -->|In-process batches| E
    D --> E[Bronze: fsynced JSONL receipts]
    E --> F[Validate + deduplicate]
    F --> G[Silver: indexed SQLite events]
    F --> Q[Quarantine]
    G -->|WebSocket snapshots| H[Fleet dashboard]
    G --> I[CSV / Parquet + gold KPI JSON]
```

Python/FastAPI, SQLite, and a small HTML/Canvas frontend are implementation choices for this initial contribution, ready for team review. A broker or cloud service is not needed to run it. The data contract keeps a later MQTT/Kafka transport possible without forcing one into the first four-robot setup.

## Connect the real robots

Double-click **[SETUP NEW ROBOT.cmd](SETUP%20NEW%20ROBOT.cmd)** to set up another robot. Choose **1** for SSH over Ethernet or existing Wi-Fi. Choose **2** to create a USB package if the robot has no network connection yet. The laptop wizard uses standard Python and OpenSSH.

Enter the robot's login, hardware model, and hotspot details. The script installs Ubuntu 24.04 / ROS 2 Jazzy packages, assigns a unique robot ID and key, keeps its sensor topics in a separate ROS domain, and enables automatic startup. It then checks the dashboard for fresh sensor readings.

For a direct Ethernet cable, prepare the laptop and robot IP addresses and enable SSH first. The launcher does not configure this first connection or share the laptop's internet. The robot needs internet to download packages, for example through the hotspot it joins during setup. [Document 07](../documentation/07-new-robot-setup.md) gives the exact steps and explains what still needs a physical test.

Follow [the robot deployment guide](../documentation/03-robot-setup.md). Each robot needs a unique ID (`robot-01` … `robot-04`) and token, the same experiment `run_id`, and an HTTP route to the collector PC. Each agent subscribes to its local `/odom`, `/scan`, and `/battery_state`; ROS discovery does not need to cross the iPhone hotspot to the Windows PC.

On this PC, use `./scripts/start-live.ps1`. For a fresh collector, generate credentials once, then start it. Skip the keys command when the file already exists:

```powershell
python -m swarmlink_data keys --robots 4 --output .runtime/robot-keys.json
python -m swarmlink_data serve --host 0.0.0.0 --keys .runtime/robot-keys.json --robots 1 --with-simulation
```

Use a trusted lab or hotspot network. Other devices on the network can view the dashboard. Local 2D controls and shutdown are available only on the collector PC. Ingestion requires a different bearer token per robot. HTTP does not encrypt these tokens. Use an HTTPS reverse proxy or a private VPN before using an untrusted network. Secrets and runtime data are excluded from Git.

**One physical robot has been validated.** The LDS-01 driver, odometry, battery publisher, and read-only collection agent now run on `robot-01`. Four physical robots have not yet been tested together. The dashboard itself sends no motor commands. Optional robot startup services start the normal TurtleBot bringup and agent independently of the dashboard.

## Instrument the team's protocol

[Document 04 - Data contract](../documentation/04-data-contract.md) defines the versioned envelope, payloads, timestamp semantics, and HTTP acknowledgements. [The protocol adapter example](examples/protocol_adapter.py) shows how a protocol process can emit durable events without changing its decision logic.

Telemetry cannot establish consensus correctness, delivery, or fault recovery. Protocol code must emit `message_sent`, `message_received`, and explicit fault/detection/recovery events. `decision` is retained for later consensus analysis; agreement and safety proofs are **not** computed by this prototype. The fixture's timings must not be presented as protocol benchmark results.

## Export and replay

Use **Export → CSV / Parquet** for the selected run's events received in the current collector session. For a full archived run across previous sessions, stop the collector first and use the offline command with its run ID:

```powershell
python -m swarmlink_data export --data .runtime/demo --run YOUR_RUN_ID --output .runtime/exports/YOUR_RUN_ID
```

This writes `events.csv`, `events.parquet`, `events.jsonl`, `metrics.json`, and `manifest.json`. JSON/Parquet preserve nulls and the complete retained scan in `payload_json`. CSV guards strings that a spreadsheet could interpret as formulas. `--no-parquet` works without the analytics extra. Repeating an export replaces these files instead of appending duplicate rows.

Replay exported JSONL or a raw receipt journal into a running collector. For a live collector, set the corresponding robot's `SWARMLINK_ROBOT_TOKEN` in your environment first. Replay filters by robot identity; repeat for each robot:

```powershell
python -m swarmlink_data replay .runtime/exports/YOUR_RUN_ID/events.jsonl --robot-id robot-01
```

For Gazebo, use the matching simulation key and add `--collector http://127.0.0.1:8765/gazebo`. For Local 2D and demo files, use a separate **demo** collector. Local 2D accepts data only from the built-in engine. Replaying into the original data directory returns duplicates. Previously accepted events do not reappear in a fresh dashboard session. Replay does not regenerate sensor readings or play back at the original speed.

## Validate

Run these commands in the activated Python environment.

```powershell
python -m pytest -q tests ../simulation/swarmlink_sim/tests
node --check swarmlink_data/static/app.mjs
```

Node is optional and used for the dashboard syntax check; there is no frontend build step. Tests cover the event contract, four-robot authenticated ingestion, WebSocket delivery, retries, ID/sequence collisions, late arrivals, crash recovery, writer exclusion, fault metrics, queue persistence, LiDAR conversion, and export round trips. A 20-robot fixture is a correctness smoke check, not a throughput certification. See [Document 06 - Validation](../documentation/06-validation.md) for the recorded verification and physical acceptance checklist.

## Repository layout

```text
README.md                    project overview and numbered documentation links
documentation/
  01-dashboard-overview.md   simple explanation of the first dashboard version
  02-live-robot-guide.md     current deployment and everyday use
  03-robot-setup.md          setup for additional robots
  04-data-contract.md        event format and validation rules
  05-operations.md           storage, recovery, and known limits
  06-validation.md           tests and physical verification
  07-new-robot-setup.md      guided Ethernet, Wi-Fi, and USB setup
  08–11                      the swarm, Gazebo and Local 2D
  images/                    logo and dashboard screenshots
data-engineering/
  SETUP NEW ROBOT.cmd         guided Windows robot setup
  agents/ros2_agent.py        ROS 2 topic adapter (standard library transport)
  swarmlink_data/
    contracts.py             versioned event validation
    edge.py                  durable outbox + HTTP publisher
    store.py, lease.py       journal, materialization, process ownership
    analytics.py, export.py  shared metrics and portable data products
    app.py                   ingestion, read APIs, WebSocket, export
    local_sim.py             Local 2D controls and data collection
    simulator.py             explicitly synthetic demo fixture
    static/                  dashboard, no external assets or CDN
  examples/                  protocol integration example
  scripts/                   local launch helper
  tests/                     data correctness and API tests
  .runtime/                  generated local data (ignored)
```

The collector is a single-process local prototype: no automatic retention, high availability, TLS termination, or fleet management. [Document 05 - Operations](../documentation/05-operations.md) documents storage ownership, recovery, scale limits, and how to diagnose missing data.
