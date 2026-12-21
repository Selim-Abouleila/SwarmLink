import json
import sys
from pathlib import Path

import pytest

from swarmlink_data.__main__ import main


@pytest.fixture
def serve(tmp_path, monkeypatch):
    """Inspect startup settings without opening a socket or using existing credentials."""
    monkeypatch.chdir(tmp_path)
    config = {}

    def app(data, demo, robots, keys, discovery, port, host, **kwargs):
        config.update(data=data, demo=demo, keys=keys, discovery=discovery, **kwargs)

    def run(*options):
        monkeypatch.setattr(sys, "argv", ["swarmlink-data", "serve", *options])
        main()
        return config.copy()

    monkeypatch.setattr("swarmlink_data.app.create_app", app)
    monkeypatch.setattr("uvicorn.Server.run", lambda server: None)
    return run


def test_simulation_only_creates_and_reuses_distinct_gazebo_keys(serve, capsys):
    first = serve("--with-simulation")
    assert first["keys"] is first["discovery"] is None
    assert first["sim_dir"] == Path(".runtime/sim")
    credentials = first["gazebo_keys"]
    assert set(credentials) == {f"robot-{i:02d}" for i in range(1, 9)}
    assert len(set(credentials.values())) == 8
    assert all(len(key) >= 24 for key in credentials.values())
    assert json.loads(Path(".runtime/simulation-keys.json").read_text()) == credentials
    assert not Path(".runtime/robot-keys.json").exists()
    assert serve("--with-simulation")["gazebo_keys"] == credentials
    out, err = capsys.readouterr()
    assert all(key not in out + err for key in credentials.values())


def test_custom_sim_directory_keeps_default_keys_in_runtime(serve):
    settings = serve("--with-simulation", "--sim-dir", "runs/local tests")
    assert settings["sim_dir"] == Path("runs/local tests")
    assert Path(".runtime/simulation-keys.json").is_file()
    assert not Path("runs/simulation-keys.json").exists()


def test_demo_stays_standalone(serve):
    settings = serve("--demo")
    assert settings["demo"] and settings["data"] == Path(".runtime/demo")
    assert settings["sim_dir"] is settings["gazebo_keys"] is settings["discovery"] is None
    assert not Path(".runtime/simulation-keys.json").exists()


def test_combined_and_real_only_startup(serve):
    real = {"robot-01": "physical-robot-test-key-12345"}
    gazebo = {"robot-01": "simulated-robot-test-key-67890"}
    Path("hardware.json").write_text(json.dumps(real))
    Path("gazebo.json").write_text(json.dumps(gazebo))
    settings = serve("--keys", "hardware.json")
    assert settings["sim_dir"] is settings["gazebo_keys"] is None
    assert settings["keys"] == real and settings["discovery"] == 8766
    settings = serve("--keys", "hardware.json", "--with-simulation", "--sim-dir", "sim",
                     "--gazebo-keys", "gazebo.json", "--discovery-port", "0")
    assert settings["keys"] == real and settings["gazebo_keys"] == gazebo
    assert settings["sim_dir"] == Path("sim")
    assert not settings["discovery"]
    assert not Path(".runtime/simulation-keys.json").exists()


@pytest.mark.parametrize("options", [
    [], ["--demo", "--with-simulation"], ["--demo", "--keys", "robots.json"],
    ["--keys", "robots.json", "--data", ".runtime/sim"],
    ["--keys", "robots.json", "--with-simulation", "--gazebo-keys", "robots.json"],
    ["--keys", "robots.json", "--with-simulation", "--sim-dir", ".runtime/live"],
    ["--with-simulation", "--gazebo-keys", "missing.json"],
    ["--with-simulation", "--gazebo-keys", ".runtime/robot-keys.json"],
    ["--gazebo-keys", "robots.json"],
])
def test_cli_refuses_ambiguous_or_incomplete_configuration(serve, options, capsys):
    key = "test-key-not-for-display-123456"
    Path("robots.json").write_text(json.dumps({"robot-01": key}))
    Path(".runtime").mkdir()
    Path(".runtime/robot-keys.json").write_text(json.dumps({"robot-01": key}))
    with pytest.raises(SystemExit) as exc:
        serve(*options)
    assert exc.value.code == 2
    assert key not in capsys.readouterr().err


def test_bad_optional_keys_disable_only_gazebo(serve):
    real = {"robot-01": "physical-robot-test-key-12345"}
    Path("hardware.json").write_text(json.dumps(real))
    existing = Path(".runtime/simulation-keys.json")
    existing.parent.mkdir()
    for contents in ("bad JSON", "[]", json.dumps(real)):
        existing.write_text(contents)
        settings = serve("--keys", "hardware.json", "--with-simulation")
        assert settings["keys"] == real and settings["sim_dir"]
        assert settings["gazebo_keys"] is None and settings["gazebo_error"]
        assert existing.read_text() == contents


def test_key_generation_cannot_replace_existing_file(tmp_path, monkeypatch, capsys):
    path = tmp_path / "test keys.json"
    monkeypatch.setattr(sys, "argv", ["swarmlink-data", "keys", "--output", str(path), "--robots", "3"])
    main()
    credentials = path.read_bytes()
    assert len(json.loads(credentials)) == 3
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2 and path.read_bytes() == credentials
    assert "not overwritten" in capsys.readouterr().err


def test_replay_filters_robot_and_counts_malformed_journal_records(tmp_path, event, monkeypatch, capsys):
    chosen = event()
    records = [json.dumps(chosen), json.dumps(event(robot_id="robot-02")),
               json.dumps({"raw_json": "{broken"}), "null", "{torn",
               json.dumps({"raw_json": json.dumps(chosen)})]
    path = tmp_path / "receipts.jsonl"
    path.write_text("\n".join(records) + "\n")
    calls = []
    def send(endpoint, robot, token, events):
        calls.extend(events)
        return [{"event_id": events[0]["event_id"], "status": "duplicate"}]
    monkeypatch.setattr("swarmlink_data.edge.send_batch", send)
    monkeypatch.setattr(sys, "argv", ["swarmlink-data", "replay", str(path), "--robot-id", "robot-01"])
    main()
    result = json.loads(capsys.readouterr().out)
    assert result == {"accepted": 0, "duplicate": 2, "rejected": 0, "skipped": 1, "malformed": 3}
    assert calls == [chosen, chosen]
