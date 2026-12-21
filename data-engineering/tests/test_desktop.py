from unittest.mock import Mock

import pytest

from swarmlink_data import desktop


def ready(real=True):
    return {"status": "ok", "simulation_enabled": True, "environments": {"real": real, "local": True, "gazebo": True}}


def test_launcher_reopens_existing_live_dashboard_without_new_process(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(desktop, "read_health", ready)
    monkeypatch.setattr(desktop.webbrowser, "open", opened.append)
    monkeypatch.setattr(desktop.subprocess, "Popen", lambda *a, **k: pytest.fail("Duplicate collector spawned"))
    assert desktop.launch_dashboard(tmp_path) == "already_running"
    assert opened == [desktop.URL]
    assert not (tmp_path / ".runtime/robot-keys.json").exists()


def test_launcher_can_start_simulation_without_robot_provisioning(tmp_path, monkeypatch):
    health = iter([None, ready(real=False)])
    monkeypatch.setattr(desktop, "read_health", lambda: next(health))
    start = Mock()
    start.return_value.poll.return_value = None
    monkeypatch.setattr(desktop.subprocess, "Popen", start)
    monkeypatch.setattr(desktop.webbrowser, "open", lambda *a: pytest.fail("Unexpected browser"))
    assert desktop.launch_dashboard(tmp_path, open_browser=False) == "started"
    command = start.call_args.args[0]
    assert "--with-simulation" in command
    assert "--keys" not in command and "--demo" not in command
    assert not (tmp_path / ".runtime/robot-keys.json").exists()


@pytest.mark.parametrize("health", [
    {"status": "ok"},
    {"status": "ok", "simulation_enabled": False, "environments": {"real": True, "local": False, "gazebo": False}},
    ready(real=False),
])
def test_launcher_rejects_mismatched_running_collector(tmp_path, monkeypatch, health):
    runtime = tmp_path / ".runtime"
    runtime.mkdir()
    (runtime / "robot-keys.json").write_text("{}")
    monkeypatch.setattr(desktop, "read_health", lambda: health)
    monkeypatch.setattr(desktop.subprocess, "Popen", lambda *a, **k: pytest.fail("Duplicate collector"))
    monkeypatch.setattr(desktop.webbrowser, "open", lambda *a: pytest.fail("Wrong collector"))
    with pytest.raises(RuntimeError, match="collector|Restart"):
        desktop.launch_dashboard(tmp_path)


def test_launcher_uses_live_storage_handles_spaces_and_waits_before_opening(tmp_path, monkeypatch):
    root = tmp_path / "Folder With Spaces"
    runtime = root / ".runtime"
    runtime.mkdir(parents=True)
    keys = runtime / "robot-keys.json"
    keys.write_text('{"robot-01": "existing-test-token"}')
    calls = []
    health = iter([None, ready()])
    monkeypatch.setattr(desktop, "read_health", lambda: next(health))

    class Process:
        def poll(self):
            return None

    def start(args, **kwargs):
        calls.append((args, kwargs))
        return Process()

    monkeypatch.setattr(desktop.subprocess, "Popen", start)
    opened = []
    monkeypatch.setattr(desktop.webbrowser, "open", opened.append)
    assert desktop.launch_dashboard(root) == "started"
    args, options = calls[0]
    assert args[args.index("--keys") + 1] == str(keys)
    assert args[args.index("--data") + 1] == str(runtime / "live")
    assert options["cwd"] == root
    assert "--with-simulation" in args and "--demo" not in args
    assert opened == [desktop.URL]
    assert keys.read_text() == '{"robot-01": "existing-test-token"}'


def test_launcher_reports_child_startup_failure(tmp_path, monkeypatch):
    runtime = tmp_path / ".runtime"
    runtime.mkdir()
    (runtime / "robot-keys.json").write_text("{}")
    monkeypatch.setattr(desktop, "read_health", lambda: None)

    class FailedProcess:
        def poll(self):
            return 1

    monkeypatch.setattr(desktop.subprocess, "Popen", lambda *a, **k: FailedProcess())
    monkeypatch.setattr(desktop.webbrowser, "open", lambda *a: pytest.fail("Opened before ready"))
    with pytest.raises(RuntimeError, match="could not start"):
        desktop.launch_dashboard(tmp_path)
