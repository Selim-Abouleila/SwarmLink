from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from pathlib import Path


def create_keys(path: Path, robots: int):
    """Create one private file. Never replace keys already distributed to robots."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        json.dump({f"robot-{i:02d}": secrets.token_urlsafe(32) for i in range(1, robots + 1)}, stream, indent=2)


def read_keys(path: Path) -> dict[str, str]:
    tokens = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(tokens, dict) or not tokens or any(
        not robot.strip() or not isinstance(token, str) or len(token.strip()) < 24
        for robot, token in tokens.items()
    ):
        raise ValueError("Invalid robot credentials")
    if len(set(tokens.values())) != len(tokens):
        raise ValueError("Each robot needs a different key")
    return tokens


def serve_dashboard(args, parser):
    from .app import create_app
    import uvicorn

    if not 1 <= args.robots <= 100:
        parser.error("robots must be between 1 and 100")
    if not 0 <= args.discovery_port <= 65535:
        parser.error("discovery-port must be between 0 and 65535")
    if args.demo and args.host not in ("127.0.0.1", "localhost", "::1"):
        parser.error("The anonymous demo binds only to loopback")
    if args.demo and (args.with_simulation or args.keys):
        parser.error("Run --demo separately from the robot and simulation feeds")
    if (args.gazebo_keys or args.sim_dir) and not args.with_simulation:
        parser.error("--gazebo-keys and --sim-dir require --with-simulation")
    if not (args.demo or args.keys or args.with_simulation):
        parser.error("Supply --keys for real robots or use --with-simulation")

    data = args.data or Path(".runtime/demo" if args.demo else ".runtime/live")
    sim_dir = (args.sim_dir or Path(".runtime/sim")) if args.with_simulation else None
    # Older Gazebo instructions used --keys and --data .runtime/sim for a standalone collector.
    if args.keys and (args.keys.name.lower() in {"simulation-keys.json", "swarmlink-sim-keys.json"}
                      or data.resolve().is_relative_to(Path(".runtime/sim").resolve())):
        parser.error("Use --with-simulation --gazebo-keys FILE for Gazebo. Reserve --keys for physical robots.")
    if sim_dir and args.keys and data.resolve().is_relative_to(sim_dir.resolve()):
        parser.error("Choose separate directories for real and simulated robots")
    if args.gazebo_keys and args.gazebo_keys.resolve() == Path(".runtime/robot-keys.json").resolve():
        parser.error("The physical robot key file cannot be used for Gazebo")
    try:
        tokens = read_keys(args.keys) if args.keys else None
    except (OSError, ValueError):
        parser.error("Cannot load --keys. Check the physical robot key file. Existing keys were not changed.")

    gazebo_keys = gazebo_error = None
    if sim_dir:
        path = args.gazebo_keys or Path(".runtime/simulation-keys.json")
        try:
            if not args.gazebo_keys and not path.exists():
                create_keys(path, 8)
            gazebo_keys = read_keys(path)
            if tokens and set(gazebo_keys.values()).intersection(tokens.values()):
                raise ValueError("Gazebo cannot use physical robot keys")
        except (OSError, ValueError):
            gazebo_keys = None
            gazebo_error = "Gazebo needs a valid key file with separate keys for simulated robots."
            if args.gazebo_keys:
                parser.error(gazebo_error)
            # A damaged optional file should not take the hardware collector offline.
            print(f"{gazebo_error} Check {path}.", file=sys.stderr)

    def request_shutdown():
        server.should_exit = True

    discovery_port = args.discovery_port if tokens and ":" not in args.host else None
    app = create_app(data, args.demo, args.robots, tokens, discovery_port, args.port, args.host,
                     on_shutdown=request_shutdown, sim_dir=sim_dir, gazebo_keys=gazebo_keys,
                     gazebo_error=gazebo_error)
    server = uvicorn.Server(uvicorn.Config(app, host=args.host, port=args.port, log_level="warning",
                                          proxy_headers=False, timeout_graceful_shutdown=30))
    server.run()


def main():
    parser = argparse.ArgumentParser(description="SwarmLink local data pipeline")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="Run the API and live dashboard")
    serve.add_argument("--demo", action="store_true")
    serve.add_argument("--robots", type=int, default=4)
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--data", type=Path)
    serve.add_argument("--keys", type=Path, help="Key file for physical robots")
    serve.add_argument("--with-simulation", action="store_true", help="Enable Local 2D and external Gazebo")
    serve.add_argument("--sim-dir", type=Path, help="Simulation archive directory (default .runtime/sim)")
    serve.add_argument("--gazebo-keys", type=Path, help="Use an existing Gazebo key file instead of the generated one")
    serve.add_argument("--discovery-port", type=int, default=8766, help="Authenticated LAN discovery UDP port; 0 disables it")
    keys = commands.add_parser("keys", help="Generate per-robot credentials without printing them")
    keys.add_argument("--robots", type=int, default=4)
    keys.add_argument("--output", type=Path, default=Path("secrets.json"))
    export = commands.add_parser("export", help="Export an experiment to JSONL, CSV, Parquet and KPIs")
    export.add_argument("--data", type=Path, default=Path(".runtime/live"))
    export.add_argument("--run", required=True)
    export.add_argument("--output", type=Path, required=True)
    export.add_argument("--no-parquet", action="store_true")
    replay = commands.add_parser("replay", help="Idempotently ingest event JSONL or a raw receipt journal")
    replay.add_argument("file", type=Path)
    replay.add_argument("--collector", default="http://127.0.0.1:8765")
    replay.add_argument("--robot-id", required=True)
    args = parser.parse_args()
    if args.command == "serve":
        serve_dashboard(args, parser)
    elif args.command == "keys":
        if not 1 <= args.robots <= 100:
            parser.error("robots must be between 1 and 100")
        try:
            create_keys(args.output, args.robots)
        except FileExistsError:
            parser.error("Credential file already exists and was not overwritten")
        print(f"Created {args.robots} credentials in {args.output}; keep this file out of Git.")
    elif args.command == "export":
        from .export import write_export
        from .store import Store
        store = Store(args.data)
        try:
            print(json.dumps(write_export(store, args.run, args.output, not args.no_parquet), indent=2))
        finally:
            store.close()
    elif args.command == "replay":
        from .edge import send_batch
        from .store import reject_constant
        counts = {"accepted": 0, "duplicate": 0, "rejected": 0, "skipped": 0, "malformed": 0}
        with args.file.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    row = json.loads(line, parse_constant=reject_constant)
                    if isinstance(row, dict) and "raw_json" in row:
                        row = json.loads(row["raw_json"], parse_constant=reject_constant)
                    if not isinstance(row, dict):
                        raise ValueError("Expected event object")
                except (ValueError, TypeError):
                    counts["malformed"] += 1
                    continue
                if row.get("robot_id") != args.robot_id:
                    counts["skipped"] += 1
                    continue
                results = send_batch(args.collector, args.robot_id, os.environ.get("SWARMLINK_ROBOT_TOKEN", ""), [row])
                if len(results) != 1 or results[0].get("event_id") != row.get("event_id") or results[0].get("status") not in ("accepted", "duplicate", "rejected"):
                    raise ValueError("Invalid acknowledgement; replay input remains unchanged")
                result = results[0]
                counts[result["status"]] += 1
        print(json.dumps(counts, indent=2))


if __name__ == "__main__":
    main()
