# Document 12 - Why we added Local 2D

We wanted to test the dashboard even when the robots were busy or unavailable. With [Local 2D](11-local-simulation.md), anyone on the team can run 2 to 8 robots on a laptop without installing ROS, Docker or Gazebo.

Local 2D uses the same [swarm rules](08-swarm-simulation.md) as Gazebo. We can [stop the leader](11-local-simulation.md#test-a-crash), measure how quickly the other robots notice and see which one takes over. After a code change, we can repeat the test and check that the dashboard saves, displays and exports the results.

Local 2D simplifies movement and collisions. We use [Gazebo](09-run-gazebo.md) to check the physics in more detail and [real robots](02-live-robot-guide.md) to test the sensors and Wi-Fi.
