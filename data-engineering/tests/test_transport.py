"""Exercise the real HTTP transport, including committed events with lost ACKs."""
import json
import socket
import threading
import time
import urllib.request

import uvicorn
from fastapi.responses import Response

from swarmlink_data.app import create_app
from swarmlink_data.edge import Outbox, Publisher
from examples.protocol_adapter import ProtocolEvents


def test_four_http_publishers_recover_lost_acknowledgements(tmp_path, event):
    ids = [f"robot-{i:02d}" for i in range(1, 5)]
    keys = {robot: "transport-test-key-" + robot for robot in ids}
    app = create_app(tmp_path / "collector", keys=keys)
    lost = set()

    @app.middleware("http")
    async def lose_first_ack(request, call_next):
        response = await call_next(request)
        robot = request.headers.get("x-robot-id")
        if request.url.path == "/api/events" and response.status_code == 200 and robot not in lost:
            lost.add(robot)
            return Response("simulated lost acknowledgement after commit", status_code=503)
        return response

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    endpoint = f"http://127.0.0.1:{listener.getsockname()[1]}"
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    boxes, workers = [], []
    try:
        deadline = time.monotonic() + 10
        while not server.started and time.monotonic() < deadline:
            time.sleep(.02)
        assert server.started, "HTTP test server did not start"
        for robot in ids:
            outbox = Outbox(tmp_path / f"{robot}.sqlite")
            outbox.append(event(robot_id=robot))
            boxes.append(outbox)
            worker = Publisher(outbox, None, robot, keys[robot], log=lambda message: None, resolver=lambda: endpoint)
            workers.append(worker)
            worker.start()
        while any(box.size() for box in boxes) and time.monotonic() < deadline:
            time.sleep(.05)
        assert all(box.size() == 0 for box in boxes)
        with urllib.request.urlopen(endpoint + "/api/snapshot", timeout=2) as response:
            snapshot = json.load(response)
        assert snapshot["pipeline"]["accepted"] == 4
        assert snapshot["pipeline"]["duplicate"] == 4
        assert snapshot["pipeline"]["rejected"] == 0
        assert all(robot["status"] == "online" for robot in snapshot["robots"])
    finally:
        for worker in workers:
            worker.stop()
        for box in boxes:
            box.close()
        server.should_exit = True
        thread.join(timeout=5)
        listener.close()
    assert not thread.is_alive()


def test_gazebo_sensor_and_protocol_publishers_share_one_run(tmp_path, event):
    """Use the same URL handling, queues and trace adapter as the ROS launch file."""
    app = create_app(tmp_path / "live", keys={"robot-01": "physical-test"},
                     sim_dir=tmp_path / "sim", gazebo_keys={"robot-01": "gazebo-test"})
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    base = f"http://127.0.0.1:{listener.getsockname()[1]}"
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    telemetry = Outbox(tmp_path / "telemetry.sqlite")
    protocol = Outbox(tmp_path / "protocol.sqlite")
    workers = []
    try:
        deadline = time.monotonic() + 10
        while not server.started and time.monotonic() < deadline:
            time.sleep(.02)
        assert server.started
        telemetry.append(event(scenario="gazebo-sim", protocol="swarm-leader-v1", payload={
            "pose": {"x_m": 1.0, "y_m": 2.0, "yaw_rad": 0.1, "frame_id": "gazebo-arena", "map_id": "gazebo-arena"}
        }))
        trace = ProtocolEvents(protocol, "robot-01", "test-run", "swarm-leader-v1", scenario="gazebo-sim")
        trace.emit("decision", {"decision_id": "mode-1", "value": "mode=gather"})
        for box in (telemetry, protocol):
            worker = Publisher(box, base + "/gazebo", "robot-01", "gazebo-test")
            worker.start()
            workers.append(worker)
        while (telemetry.size() or protocol.size()) and time.monotonic() < deadline:
            time.sleep(.05)
        assert telemetry.size() == protocol.size() == 0
        with urllib.request.urlopen(base + "/gazebo/api/snapshot", timeout=3) as response:
            snapshot = json.load(response)
        assert snapshot["runs"][0]["source_group"] == "simulation"
        assert {e["source"] for e in snapshot["recent_events"]} == {"protocol", "ros2"}
        assert snapshot["robots"][0]["payload"]["pose"]["map_id"] == "gazebo-arena"
        assert snapshot["robots"][0]["payload"]["battery_pct"] is None
        with urllib.request.urlopen(base + "/api/snapshot", timeout=3) as response:
            assert json.load(response)["pipeline"]["accepted"] == 0
    finally:
        for worker in workers:
            worker.stop()
        telemetry.close()
        protocol.close()
        server.should_exit = True
        thread.join(timeout=5)
        listener.close()
