import math
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from swarmlink_data.store import Store

pytest.importorskip("numpy")
from swarmlink_data.local_sim import LocalSimulation
from swarmlink_sim.harness import Simulation


@pytest.fixture
def local(tmp_path):
    store = Store(tmp_path / "2d", expected_robots=0, environment="local")
    engine = LocalSimulation(store)
    try:
        yield engine, store
    finally:
        engine.close()
        store.close()


def wait_for(predicate, timeout=6):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    pytest.fail("The simulation did not reach the expected state")


@pytest.mark.parametrize("environment", ["real", "gazebo", "demo"])
def test_local_engine_cannot_use_another_store(tmp_path, environment):
    store = Store(tmp_path, environment=environment)
    try:
        with pytest.raises(ValueError):
            LocalSimulation(store)
        assert store.snapshot()["pipeline"]["accepted"] == 0
    finally:
        store.close()


def test_sensor_values_come_from_the_harness(local):
    engine, store = local
    assert engine.state()["status"] == "idle"
    assert store.snapshot()["robots"] == []
    run = engine.command("start")
    assert run["robots"] == 5
    actual = next(e for e in store.events(run["run_id"]) if e["kind"] == "telemetry" and e["robot_id"] == "robot-01")
    reference = Simulation(5)
    reference.step()
    assert run["arena"] == {"half_x": reference.world.half_x, "half_y": reference.world.half_y,
                            "pillars": [list(pillar) for pillar in reference.world.pillars]}
    robot = reference.robots["robot-01"]
    payload = actual["payload"]
    assert actual["source"] == "simulation" and actual["scenario"] == "local-2d"
    assert actual["metric_time"] == actual["sim_time_s"] == reference.now
    assert payload["battery_pct"] is None and payload["battery_v"] is None
    assert payload["linear_m_s"] == robot.v and payload["angular_rad_s"] == robot.w
    assert payload["pose"]["map_id"] == "local-2d-arena"
    assert payload["pose"]["x_m"] == robot.pose.x
    scan = payload["scan"]
    assert scan["original_count"] == 360
    assert scan["angle_increment_rad"] == pytest.approx(math.tau / 120)
    assert scan["ranges_m"] == [d if math.isfinite(d) else None for d in robot.ranges[::3]]


def test_pausing_freezes_time_and_restarting_uses_a_new_run(local):
    engine, store = local
    run = engine.command("start", robots=8, mode="gather")
    assert len(store.snapshot()["robots"]) == 8
    paused = engine.command("pause")
    before = store.snapshot()["pipeline"]["accepted"]
    time.sleep(0.15)
    assert engine.state() == paused
    assert store.snapshot()["pipeline"]["accepted"] == before
    engine.command("resume")
    wait_for(lambda: engine.state()["time_s"] >= paused["time_s"] + 0.6)
    engine.command("stop")
    readings = [e for e in store.events(run["run_id"]) if e["kind"] == "telemetry" and e["robot_id"] == "robot-01"]
    assert readings[1]["sim_time_s"] - readings[0]["sim_time_s"] == pytest.approx(0.5)
    assert readings[0]["payload"]["pose"] != readings[1]["payload"]["pose"]
    new = engine.command("start", robots=2, mode="scatter")
    assert new["run_id"] != run["run_id"]
    assert new["mode"] == "scatter" and new["crashed"] == []
    assert len(store.snapshot()["robots"]) == 2
    assert len(store.snapshot(run["run_id"])["robots"]) == 8
    engine.close()
    assert engine.state()["status"] == "stopped"
    with pytest.raises(RuntimeError):
        engine.command("start")


def test_commands_emit_real_protocol_events_and_match_faults(local):
    engine, store = local
    run_id = engine.command("start")["run_id"]
    wait_for(lambda: engine.state()["time_s"] >= 0.5)
    assert engine.command("crash", robot_id="robot-01")["crashed"] == ["robot-01"]
    wait_for(lambda: store.metrics(run_id)["detected_faults"] == 1)
    assert engine.command("recover", robot_id="robot-01")["crashed"] == []
    wait_for(lambda: store.metrics(run_id)["recovery_mean_ms"] is not None)
    for mode in ("scatter", "gather", "patrol"):
        assert engine.command("mode", mode=mode)["mode"] == mode
    engine.command("stop")
    events = store.events(run_id)
    assert {"message_sent", "message_received", "fault_injected", "fault_ended", "fault_detected", "recovered"} <= {
        event["kind"] for event in events
    }
    decisions = {event["payload"]["value"] for event in events if event["kind"] == "decision"}
    assert {"mode=gather", "mode=patrol", "mode=scatter", "leader=robot-02"} <= decisions
    pipeline = store.snapshot()["pipeline"]
    assert pipeline["sequence_gaps"] == pipeline["rejected"] == pipeline["duplicate"] == 0


def test_invalid_controls_leave_the_engine_usable(local):
    engine, _ = local
    for count in (1, 9, 2.5, True, "4"):
        with pytest.raises(ValueError):
            engine.command("start", robots=count)
    with pytest.raises(RuntimeError):
        engine.command("resume")
    engine.command("start", robots=2)
    for action, options in (("mode", {}), ("mode", {"mode": "bad"}), ("crash", {}),
                            ("crash", {"robot_id": "robot-03"}), ("stop", {"robots": 3}), ("bad", {})):
        with pytest.raises(ValueError):
            engine.command(action, **options)
    with pytest.raises(RuntimeError):
        engine.command("recover", robot_id="robot-01")
    engine.command("crash", robot_id="robot-01")
    with pytest.raises(RuntimeError):
        engine.command("crash", robot_id="robot-01")
    engine.command("pause")
    with pytest.raises(RuntimeError):
        engine.command("mode", mode="scatter")
    assert engine.command("stop")["status"] == "stopped"


def test_two_tabs_cannot_start_competing_runs(local):
    engine, store = local

    def try_start(count):
        try:
            return engine.command("start", robots=count)["run_id"]
        except RuntimeError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        ids = list(pool.map(try_start, [3, 5]))
    assert ids.count(None) == 1
    assert [r["run_id"] for r in store.snapshot()["runs"]] == [name for name in ids if name]


def test_delayed_controls_cannot_change_a_new_run(local):
    engine, store = local
    old = engine.command("start")["run_id"]
    engine.command("stop", run_id=old)
    current = engine.command("start")["run_id"]
    with pytest.raises(RuntimeError, match="simulation changed"):
        engine.command("crash", run_id=old, robot_id="robot-01")
    with pytest.raises(RuntimeError, match="simulation changed"):
        engine.command("stop", run_id=old)
    assert store.metrics(current)["injected_faults"] == 0
    assert engine.command("pause", run_id=current)["status"] == "paused"


def test_recording_failure_is_visible_and_can_be_restarted(local, monkeypatch):
    engine, store = local

    def full(_):
        raise OSError("Disk full")

    with monkeypatch.context() as patch:
        patch.setattr(store, "ingest_batch", full)
        with pytest.raises(RuntimeError, match="Unable to record"):
            engine.command("start")
        assert engine.state()["status"] == "error"
    assert engine.command("start")["error"] is None
    assert store.snapshot()["pipeline"]["accepted"] > 0
