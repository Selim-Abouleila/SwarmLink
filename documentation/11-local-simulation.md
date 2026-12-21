# Document 11 - Run Local 2D

Local 2D runs the swarm on your laptop without a robot, hotspot, Docker, ROS or Gazebo. On a new laptop, follow the [Windows Python setup](../data-engineering/README.md#start-the-dashboard) first.

## Start a run

1. Double-click **[Start Dashboard.exe](../data-engineering/Start%20Dashboard.exe)** in `data-engineering/`.
2. Select **Simulation → Local 2D**.
3. Keep **5 robots** and **Patrol** for your first test.
4. Click **Start**. Look for five arrows and moving LiDAR dots.

![Five robots in the Local 2D arena](images/dashboard-local-2d.png)

Try **Scatter** to spread the robots out and **Gather** to bring them together. **Pause** freezes the simulation. **Resume** continues it. To change the number of robots, press **Stop**, choose 2–8 robots and press **Start** again.

## Test a crash

1. Start a patrol. Wait a few seconds so the robots can hear each other.
2. Under **Fault injection**, choose **Robot 01** and click **Crash**.
3. In **Event stream**, tick **Only decisions and faults**. Look for `fault_detected` and `leader=robot-02`.
4. Click **Recover**. Look for `recovered` and check **Experiment evidence** for the delay.

The crashed robot stops moving and sending radio messages. Sensor readings can still arrive. **Online** means the readings are fresh.

## Save your results

Choose a run under **Experiment** and click **Export** for CSV or Parquet. Use **Return to latest** to control the current run again.

Press **Stop** when you finish. Switching views leaves the simulation recording. A 45-minute test with five robots used about half a gigabyte.

**Shut down dashboard** stops all collection. Restarting clears the dashboard and keeps the archive in `data-engineering/.runtime/sim/2d`.
