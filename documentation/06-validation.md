# Document 06 - Validation record

Verified locally on Windows with Python 3.11.2, and with one physical TurtleBot on Ubuntu 24.04 / ROS 2 Jazzy. Four physical robots have not yet been tested together.

## Automated checks

- Contract rejection for invalid versions, identities, timestamps, ranges, numbers, and unknown fields.
- Event ID deduplication, changed-content rejection, session/sequence collisions, robot restart, late-arrival gap closure, and nonregressing latest state.
- Retention/recovery of complete raw receipts after an uncommitted materialization, torn-tail handling, complete-corruption failure, and exclusion of a second writer.
- Per-robot authentication, cross-robot batch rejection, simulation/live separation, bounded request sizes, four-robot snapshots, WebSocket delivery, and export endpoints.
- Persistent edge queue, idempotent retries, all-or-nothing acknowledgement validation, local rejection quarantine, and refusal to overwrite a full outbox.
- LiDAR angular sampling and invalid-return conversion.
- Recipient-based delivery metrics, retransmission handling, first detection, unknown metric nulls, and recovery measured from fault end.
- Four- and twenty-robot fixture correctness, pause/dropout behavior, Parquet scan/null/ID preservation, repeatable exports and replay deduplication.
- Fresh collector sessions clear all dashboard read models while preserving the offline archive and duplicate detection, including journal recovery before the reset boundary.
- Session-scoped protocol metrics, API/WebSocket state and exports, and a second paired robot appearing without a pre-created dashboard card.

Run both test suites from `data-engineering/` after the [Windows Python setup](../data-engineering/README.md).

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests ../simulation/swarmlink_sim/tests
node --check swarmlink_data/static/app.mjs
```

Two model checks need the [TurtleBot3 Burger model file](https://github.com/ROBOTIS-GIT/turtlebot3_simulations/blob/jazzy/turtlebot3_gazebo/models/turtlebot3_burger/model.sdf). If ROS cannot find it, set `TB3_MODEL_SDF` to the file path. Otherwise those checks skip.

## Dashboard and simulation checks, 20–21 December 2026

- All 168 Python tests passed with the Burger model file. Two warnings came from Uvicorn and WebSockets.
- The Windows launcher opened all three feeds, reused the same session on a second launch and shut down cleanly. The physical robot keys stayed unchanged.
- In Chrome, two tabs could watch different feeds. A pinned run kept its own readings. After a collector restart, Chrome reconnected and cleared the old counters.
- We ran Local 2D with each fleet size from 2 to 8. Every fleet detected a crash and recovered. The seven runs recorded 7,300 events with no rejections, duplicates or sequence gaps.
- The same run ID and robot ID worked on separate feeds. CSV and Parquet downloads showed which feed produced the data.
- In a two-minute test, four physical-feed test senders ran alongside eight Gazebo test senders and four Local 2D robots. The feeds recorded 960, 3,840 and 2,837 events respectively. All sender queues emptied.
- The crash example in [Document 08](08-swarm-simulation.md) switched leaders at 21.9 seconds and switched back at 40.1 seconds. The simulator counted zero collisions.
- A 45-minute test with five Local 2D robots recorded 85,577 events and detected all five crashes. We found no duplicates, rejections or sequence gaps. The first timer fell 81 seconds behind during this test.
- After the timer fix, a 20-minute run with four robots and a 15-second pause recorded 1,183 seconds of simulation. CSV and Parquet each contained all 26,116 events. Restarting cleared the dashboard. The saved metrics still matched.
- A clean project copy ran eight robots without saved keys. It recorded 26,621 events, detected both crashes and reused its simulation keys after restart.

The physical and Gazebo inputs used test messages in separate test folders. We still need a live Gazebo run and a new test with physical robots.

## Guided installer checks

The new setup tests build actual temporary packages and verify that only the chosen robot's key is included. They cover unsafe archive paths, malformed inputs, shell characters in hotspot names/passwords, duplicate robot IDs, same-machine retries, SSH quoting with spaces in the repository path, selected LiDAR packages, Wi-Fi failure rollback, and a detached systemd installer launch. A scripted wizard test selects an unused ID without changing existing keys. Dashboard verification distinguishes fresh sensor readings from stale or missing data.

The Windows `SETUP NEW ROBOT.cmd --help` entry point and Bash syntax were checked locally. The installer tests replace real package, network, and service commands with test versions. **The complete installer has not been run on a second physical robot.** Package installation, Wi-Fi switching, sensor startup, and reboot behavior still need a real test.

For the Ethernet path, prepare both IP addresses and SSH first. Start option 1 through the cable, let the installer join the hotspot, then unplug Ethernet and check that sensor readings continue. Reboot the robot and check that it reconnects without a login. These are remaining hardware checks, not results from the automated tests. [Document 07](07-new-robot-setup.md) gives the setup steps.

## Physical robot verification, 27 November 2026

The Windows dashboard lifecycle was exercised against the real collector: the red button displayed its stopped state and closed the HTTP listener; `Start Dashboard.exe` restarted the collector and opened the default browser. A second launch reused the same listening process.

After the session-reset change, a graceful stop and launcher restart changed the collection ID and reset the session event count from 520 to 0, with no previous history in the first snapshot. Robot 01 reconnected automatically at about 2 events/s, with zero rejected events, zero sequence gaps, and an empty reported outbox. A CSV export contained only the new session's events; older events were still present in the archive. The running collector was left available afterward.

- Matched the saved SSH host key at the robot's hotspot address, then authenticated with the owner's supplied credentials.
- Installed the missing ROS launch and message runtime packages; verified `ros2 launch --help` and all three message imports.
- Identified LDS-01 packet framing on `/dev/ttyUSB0`; OpenCR is on `/dev/ttyACM0`.
- Started the standard Burger bringup. A 12-second subscription check received 62 scans, 240 odometry messages and 241 battery messages.
- Observed 360-ray scans, stationary odometry, and approximately 12.2 V / 94.4% battery. The TurtleBot publishes battery on a 0–100 scale, so the agent uses `--battery-scale percent`.
- Verified real authenticated HTTP ingestion at 2 Hz, zero rejected events, one online robot, and the live LiDAR view in the browser.
- Measured a PC/robot clock offset; negative event ages are excluded and visibly flagged. No system clocks were changed.
- Verified discovery across the actual hotspot without a configured PC address, using local unicast probes when broadcasts did not receive a response.
- Validated the startup scripts and systemd units, enabled both robot services and user lingering, then verified active services and resumed real ingestion after replacing the manually started processes.

## Browser verification

Checked the dashboard at desktop and 390px phone widths.

- Four robot cards and shared-frame synthetic trajectories update live.
- Selecting Robot 03 changes the LiDAR/detail panel.
- Pausing the synthetic feed changes all four robots to stale; resuming restores updates.
- The synthetic dropout action displays its duration and expected behavior; the fleet resumes afterward.
- The export menu and Parquet download complete.
- The phone layout fits without page-wide horizontal overflow; experiment tables scroll within their panel.
- No browser console errors or warnings appeared during these interactions.

For the session and logo update, the live browser showed the mint logo in the header and navigation, a session start time, the new **Session events** card, and resumed real sensor readings. No console errors or warnings were recorded. The served PNG matched `documentation/images/swarmlink-logo.png` byte for byte. The root README and documentation links were checked against their local targets.

## Remaining physical acceptance

Run the checklist in [Document 03](03-robot-setup.md) against all four robots. Verify their topic isolation, ROS versions/QoS, clocks, hotspot peer reachability, and the team's protocol instrumentation. A complete power-cycle test remains a team check; service enablement alone is not proof of boot behavior. Neither the fixture nor a passing API test demonstrates physical sensor accuracy, protocol correctness, or a production latency/throughput target.
