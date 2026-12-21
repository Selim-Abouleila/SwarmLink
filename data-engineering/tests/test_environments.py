"""The same run, robot and event IDs can exist independently on each feed."""
import csv
import io
import json
import sys

import pytest
from fastapi.testclient import TestClient

from swarmlink_data.analytics import protocol_metrics
from swarmlink_data.app import create_app
from swarmlink_data.contracts import Event
from swarmlink_data.export import write_export
from swarmlink_data.provisioning import known_robots, last_agent_session
from swarmlink_data.store import Store


REAL = {"robot-01": "physical-robot-test-key-0001"}
GAZEBO = {"robot-01": "gazebo-robot-test-key-00001"}


def headers(tokens):
    return {"X-Robot-ID": "robot-01", "Authorization": "Bearer " + tokens["robot-01"]}


def combined(root):
    runtime = root / ".runtime"
    return create_app(runtime / "live", robots=1, keys=REAL, sim_dir=runtime / "sim", gazebo_keys=GAZEBO)


def local_browser(app):
    async def localhost(scope, receive, send):
        await app({**scope, "client": ("127.0.0.1", 42000)}, receive, send)
    return TestClient(localhost, base_url="http://localhost:8765")


def test_identical_ids_are_independent_across_feeds(tmp_path, event):
    physical = event()
    simulated = dict(physical, scenario="gazebo-sim", payload={"linear_m_s": 0.21})
    with TestClient(combined(tmp_path)) as client:
        def send(prefix, keys, body):
            res = client.post(prefix + "/api/events", json=body, headers=headers(keys))
            assert res.status_code == 200
            return res.json()["results"][0]["status"]

        assert send("/gazebo", GAZEBO, simulated) == "accepted"
        assert not known_robots(tmp_path)
        assert send("", REAL, physical) == "accepted"
        assert known_robots(tmp_path) == {"robot-01"}
        assert send("/gazebo", GAZEBO, simulated) == "duplicate"
        assert send("/gazebo", GAZEBO, event(scenario="gazebo-sim", payload={"battery_pct": -1})) == "rejected"

        with client.websocket_connect("/api/stream") as real, client.websocket_connect("/gazebo/api/stream") as gazebo:
            a, b = real.receive_json(), gazebo.receive_json()
            assert a["collection"]["id"] != b["collection"]["id"]
            assert a["environment"] == "real" and b["environment"] == "gazebo"
            assert a["clock"] == b["clock"] == "wall"
            assert a["robots"][0]["payload"]["battery_pct"] == 80
            assert b["robots"][0]["payload"]["battery_pct"] is None
            assert a["pipeline"]["accepted"] == b["pipeline"]["accepted"] == 1
            assert a["pipeline"]["duplicate"] == 0 and b["pipeline"]["duplicate"] == 1
            assert not a["quarantine"] and len(b["quarantine"]) == 1

        for path, environment, scenario in [("/api", "real", "hardware"), ("/gazebo/api", "gazebo", "gazebo-sim")]:
            runs = client.get(path + "/compare").json()
            assert [r["scenario"] for r in runs] == [scenario]
            assert runs[0]["environment"] == environment
            response = client.get(path + "/runs/test-run/export")
            assert f"swarmlink-{environment}-test-run.csv" in response.headers["content-disposition"]
            rows = list(csv.DictReader(io.StringIO(response.text)))
            assert len(rows) == 1 and rows[0]["environment"] == environment and rows[0]["scenario"] == scenario

    with TestClient(combined(tmp_path)) as client:
        for path in ("/api", "/gazebo/api"):
            assert client.get(path + "/snapshot").json()["pipeline"]["accepted"] == 0
            assert client.get(path + "/compare").json() == []
            assert client.get(path + "/runs/test-run/export").status_code == 404

    archive = Store(tmp_path / ".runtime/sim/gazebo")
    try:
        manifest = write_export(archive, "test-run", tmp_path / "out", parquet=False)
        assert manifest["environment"] == "gazebo" and manifest["clock"] == "wall"
        restored = Event.model_validate_json((tmp_path / "out/events.jsonl").read_text())
        assert str(restored.event_id) == physical["event_id"]
    finally:
        archive.close()


def test_mixed_credentials_and_misrouted_batches_do_not_write(tmp_path, event):
    with pytest.raises(ValueError, match="separate"):
        create_app(tmp_path, keys=REAL, sim_dir=tmp_path / "sim", gazebo_keys=REAL)
    with TestClient(combined(tmp_path)) as client:
        for endpoint, bad_keys in [("/api/events", GAZEBO), ("/gazebo/api/events", REAL)]:
            assert client.post(endpoint, json=event(), headers=headers(bad_keys)).status_code == 401
        assert client.post("/local/api/events", json=event(), headers=headers(REAL)).status_code == 404
        assert client.post("/api/events", json=event(scenario="gazebo-sim"), headers=headers(REAL)).status_code == 403
        assert client.post("/gazebo/api/events", json=event(), headers=headers(GAZEBO)).status_code == 403
        mixed = [event(scenario="gazebo-sim"), event(scenario="gazebo-sim", robot_id="robot-02")]
        assert client.post("/gazebo/api/events", json={"events": mixed}, headers=headers(GAZEBO)).status_code == 403
        assert client.post("/api/events", json=json.dumps(event()), headers=headers(REAL)).status_code == 400
        assert not list(tmp_path.rglob("receipts.jsonl"))


def test_local_control_and_fresh_session(tmp_path):
    pytest.importorskip("numpy")
    with local_browser(combined(tmp_path)) as client:
        health = client.get("/api/health").json()
        assert health["environments"] == {"real": True, "local": True, "gazebo": True}
        token = client.get("/api/control").json()["token"]
        admin = {"X-SwarmLink-Control": token}

        def command(action, **options):
            return client.post("/local/api/control", headers=admin, json={"action": action, **options})

        assert client.post("/local/api/control", json={"action": "start"}).status_code == 403
        assert client.post("/local/api/control", headers={**admin, "Origin": "http://other.example"},
                           json={"action": "start"}).status_code == 403
        assert command("start", robots=9).status_code == 422
        assert command("start", environment="real").status_code == 422
        run = command("start", robots=3, mode="scatter").json()["run_id"]
        assert command("start").status_code == 409
        assert command("stop", run_id="previous").status_code == 409
        assert command("crash", run_id=run, robot_id="robot-02").json()["crashed"] == ["robot-02"]
        assert command("recover", run_id=run, robot_id="robot-02").json()["crashed"] == []
        assert command("mode", run_id=run, mode="gather").json()["mode"] == "gather"
        assert command("pause", run_id=run).json()["status"] == "paused"
        with client.websocket_connect("/local/api/stream") as ws:
            snap = ws.receive_json()
            assert snap["environment"] == "local" and snap["clock"] == "simulation"
            assert snap["simulation"]["status"] == "paused" and snap["run_id"] == run
            assert len(snap["robots"]) == 3
            assert all(robot["payload"]["scan"] for robot in snap["robots"])
        assert client.get("/api/compare").json() == client.get("/gazebo/api/compare").json() == []
        assert client.get(f"/api/runs/{run}/export").status_code == 404
        assert command("resume", run_id=run).json()["status"] == "running"
        assert command("stop", run_id=run).json()["status"] == "stopped"
        assert command("start", robots=2).json()["run_id"] != run
        assert len(client.get("/local/api/compare").json()) == 2
        assert len(client.get("/local/api/snapshot", params={"run_id": run}).json()["robots"]) == 3

    with local_browser(combined(tmp_path)) as client:
        fresh = client.get("/local/api/snapshot").json()
        assert fresh["simulation"]["status"] == "idle" and fresh["runs"] == []
        assert fresh["pipeline"]["accepted"] == 0


def test_unavailable_feeds_never_fall_back(tmp_path, event):
    pytest.importorskip("numpy")
    app = create_app(sim_dir=tmp_path / "sim", discovery_port=8766)
    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["environments"] == {"local": True, "real": False, "gazebo": False}
        assert not health["discovery_enabled"]
        for prefix in ("/api", "/gazebo/api"):
            assert client.get(prefix + "/snapshot").status_code == 503
            assert client.post(prefix + "/events", json=event()).status_code == 503
        assert client.post("/local/api/control", json={"action": "start"}).status_code == 403
        assert client.get("/local/api/snapshot").json()["runs"] == []


def test_missing_local_engine_keeps_both_external_inputs_open(tmp_path, monkeypatch, event):
    monkeypatch.setitem(sys.modules, "swarmlink_data.local_sim", None)
    with TestClient(combined(tmp_path)) as client:
        assert client.get("/api/health").json()["environments"] == {"real": True, "local": False, "gazebo": True}
        assert client.get("/local/api/snapshot").status_code == 503
        for prefix, keys, scenario in [("", REAL, "hardware"), ("/gazebo", GAZEBO, "gazebo-sim")]:
            response = client.post(prefix + "/api/events", headers=headers(keys), json=event(scenario=scenario))
            assert response.json()["results"][0]["status"] == "accepted"


def test_archive_cannot_change_environment(tmp_path):
    Store(tmp_path, environment="local").close()
    with pytest.raises(ValueError, match="local"):
        Store(tmp_path, environment="real")
    Store(tmp_path, environment="local").close()


def test_legacy_gazebo_runs_do_not_reserve_robot_ids(tmp_path, event):
    directory = tmp_path / ".runtime/live"
    old = Store(directory)
    robot = event(run_id="robot")
    try:
        old.ingest(robot)
        old.ingest(event(run_id="sim", scenario="gazebo-sim"))
        old.ingest(event(run_id="sim", scenario="gazebo-sim", robot_id="robot-02"))
    finally:
        old.close()
    assert known_robots(tmp_path) == {"robot-01"}
    assert last_agent_session(tmp_path, "robot-01") == robot["session_id"]
    assert last_agent_session(tmp_path, "robot-02") is None

    archive = Store(directory, environment="real")
    try:
        assert archive.events("robot")[0]["environment"] == "real"
        assert archive.runs()[0]["source_group"] == "simulation"
        manifest = write_export(archive, "sim", tmp_path / "out", parquet=False)
        assert manifest["environment"] == "gazebo"
    finally:
        archive.close()


def test_changes_survive_radio_traffic_and_run_switches(store, event, monkeypatch):
    monkeypatch.setattr("swarmlink_data.store.time.time", lambda: 123.0)
    decision = event(run_id="a", kind="decision", payload={"decision_id": "vote", "value": "leader=robot-02"})
    assert store.ingest(decision)["status"] == "accepted"
    store.ingest_batch([event(run_id="a", kind="message_sent", payload={
        "message_id": f"m{i}", "recipients": ["robot-02"], "message_type": "ping", "size_bytes": 4
    }) for i in range(20)])
    store.ingest(event(run_id="b"))
    latest = store.snapshot()
    assert latest["run_id"] == "b" and latest["recent_changes"] == []
    pinned = store.snapshot("a")
    assert all(row["kind"] == "message_sent" for row in pinned["recent_events"])
    assert [row["event_id"] for row in pinned["recent_changes"]] == [decision["event_id"]]


def test_incremental_metrics_match_export_for_late_and_retried_messages(store, event):
    receipt = event(kind="message_received", robot_id="robot-02", observed_at="2026-01-01T10:00:02Z",
                    payload={"message_id": "m", "sender_id": "robot-01", "accepted": True})
    sent = {"message_id": "m", "recipients": ["robot-02"], "message_type": "ping", "size_bytes": 4}
    retry = event(kind="message_sent", observed_at="2026-01-01T10:00:01Z", payload=dict(sent, attempt=2))
    first = event(kind="message_sent", observed_at="2026-01-01T10:00:00Z", payload=sent)
    for msg in [receipt, retry, first, receipt]:
        store.ingest(msg)
        metrics = store.metrics("test-run")
        assert metrics == protocol_metrics(store.events("test-run"))
    assert metrics["transmissions"] == 2 and metrics["delivery_mean_ms"] == 2000
