from __future__ import annotations

import asyncio
import hmac
import ipaddress
import json
import logging
import secrets
import sqlite3
from collections.abc import Callable
from contextlib import ExitStack, asynccontextmanager, suppress
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from fastapi import APIRouter, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from . import __version__
from .export import csv_text, parquet_bytes
from .discovery import DiscoveryResponder
from .simulator import Demo
from .store import Store, reject_constant

MAX_BODY = 1024 * 1024
STATIC = Path(__file__).with_name("static")
LOG = logging.getLogger(__name__)


class SimulationCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["start", "pause", "resume", "stop", "mode", "crash", "recover"]
    run_id: str | None = Field(default=None, min_length=1, max_length=100)
    robots: int | None = Field(default=None, ge=2, le=8)
    mode: Literal["patrol", "gather", "scatter"] | None = None
    robot_id: str | None = Field(default=None, pattern=r"^robot-0[1-8]$")


def create_app(data_dir: Path | str = ".runtime/live", demo: bool = False, robots: int = 4, keys: dict[str, str] | None = None,
               discovery_port: int | None = None, http_port: int = 8765, discovery_host: str = "0.0.0.0",
               on_shutdown: Callable[[], None] | None = None, *, sim_dir: Path | str | None = None,
               gazebo_keys: dict[str, str] | None = None, gazebo_error: str | None = None) -> FastAPI:
    keys = keys or {}
    if demo and (keys or sim_dir or gazebo_keys):
        raise ValueError("Run the synthetic demo separately")
    if not demo and not keys and sim_dir is None:
        raise ValueError("Live ingestion requires per-robot keys; run the keys command first")
    if gazebo_keys and sim_dir is None:
        raise ValueError("Gazebo needs separate simulation storage")
    if gazebo_keys and set(keys.values()).intersection(gazebo_keys.values()):
        raise ValueError("Use separate robot and Gazebo credentials")
    discovery_enabled = bool(keys and discovery_port)

    @asynccontextmanager
    async def lifespan(app):
        app.state.shutdown_event = asyncio.Event()
        app.state.shutdown_requested = False
        app.state.stores = {}
        app.state.errors = {}
        app.state.simulation = None
        app.state.demo = None
        with ExitStack() as cleanup:
            def open_store(environment, path, expected=0):
                store = Store(path, expected, fresh_view=True, environment=environment)
                cleanup.callback(store.close)
                app.state.stores[environment] = store
                return store

            if demo:
                store = open_store("demo", data_dir, robots)
                app.state.demo = Demo(store, robots)
            elif keys:
                open_store("real", data_dir, robots)
            else:
                app.state.errors["real"] = "Set up a physical robot and restart the dashboard."

            if sim_dir is not None:
                # Simulation is optional on machines that only collect physical readings.
                try:
                    from .local_sim import LocalSimulation
                    local = open_store("local", Path(sim_dir) / "2d")
                    app.state.simulation = LocalSimulation(local)
                    cleanup.callback(app.state.simulation.close)
                except (ImportError, OSError, RuntimeError, ValueError, sqlite3.Error):
                    app.state.stores.pop("local", None)
                    LOG.exception("Local 2D unavailable")
                    app.state.errors["local"] = "Check NumPy, the simulation folder and the dashboard log."
                if gazebo_keys:
                    try:
                        open_store("gazebo", Path(sim_dir) / "gazebo")
                    except (OSError, RuntimeError, ValueError, sqlite3.Error):
                        LOG.exception("Gazebo storage unavailable")
                        app.state.errors["gazebo"] = "Check the Gazebo archive and the dashboard log."
                else:
                    app.state.errors["gazebo"] = gazebo_error or "Set up separate Gazebo keys and restart the dashboard."
            elif not demo:
                app.state.errors.update(dict.fromkeys(("local", "gazebo"), "Restart with simulation enabled."))
            if not app.state.stores:
                raise RuntimeError("No data source available. Check the dashboard log.")
            if discovery_enabled:
                responder = DiscoveryResponder(keys, http_port, host=discovery_host, port=discovery_port)
                responder.start()
                cleanup.callback(responder.stop)
            task = asyncio.create_task(app.state.demo.run()) if demo else None
            try:
                yield
            finally:
                if task:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task

    app = FastAPI(title="SwarmLink data plane", version=__version__, lifespan=lifespan)
    app.state.shutdown_requested = False
    control_token = secrets.token_urlsafe(32)

    def require_local_control(request: Request):
        try:
            local = request.client is not None and ipaddress.ip_address(request.client.host).is_loopback
        except ValueError:
            local = False
        if not local or request.url.hostname not in ("localhost", "127.0.0.1", "::1"):
            raise HTTPException(403, "Controls are available only on the collector PC")
        origin = request.headers.get("origin")
        if origin and origin != f"{request.url.scheme}://{request.headers.get('host')}":
            raise HTTPException(403, "Cross-origin controls are disabled")

    def authorize_control(request):
        require_local_control(request)
        supplied = request.headers.get("x-swarmlink-control", "")
        if not hmac.compare_digest(supplied.encode(), control_token.encode()):
            raise HTTPException(403, "Invalid dashboard control token")

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/api/health")
    def health():
        return {"service": "swarmlink-data", "status": "stopping" if app.state.shutdown_requested else "ok",
                "mode": "demo" if demo else "live", "version": __version__, "schema_version": 1,
                "discovery_enabled": discovery_enabled, "simulation_enabled": sim_dir is not None,
                "errors": app.state.errors,
                "environments": {name: name in app.state.stores for name in ("real", "local", "gazebo")}}

    @app.get("/api/control")
    async def control(request: Request):
        require_local_control(request)
        return Response(json.dumps({"shutdown_available": on_shutdown is not None,
                                    "token": control_token if on_shutdown or app.state.simulation else None}),
                        media_type="application/json", headers={"Cache-Control": "no-store"})

    @app.post("/local/api/control")
    def simulate(request: Request, command: SimulationCommand):
        authorize_control(request)
        if app.state.shutdown_requested:
            raise HTTPException(503, "Dashboard is shutting down")
        if app.state.simulation is None:
            raise HTTPException(404, "Local 2D is unavailable")
        try:
            return app.state.simulation.command(**command.model_dump(exclude_none=True))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/shutdown", status_code=202)
    async def shutdown(request: Request):
        authorize_control(request)
        if on_shutdown is None:
            raise HTTPException(409, "Start the collector with the SwarmLink launcher to enable shutdown")
        if not app.state.shutdown_requested:
            app.state.shutdown_requested = True
            app.state.shutdown_event.set()
            # Let the HTTP acknowledgement and shutdown snapshots reach open tabs.
            asyncio.get_running_loop().call_later(.25, on_shutdown)
        return {"status": "shutting_down"}

    @app.post("/api/demo/{action}")
    def demo_action(action: str, request: Request):
        if not demo:
            raise HTTPException(404)
        if request.client and request.client.host not in ("127.0.0.1", "::1", "testclient"):
            raise HTTPException(403, "Demo controls are loopback-only")
        origin = request.headers.get("origin")
        if origin and urlparse(origin).netloc != request.headers.get("host"):
            raise HTTPException(403, "Cross-origin controls are disabled")
        if action == "pause":
            app.state.demo.paused = not app.state.demo.paused
        elif action == "interrupt":
            app.state.demo.interrupt()
        else:
            raise HTTPException(404)
        return {"paused": app.state.demo.paused}

    # Each URL is tied to one store for the entire request or socket connection.
    register_feed(app, "demo" if demo else "real", "/api", keys)
    if sim_dir is not None:
        register_feed(app, "local", "/local/api")
        register_feed(app, "gazebo", "/gazebo/api", gazebo_keys)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def register_feed(app: FastAPI, environment: str, prefix: str, keys: dict | None = None):
    router = APIRouter(prefix=prefix)

    def store() -> Store:
        if environment not in app.state.stores:
            raise HTTPException(503, app.state.errors.get(environment, "Feed unavailable"))
        return app.state.stores[environment]

    @router.get("/snapshot")
    def snapshot(run_id: str | None = None):
        feed = store()
        data = app.state.simulation.snapshot(run_id) if environment == "local" else feed.snapshot(run_id)
        data.update(environment=environment, mode="demo" if environment == "demo" else "live",
                    clock="simulation" if environment in ("local", "demo") else "wall",
                    demo_paused=app.state.demo.paused if app.state.demo else None,
                    shutting_down=app.state.shutdown_requested)
        return data

    @router.get("/compare")
    def compare():
        feed = store()
        return [{**run, **feed.metrics(run["run_id"])} for run in feed.runs()]

    async def ingest(request: Request):
        if app.state.shutdown_requested:
            raise HTTPException(503, "Collector is shutting down; keep events queued for retry")
        feed = store()
        robot_id = request.headers.get("x-robot-id", "")
        if environment == "demo":
            if not request.client or request.client.host not in ("127.0.0.1", "::1", "testclient"):
                raise HTTPException(403, "Anonymous demo ingestion is loopback-only")
        else:
            expected = keys.get(robot_id) if keys else None
            authorization = request.headers.get("authorization", "")
            if not expected or not hmac.compare_digest(authorization.encode(), f"Bearer {expected}".encode()):
                raise HTTPException(401, "Invalid robot credentials")

        items = await read_batch(request)
        if environment != "demo":
            for item in items:
                if not isinstance(item, dict):
                    continue  # Malformed JSON is quarantined by the store.
                if item.get("robot_id", robot_id) != robot_id:
                    raise HTTPException(403, "A robot key cannot publish another robot's events")
                if item.get("source") == "simulation":
                    raise HTTPException(403, "Synthetic and local events stay in their own stores")
                # Catch an old Gazebo launcher pointed at the physical endpoint.
                if environment == "real" and item.get("scenario") in ("gazebo-sim", "local-2d", "telemetry-fixture"):
                    raise HTTPException(403, "Use the simulation endpoint and simulation keys")
                if environment == "gazebo" and item.get("scenario") != "gazebo-sim":
                    raise HTTPException(403, "Expected the gazebo-sim scenario")
        try:
            result = await asyncio.to_thread(feed.ingest_batch, items)
        except (OSError, sqlite3.Error) as exc:
            raise HTTPException(503, "Storage unavailable; retry the same event IDs") from exc
        return {"results": result}

    # Only the in-process simulation can write Local 2D data.
    if environment != "local":
        router.add_api_route("/events", ingest, methods=["POST"])

    @router.get("/runs/{run_id}/export")
    def export(run_id: str, format: str = "csv"):
        events = store().events(run_id)
        if not events:
            raise HTTPException(404, "Run not found")
        if format == "csv":
            data, media = csv_text(events), "text/csv"
        elif format == "parquet":
            try:
                data = parquet_bytes(events)
            except ImportError as exc:
                raise HTTPException(501, "Install this package with the analytics extra to export Parquet") from exc
            media = "application/vnd.apache.parquet"
        else:
            raise HTTPException(400, "format must be csv or parquet")
        return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="swarmlink-{environment}-{run_id}.{format}"'})

    @router.websocket("/stream")
    async def stream(websocket: WebSocket):
        origin = websocket.headers.get("origin")
        if environment not in app.state.stores or (origin and urlparse(origin).netloc != websocket.headers.get("host")):
            await websocket.close(code=1008)
            return
        await websocket.accept()
        run_id = websocket.query_params.get("run_id")
        loop = asyncio.get_running_loop()
        try:
            while True:
                next_update = loop.time() + 1
                data = await asyncio.to_thread(snapshot, run_id)
                await websocket.send_json(data)
                if data["shutting_down"]:
                    await websocket.close(code=1001, reason="Dashboard shut down")
                    return
                with suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(app.state.shutdown_event.wait(), timeout=max(0.05, next_update - loop.time()))
        except (WebSocketDisconnect, RuntimeError, OSError):
            return

    app.include_router(router)


async def read_batch(request: Request) -> list:
    chunks, length = [], 0
    async for chunk in request.stream():
        length += len(chunk)
        if length > MAX_BODY:
            raise HTTPException(413, "Maximum request size is 1 MiB")
        chunks.append(chunk)
    raw = b"".join(chunks).decode("utf-8", errors="replace")
    try:
        body = json.loads(raw, parse_constant=reject_constant)
    except (ValueError, TypeError):
        return [raw]
    items = body.get("events") if isinstance(body, dict) and "events" in body else [body]
    if not isinstance(items, list) or not 1 <= len(items) <= 100:
        raise HTTPException(400, "Send one event or an events array of 1 to 100 events")
    if any(not isinstance(item, dict) for item in items):
        raise HTTPException(400, "Each event must be a JSON object")
    return items
