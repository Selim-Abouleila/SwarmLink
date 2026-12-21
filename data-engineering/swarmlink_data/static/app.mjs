// Use .mjs so Windows MIME mappings serve this module as JavaScript.
const $ = (id) => document.getElementById(id);
const colors = ["#65e2b1", "#80b7f9", "#b6a0f5", "#efbd72", "#ef7e85", "#65d8e2", "#e7a5cf", "#a9d887"];
const feeds = { real: "/api", local: "/local/api", gazebo: "/gazebo/api", demo: "/api" };
const state = {
  environment: null, engine: "local", run: "", selected: null, snapshot: null, showScans: true,
  socket: null, controller: null, connected: false, lastMessage: 0, retry: 1000, retryTimer: null, comparisonTimer: null,
  controlToken: null, simBusy: false, stopping: false, stopped: false
};
// This display setting never changes the received or exported measurements.
const headingOffsets = new Map([["robot-01", Math.PI]]);
const canFlip = (robot) => state.environment === "real" && robot?.source === "ros2";
const headingOffset = (robot) => canFlip(robot) ? headingOffsets.get(robot.robot_id) ?? 0 : 0;
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (value, places = 0) => value == null || !Number.isFinite(value) ? "—" : value.toLocaleString(undefined, { minimumFractionDigits: places, maximumFractionDigits: places });
const robotName = (id) => id.startsWith("robot-") ? `Robot ${id.slice(6)}` : id;
const colorFor = (id) => colors[Math.max(0, state.snapshot.robots.findIndex(r => r.robot_id === id)) % colors.length];
const clock = (seconds) => new Date(seconds * 1000).toLocaleTimeString([], { hour12: false });
function text(id, value) { if ($(id).textContent !== value) $(id).textContent = value; }
function toast(message, error = false) {
  text("toast", message);
  $("toast").classList.toggle("error", error);
  $("toast").hidden = false;
}
function banner(tag, description, warning = false) {
  text("mode-tag", tag);
  $("mode-tag").classList.toggle("warning", warning);
  text("mode-description", description);
}

async function request(url, options = {}) {
  const response = await fetch(url, { cache: "no-store", signal: AbortSignal.timeout(8000), ...options });
  if (!response.ok) {
    const { detail } = await response.json().catch(() => ({}));
    throw new Error(typeof detail === "string" ? detail : `Request failed (${response.status})`);
  }
  return response;
}

async function loadControl(signal) {
  const control = await request("/api/control").then(response => response.json()).catch(() => null);
  if (signal.aborted || state.stopping) return;
  state.controlToken = control?.token;
  $("shutdown-button").disabled = !control?.shutdown_available || !state.controlToken;
  $("shutdown-button").title = $("shutdown-button").disabled
    ? "Open the dashboard on the collector PC to shut it down"
    : "Stop collection for every feed and end the local simulation";
  renderLocalControls();
}

// Each subscription owns its socket, pending reads and reconnect timer.
function disconnect() {
  state.controller?.abort();
  clearTimeout(state.retryTimer);
  clearInterval(state.comparisonTimer);
  state.comparisonTimer = null;
  if (state.socket) {
    state.socket.close();
    state.socket = null;
  }
}
function showStopped() {
  if (state.stopped) return;
  state.stopped = true;
  disconnect();
  connection(false, "Dashboard stopped");
  banner("STOPPED", "Open Start Dashboard.exe to start a fresh session. The archives are kept.");
  text("last-update", "COLLECTOR STOPPED · DISPLAYING LAST RECEIVED DATA");
  text("shutdown-button", "Dashboard stopped");
  $("shutdown-button").disabled = true;
  document.querySelectorAll("main button, main select, main input").forEach(el => { el.disabled = true; });
  toast("Dashboard shut down. Physical robots and external Gazebo run independently.");
}
function connection(connected, message = connected ? "Stream connected" : "Reconnecting") {
  state.connected = connected;
  $("connection").classList.toggle("waiting", !connected);
  $("connection").querySelector("span").textContent = message;
  document.body.classList.toggle("disconnected", !connected);
  $("export-toggle").disabled = !connected || !state.snapshot?.run_id;
  if (!connected) {
    text("stream-label", "LAST SNAPSHOT");
    if (state.snapshot && !state.stopped) banner("DISCONNECTED", "Showing the last readings while the collector reconnects.", true);
    renderLocalControls();
  }
}

function selectFeed(environment, run = "") {
  if (state.stopped) return;
  state.environment = environment;
  state.run = run;
  state.retry = 1000;
  state.showScans = true;
  $("changes-only").checked = false;
  clearReadings();
  connect();
}
function clearReadings() {
  state.snapshot = null;
  state.lastMessage = 0;
  state.selected = null;
  $("readings").hidden = $("toast").hidden = $("sim-controls").hidden = true;
  $("run-select").replaceChildren(new Option("Latest run", ""));
  $("run-select").disabled = true;
  $("comparison-rows").innerHTML = '<tr><td colspan="7" class="empty-cell">Waiting for experiment events</td></tr>';
  $("quarantine-details").open = false;
  $("mode-banner").classList.remove("with-controls");
  closeExport();
  text("last-update", "Awaiting first snapshot");
  banner("WAITING", "Connecting to the collector…");
  connection(false, "Connecting");
}
function showSource() {
  const env = state.environment;
  const simulation = env === "local" || env === "gazebo";
  if (simulation) state.engine = env;
  $("source-controls").hidden = env === "demo";
  $("engine-controls").hidden = !simulation;
  $("change-filter").hidden = !simulation;
  $("event-caption").hidden = simulation;
  $("demo-controls").hidden = env !== "demo";
  $("latest-button").hidden = !state.run;
  $("mode-banner").classList.toggle("live", env === "real");
  $("mode-banner").classList.toggle("simulation", simulation);
  $("source-real").setAttribute("aria-pressed", env === "real");
  $("source-simulation").setAttribute("aria-pressed", simulation);
  $("engine-local").setAttribute("aria-pressed", env === "local");
  $("engine-gazebo").setAttribute("aria-pressed", env === "gazebo");
}

async function connect() {
  if (state.stopped) return;
  disconnect();
  state.controller = new AbortController();
  const { signal } = state.controller;
  state.simBusy = false;
  if (state.environment) showSource();

  function retry() {
    if (signal.aborted) return;
    connection(false);
    state.retryTimer = setTimeout(connect, state.retry);
    state.retry = Math.min(10000, state.retry * 2);
  }

  let health;
  try {
    health = await (await request("/api/health")).json();
  } catch {
    retry();
    return;
  }
  if (signal.aborted) return;
  if (health.status === "stopping") return showStopped();
  loadControl(signal);
  const available = health.environments ?? {};
  if (!state.environment) {
    if (available.gazebo && !available.local) state.engine = "gazebo";
    state.environment = health.mode === "demo" ? "demo" : available.real ? "real" : state.engine;
  }
  showSource();
  const env = state.environment;
  if (env === "demo" ? health.mode !== "demo" : !available[env]) {
    clearReadings();
    connection(false, "Feed unavailable");
    banner("SETUP NEEDED", health.errors?.[env] || "This feed is unavailable. Check the collector setup.", true);
    state.retryTimer = setTimeout(connect, 5000);
    return;
  }

  const url = new URL(`${feeds[env]}/stream`, location.href);
  url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
  if (state.run) url.searchParams.set("run_id", state.run);
  const socket = new WebSocket(url);
  state.socket = socket;
  socket.onclose = retry;
  socket.onmessage = (event) => {
    if (signal.aborted) return;
    const snapshot = JSON.parse(event.data);
    if (snapshot.environment !== env) return socket.close();
    if (snapshot.shutting_down) return showStopped();
    const restarted = state.snapshot && state.snapshot.collection.id !== snapshot.collection.id;
    if (restarted || (state.run && state.run !== snapshot.run_id)) return selectFeed(env);
    state.snapshot = snapshot;
    state.lastMessage = Date.now();
    state.retry = 1000;
    if (!snapshot.robots.some(r => r.robot_id === state.selected)) state.selected = snapshot.robots[0]?.robot_id;
    connection(true);
    render();
    if (!state.comparisonTimer) {
      comparison();
      state.comparisonTimer = setInterval(comparison, 5000);
    }
  };
}

function renderBanner(online, stale) {
  if (!state.connected) return;
  const { environment, run, snapshot: s } = state;
  const sim = s.simulation;
  const live = sim ? sim.status.toUpperCase() : s.demo_paused ? "PAUSED" : "LIVE";
  text("stream-label", run ? "PINNED RUN" : live);
  if (environment === "demo") {
    banner("SYNTHETIC FEED", `${s.robots.length} simulated robots · demonstration data`);
    text("pause-button", s.demo_paused ? "Resume feed" : "Pause feed");
  } else if (run) {
    banner("PINNED RUN", run);
  } else if (environment === "local") {
    const details = [`${sim.robots} robots`, sim.mode[0].toUpperCase() + sim.mode.slice(1), `${fmt(sim.time_s, 1)} s`];
    if (sim.crashed.length) details.push(`${sim.crashed.length} crashed`);
    if (sim.status === "idle") banner("READY", "Choose a fleet size and movement, then press Start.");
    else if (sim.status === "error") banner("ERROR", sim.error || "The simulation stopped unexpectedly.", true);
    else banner(sim.status.toUpperCase(), details.join(" · "), sim.status === "paused");
  } else {
    const gazebo = environment === "gazebo";
    const tag = gazebo ? "GAZEBO" : "REAL LIFE";
    if (online) banner(tag, `Receiving telemetry · session started ${clock(s.collection.started_at)}`);
    else if (stale) banner(tag, "No fresh telemetry · showing the last readings", true);
    else banner(tag, gazebo ? "Waiting for Gazebo to send telemetry." : "Waiting for a paired robot to send telemetry.");
  }
}

function render() {
  if (state.stopped || !state.snapshot) return;
  const s = state.snapshot, p = s.pipeline;
  $("readings").hidden = false;
  $("sim-controls").hidden = state.environment !== "local" || Boolean(state.run);
  $("mode-banner").classList.toggle("with-controls", !$("sim-controls").hidden);
  renderLocalControls();
  const options = '<option value="">Latest run</option>' + s.runs.map(r => `<option value="${esc(r.run_id)}">${esc(r.run_id)}</option>`).join("");
  if ($("run-select").innerHTML !== options) $("run-select").innerHTML = options;
  $("run-select").value = state.run;
  $("run-select").disabled = !s.runs.length;
  const online = s.robots.filter(r => r.status === "online").length;
  const stale = s.robots.filter(r => r.status === "stale").length;
  renderBanner(online, stale);
  $("online-count").innerHTML = `${online}<small> / ${s.robots.length}</small>`;
  text("online-caption", `${stale} stale · ${s.robots.length - stale - online} awaiting first signal`);
  text("event-rate", fmt(p.events_per_s, 1)); text("event-age", fmt(p.p95_event_age_ms)); text("retained-count", fmt(p.accepted));
  text("event-age-caption", p.future_timestamps ? "Clock offset · future samples excluded" :
    s.clock === "simulation" ? "At ingestion · computer clock" : "At ingestion · requires aligned clocks");
  text("fleet-size", String(s.robots.length).padStart(2, "0"));
  renderRobots(); renderSelected(); renderEvents(); renderQuality(); renderCanvases();
  $("chart-legend").innerHTML = s.robots.map(r => `<span><i style="background:${colorFor(r.robot_id)}"></i>${esc(robotName(r.robot_id))}</span>`).join("");
  const simulationClock = s.clock === "simulation";
  text("clock-note", simulationClock ? "Experiment timings use simulation time." : "Timings use wall time. Keep device clocks synchronized.");
  text("last-update", `UPDATED ${clock(s.server_time)} · ${simulationClock ? "SIMULATION CLOCK" : "WALL CLOCK"}`);
}
function isCrashed(robot) {
  const { simulation, run_id } = state.snapshot;
  return simulation && simulation.run_id === run_id && simulation.crashed.includes(robot.robot_id);
}
function renderRobots() {
  const { robots } = state.snapshot;
  const list = $("robot-list");
  const ids = robots.map(r => r.robot_id).join("|");
  if (list.dataset.ids !== ids) {
    list.dataset.ids = ids;
    list.replaceChildren(...robots.map(r => {
      const button = document.createElement("button"); button.className = "robot-card"; button.dataset.robot = r.robot_id;
      button.addEventListener("click", () => { state.selected = r.robot_id; render(); }); return button;
    }));
    if (!robots.length) list.innerHTML = '<p class="empty-cell">Robots appear here when telemetry arrives.</p>';
  }
  for (const r of robots) {
    const button = [...list.children].find(el => el.dataset.robot === r.robot_id);
    const p = r.payload, color = colorFor(r.robot_id);
    const crashed = isCrashed(r);
    const unavailable = p.battery_pct == null && (state.environment === "local" || state.environment === "gazebo");
    const battery = unavailable ? '<span class="no-battery">Battery N/A</span>'
      : `<span class="battery-track"><span class="battery-fill" style="display:block;width:${p.battery_pct ?? 0}%;background:${color}"></span></span><span>${fmt(p.battery_pct)}%</span>`;
    button.classList.toggle("selected", r.robot_id === state.selected); button.setAttribute("aria-pressed", String(r.robot_id === state.selected));
    button.innerHTML = `
      <div class="robot-top">
        <span class="robot-identity"><span class="robot-number" style="color:${color}">${esc(r.robot_id.slice(-2))}</span>${esc(robotName(r.robot_id))}</span>
        ${crashed ? '<span class="robot-state crashed">Crashed</span>' : ""}
        <span class="robot-state ${esc(r.status)}"><i class="tiny-dot"></i>${esc(r.status)}</span>
      </div>
      <div class="robot-bottom">${battery}<span>·</span><span>${fmt(p.linear_m_s, 2)} m/s</span>
        <span class="right">${r.clock_skew ? "clock skew" : r.age_s == null ? "no data" : `${fmt(r.age_s, 1)}s ago`}</span>
      </div>`;
  }
}
function renderSelected() {
  const r = state.snapshot.robots.find(r => r.robot_id === state.selected);
  const p = r?.payload ?? {}, scan = p.scan;
  text("selected-name", r ? robotName(r.robot_id) : "Robot");
  text("scan-description", scan ? `${scan.ranges_m.length} retained rays / ${scan.original_count} original · ${r.status === "stale" ? "last received sample" : "sensor frame"}` : "No recent LiDAR measurement available");
  text("scan-badge", scan ? r.status === "stale" ? "STALE SCAN" : `${fmt(scan.range_max_m, 1)}m RANGE` : "NO SCAN");
  $("nearest-value").innerHTML = `${fmt(r?.nearest_obstacle_m, 2)}<small> m</small>`;
  $("speed-value").innerHTML = `${fmt(p.linear_m_s, 2)}<small> m/s</small>`;
  $("outbox-value").innerHTML = `${fmt(p.outbox_pending)}<small> queued</small>`;
  text("topic-ages", "At sample · " + ["odom", "scan", "battery"].map(topic => `${topic} ${p.topic_age_s?.[topic] == null ? "unavailable" : `${fmt(p.topic_age_s[topic], 1)}s`}`).join("   ·   "));
}

function renderEvents() {
  const changes = $("changes-only").checked;
  const events = changes ? state.snapshot.recent_changes : state.snapshot.recent_events;
  const empty = changes ? "No decisions or faults in this run yet." : "No events in this run yet.";
  $("event-rows").innerHTML = events.length ? events.map(e => {
    const fault = e.kind.startsWith("fault") || e.kind === "recovered";
    const style = fault ? "fault" : e.kind === "telemetry" ? "" : "protocol";
    const detail = fault ? e.payload.target_id : e.kind === "decision" ? e.payload.value : "";
    return `<tr><td>${clock(e.received_at)}</td>
      <td style="color:${colorFor(e.robot_id)}">${esc(e.robot_id)}</td>
      <td><span class="event-kind ${style}">${esc(e.kind)}</span> ${esc(detail)}</td>
      <td>#${e.sequence}</td><td>${esc(e.source)}</td></tr>`;
  }).join("") : `<tr><td colspan="5" class="empty-cell">${empty}</td></tr>`;
}
$("changes-only").onchange = () => { if (state.snapshot) renderEvents(); };
function renderQuality() {
  const p = state.snapshot.pipeline, total = p.accepted + p.duplicate + p.rejected;
  for (const type of ["accepted", "duplicate", "rejected"]) {
    text(`quality-${type}-count`, fmt(p[type])); $(`quality-${type}`).style.width = `${total ? p[type] / total * 100 : 0}%`;
  }
  text("gap-count", fmt(p.sequence_gaps));
  $("quarantine-list").innerHTML = state.snapshot.quarantine.map(q => `<p>${clock(q.received_at)} · ${esc(q.reason)}</p>`).join("") || "No rejected receipts.";
}
async function comparison() {
  const { signal } = state.controller;
  try {
    const runs = await (await request(`${feeds[state.environment]}/compare`)).json();
    if (signal.aborted) return;
    $("comparison-rows").innerHTML = runs.length ? runs.map(r => `<tr>
      <td><span class="run-name" title="${esc(r.run_id)}">${esc(r.run_id)}</span><span class="run-scenario">${esc(r.scenario)}${r.seed == null ? "" : ` · seed ${r.seed}`}</span></td>
      <td>${esc(r.protocol)}</td>
      <td>${r.expected_deliveries ? `${fmt(r.delivery_pct, 1)}% <span class="run-scenario">${r.delivered} / ${r.expected_deliveries} recipients</span>` : "—"}</td>
      <td>${r.delivery_mean_ms == null ? "—" : `${fmt(r.delivery_mean_ms, 1)} ms`}</td>
      <td>${r.injected_faults ? `${r.detected_faults} / ${r.injected_faults}` : "—"}</td>
      <td>${r.detection_mean_ms == null ? "—" : `${fmt(r.detection_mean_ms, 1)} ms`}</td>
      <td>${r.recovery_mean_ms == null ? "—" : `${fmt(r.recovery_mean_ms, 1)} ms`}</td>
    </tr>`).join("") : '<tr><td colspan="7" class="empty-cell">Protocol metrics appear when the first messages arrive.</td></tr>';
  } catch { /* The WebSocket reports connectivity. */ }
}

function canvas(id) {
  const el = $(id), rect = el.getBoundingClientRect(), ratio = Math.min(2, window.devicePixelRatio || 1);
  if (!rect.width || !rect.height) return null;
  el.width = Math.round(rect.width * ratio); el.height = Math.round(rect.height * ratio);
  const ctx = el.getContext("2d"); ctx.scale(ratio, ratio); ctx.font = '10px "Segoe UI", sans-serif';
  return { ctx, w: rect.width, h: rect.height };
}
function emptyCanvas(c, message) { c.ctx.fillStyle = "#829aa9"; c.ctx.textAlign = "center"; c.ctx.fillText(message, c.w / 2, c.h / 2); }
function drawArena(ctx, arena, xy, scale) {
  const [left, top] = xy({ x_m: -arena.half_x, y_m: arena.half_y });
  const width = arena.half_x * 2 * scale, height = arena.half_y * 2 * scale;
  ctx.lineWidth = 1.5;
  ctx.fillStyle = "#18334740";
  ctx.strokeStyle = "#4e718a";
  ctx.fillRect(left, top, width, height);
  ctx.strokeRect(left, top, width, height);
  ctx.fillStyle = "#203746";
  for (const [x, y, radius] of arena.pillars) {
    const [px, py] = xy({ x_m: x, y_m: y });
    ctx.beginPath();
    ctx.arc(px, py, radius * scale, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
  }
}

function drawMarkers({ ctx, w, h }, robots, xy) {
  const markers = robots.map(robot => {
    const [x, y] = xy(robot.payload.pose);
    const color = isCrashed(robot) ? "#ff8e94" : colorFor(robot.robot_id);
    return { robot, x, y, color, selected: robot.robot_id === state.selected };
  });
  const labels = [];
  for (const m of markers) {
    const { x, y, robot, selected, color } = m;
    const nearest = Math.min(...markers.filter(other => other !== m).map(other => Math.hypot(x - other.x, y - other.y)));
    m.radius = Math.max(6, Math.min(selected ? 21 : 16, nearest * (selected ? .5 : .4)));
    ctx.save();
    ctx.translate(x, y);
    ctx.fillStyle = color + (selected ? "30" : "15");
    ctx.strokeStyle = color;
    ctx.lineWidth = selected ? 1.7 : 1;
    if (robot.status !== "online" || isCrashed(robot)) ctx.setLineDash([3, 3]);
    ctx.beginPath();
    ctx.arc(0, 0, m.radius, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
    ctx.rotate(-(robot.payload.pose.yaw_rad + headingOffset(robot)));
    const size = Math.min(1, m.radius / 14);
    ctx.scale(size, size);
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.moveTo(10, 0);
    ctx.lineTo(-6, -6);
    ctx.lineTo(-3, 0);
    ctx.lineTo(-6, 6);
    ctx.closePath();
    ctx.fill();
    ctx.restore();
    labels.push({ x, y, halfW: m.radius, halfH: m.radius });
  }

  // Starting positions can be only half a metre apart. Give the selected label first choice.
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.lineWidth = 3;
  ctx.strokeStyle = "#0e181f";
  ctx.font = '10px "Segoe UI", sans-serif';
  for (const { robot, x, y, radius, color } of markers.sort((a, b) => b.selected - a.selected)) {
    const name = robotName(robot.robot_id);
    for (const label of [name, robot.robot_id.replace(/^robot-/, "")]) {
      const halfW = ctx.measureText(label).width / 2 + 3;
      const dx = halfW + radius + 3, dy = radius + 10;
      const candidates = [[x, y - dy], [x + dx, y], [x - dx, y], [x, y + dy]];
      const pos = candidates.find(([px, py]) => px > halfW && px < w - halfW && py > 12 && py < h - 26 &&
        labels.every(box => Math.abs(px - box.x) > box.halfW + halfW || Math.abs(py - box.y) > box.halfH + 6));
      if (!pos) continue;
      labels.push({ x: pos[0], y: pos[1], halfW, halfH: 6 });
      ctx.strokeText(label, ...pos);
      ctx.fillStyle = color;
      ctx.fillText(label, ...pos);
      break;
    }
  }
}

function drawMap() {
  const c = canvas("map-canvas"); if (!c) return;
  const { ctx, w, h } = c, s = state.snapshot;
  const selected = s.robots.find(r => r.robot_id === state.selected), pose = selected?.payload.pose;
  const robots = pose?.map_id ? s.robots.filter(r => r.payload.pose?.map_id === pose.map_id) : pose ? [selected] : [];
  const arena = s.simulation?.arena;
  const description = arena ? `Local 2D arena · ${arena.half_x * 2} × ${arena.half_y * 2} m`
    : pose?.map_id ? `Shared frame · ${pose.map_id}` : pose ? `Local odometry · ${selected.robot_id}` : "Waiting for odometry";
  text("map-description", description);
  const offset = headingOffset(selected), headingToggle = $("heading-toggle");
  headingToggle.hidden = !canFlip(selected);
  const scanToggle = $("scan-toggle"); scanToggle.hidden = !pose?.map_id; scanToggle.setAttribute("aria-pressed", String(state.showScans));
  headingToggle.disabled = state.stopped || !pose;
  headingToggle.setAttribute("aria-pressed", String(Boolean(offset)));
  headingToggle.title = `${selected ? robotName(selected.robot_id) : "Selected robot"}: display offset ${offset ? "180" : "0"}°. Click to flip the arrow.`;
  text("frame-note", arena ? "Shared map · walls and pillars from Local 2D." : pose?.map_id ? "All poses share a map." : "Independent odometry frames stay separate.");
  text("pose-count", `${robots.length} ${robots.length === 1 ? "pose" : "poses"}`);
  if (!robots.length && !arena) return emptyCanvas(c, "Waiting for a robot position");
  const historyFor = (r) => r.history.filter(a => a.pose && a.pose.map_id === pose.map_id && (pose.map_id || a.pose.frame_id === pose.frame_id));
  let midX = 0, midY = 0, scale;
  if (arena) {
    scale = Math.min((w - 48) / (2 * arena.half_x), (h - 60) / (2 * arena.half_y));
  } else {
    const points = robots.flatMap(r => [r.payload.pose, ...historyFor(r).map(p => p.pose)]);
    const xs = points.map(p => p.x_m), ys = points.map(p => p.y_m);
    midX = (Math.min(...xs) + Math.max(...xs)) / 2;
    midY = (Math.min(...ys) + Math.max(...ys)) / 2;
    scale = Math.min((w - 110) / Math.max(10, Math.max(...xs) - Math.min(...xs) + 3), (h - 75) / Math.max(7, Math.max(...ys) - Math.min(...ys) + 3));
  }
  if (scale <= 0) return;
  const xy = p => [w / 2 + (p.x_m - midX) * scale, (h - 20) / 2 - (p.y_m - midY) * scale];
  const step = Math.max(1, Math.ceil(28 / scale));
  ctx.strokeStyle = "#21333d"; ctx.lineWidth = .6; ctx.fillStyle = "#566e7b"; ctx.textAlign = "center"; ctx.font = '8px "Segoe UI", sans-serif';
  for (let x = Math.floor(midX - w / scale / 2); x < midX + w / scale / 2; x += step) { const [px] = xy({ x_m: x, y_m: 0 }); ctx.beginPath(); ctx.moveTo(px, 0); ctx.lineTo(px, h); ctx.stroke(); if (px > 30 && px < w - 30) ctx.fillText(String(x), px, 13); }
  for (let y = Math.floor(midY - h / scale / 2); y < midY + h / scale / 2; y += step) { const [, py] = xy({ x_m: 0, y_m: y }); ctx.beginPath(); ctx.moveTo(0, py); ctx.lineTo(w, py); ctx.stroke(); }
  if (arena) drawArena(ctx, arena, xy, scale);
  const frozen = arena && (s.run_id !== s.simulation.run_id || ["paused", "stopped"].includes(s.simulation.status));
  for (const r of robots) {
    const sc = r.payload.scan, rp = r.payload.pose;
    if (state.showScans && pose.map_id && sc && (r.status !== "stale" || frozen)) {
      ctx.fillStyle = colorFor(r.robot_id); ctx.globalAlpha = .45;
      sc.ranges_m.forEach((distance, index) => {
        if (distance == null) return;
        const angle = rp.yaw_rad + sc.angle_min_rad + index * sc.angle_increment_rad;
        const [px, py] = xy({ x_m: rp.x_m + distance * Math.cos(angle), y_m: rp.y_m + distance * Math.sin(angle) });
        ctx.fillRect(px - 1, py - 1, 2, 2);
      });
    }
    ctx.strokeStyle = colorFor(r.robot_id); ctx.globalAlpha = .4; ctx.lineWidth = 1.8; ctx.beginPath();
    historyFor(r).forEach(({ pose }, index) => {
      const [x, y] = xy(pose);
      if (index) ctx.lineTo(x, y); else ctx.moveTo(x, y);
    });
    ctx.stroke();
    ctx.globalAlpha = 1;
  }
  drawMarkers(c, robots, xy);
}
function drawLidar() {
  const c = canvas("lidar-canvas"); if (!c) return;
  const r = state.snapshot.robots.find(r => r.robot_id === state.selected), scan = r?.payload.scan;
  if (!scan) { emptyCanvas(c, "No fresh scan"); return; }
  const { ctx, w, h } = c, cx = w / 2, cy = h / 2 + 2, radius = Math.min(w / 2 - 25, h / 2 - 26), color = colorFor(r.robot_id);
  ctx.strokeStyle = "#2a3c46"; ctx.lineWidth = .7; ctx.textAlign = "left"; ctx.font = '8px "Segoe UI", sans-serif';
  for (let i = 1; i <= 4; i++) { ctx.beginPath(); ctx.arc(cx, cy, radius * i / 4, 0, Math.PI * 2); ctx.stroke(); ctx.fillStyle = "#607f90"; ctx.fillText(`${fmt(scan.range_max_m * i / 4, 1)}m`, cx + 4, cy - radius * i / 4 + 10); }
  ctx.beginPath(); ctx.moveTo(cx - radius, cy); ctx.lineTo(cx + radius, cy); ctx.moveTo(cx, cy - radius); ctx.lineTo(cx, cy + radius); ctx.stroke();
  scan.ranges_m.forEach((distance, index) => { if (distance == null) return; const angle = scan.angle_min_rad + index * scan.angle_increment_rad, radial = distance / scan.range_max_m * radius, x = cx - Math.sin(angle) * radial, y = cy - Math.cos(angle) * radial; ctx.fillStyle = distance < .5 ? "#efbd72" : color; ctx.beginPath(); ctx.arc(x, y, 2, 0, Math.PI * 2); ctx.fill(); });
  ctx.fillStyle = color; ctx.beginPath(); ctx.moveTo(cx, cy - 7); ctx.lineTo(cx - 4, cy + 4); ctx.lineTo(cx + 4, cy + 4); ctx.closePath(); ctx.fill(); ctx.fillStyle = "#91a9b6"; ctx.textAlign = "center"; ctx.fillText("FORWARD", cx, 15);
}
function drawSpeed() {
  const c = canvas("speed-canvas"); if (!c) return;
  const { ctx, w, h } = c, robots = state.snapshot.robots, points = robots.flatMap(r => r.history.filter(p => p.speed != null));
  if (!points.length) { emptyCanvas(c, "Speed history appears after odometry arrives"); return; }
  const end = Math.max(...points.map(p => p.t)), start = Math.min(...points.map(p => p.t)), duration = Math.max(1, end - start), max = Math.max(.2, ...points.map(p => Math.abs(p.speed))) * 1.2, negative = points.some(p => p.speed < 0), min = negative ? -max : 0;
  const left = 42, right = w - 18, top = 28, bottom = h - 33, px = t => left + (t - start) / duration * (right - left), py = v => bottom - (v - min) / (max - min) * (bottom - top);
  ctx.font = '9px "Segoe UI", sans-serif'; ctx.lineWidth = .6; ctx.strokeStyle = "#2b3b46"; ctx.fillStyle = "#7e98a7";
  for (let i = 0; i <= 4; i++) { const value = min + (max - min) * i / 4, y = py(value); ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(right, y); ctx.stroke(); ctx.textAlign = "right"; ctx.fillText(value.toFixed(2), left - 9, y + 3); }
  ctx.textAlign = "left"; ctx.fillText(clock(start), left, h - 12); ctx.textAlign = "right"; ctx.fillText(clock(end), right, h - 12);
  for (const r of robots) { ctx.strokeStyle = colorFor(r.robot_id); ctx.lineWidth = r.robot_id === state.selected ? 2 : 1.3; ctx.globalAlpha = r.robot_id === state.selected ? 1 : .65; ctx.beginPath(); let previous = null; for (const p of r.history) { if (p.speed == null) { previous = null; continue; } if (!previous || p.t - previous.t > 3) ctx.moveTo(px(p.t), py(p.speed)); else ctx.lineTo(px(p.t), py(p.speed)); previous = p; } ctx.stroke(); ctx.globalAlpha = 1; }
}
function renderCanvases() { if (state.snapshot) { drawMap(); drawLidar(); drawSpeed(); } }

function renderLocalControls() {
  const sim = state.snapshot?.simulation;
  if (state.environment !== "local" || !sim || state.stopped) return;

  const running = sim.status === "running", paused = sim.status === "paused";
  const active = running || paused;
  const count = $("sim-count"), mode = $("sim-mode"), target = $("sim-target");
  if (active && !state.simBusy) {
    count.value = String(sim.robots);
    mode.value = sim.mode;
  }
  if (target.length !== Number(count.value)) {
    target.replaceChildren(...Array.from({ length: Number(count.value) }, (_, index) => {
      const id = `robot-0${index + 1}`;
      return new Option(robotName(id), id);
    }));
  }

  let hint = "";
  if (state.run) hint = "Return to the latest run to control the simulation.";
  else if (!state.connected) hint = "Waiting for the collector to reconnect.";
  else if (!state.controlToken) hint = `Open the dashboard at http://127.0.0.1:${location.port} on the collector PC to use these controls.`;
  $("sim-hint").hidden = !hint;
  text("sim-hint", hint);

  const locked = Boolean(hint) || state.simBusy || state.stopping;
  const crashed = sim.crashed.includes(target.value);
  count.disabled = $("sim-start").disabled = locked || active;
  mode.disabled = locked || paused;
  $("sim-pause").disabled = $("sim-stop").disabled = locked || !active;
  $("sim-pause").classList.toggle("resume", paused);
  $("sim-pause").querySelector("span").textContent = paused ? "Resume" : "Pause";
  target.disabled = locked || !running;
  $("sim-crash").disabled = target.disabled || crashed;
  $("sim-recover").disabled = target.disabled || !crashed;
}

async function localCommand(action, options = {}) {
  if (state.environment !== "local" || !state.controlToken || !state.connected ||
      state.simBusy || state.run || state.stopped || state.stopping) return;
  const { signal } = state.controller;
  state.simBusy = true;
  renderLocalControls();
  $("toast").hidden = true;
  try {
    const response = await request("/local/api/control", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-SwarmLink-Control": state.controlToken },
      body: JSON.stringify({ action, run_id: action === "start" ? undefined : state.snapshot.run_id, ...options })
    });
    const sim = await response.json();
    if (signal.aborted) return;
    if (action === "start") return selectFeed("local");
    state.snapshot.simulation = sim;
  } catch (error) {
    if (!signal.aborted) toast(error.message, true);
  } finally {
    if (!signal.aborted) {
      state.simBusy = false;
      render();
    }
  }
}

$("source-real").onclick = () => selectFeed("real");
$("source-simulation").onclick = () => selectFeed(state.engine);
$("engine-local").onclick = () => selectFeed("local");
$("engine-gazebo").onclick = () => selectFeed("gazebo");
$("latest-button").onclick = () => selectFeed(state.environment);
$("run-select").onchange = (event) => selectFeed(state.environment, event.target.value);
$("sim-count").onchange = $("sim-target").onchange = renderLocalControls;
$("sim-start").onclick = () => localCommand("start", { robots: Number($("sim-count").value), mode: $("sim-mode").value });
$("sim-pause").onclick = () => localCommand(state.snapshot?.simulation?.status === "paused" ? "resume" : "pause");
$("sim-stop").onclick = () => localCommand("stop");
$("sim-mode").onchange = () => {
  if (state.snapshot?.simulation?.status === "running") localCommand("mode", { mode: $("sim-mode").value });
};
$("sim-crash").onclick = () => localCommand("crash", { robot_id: $("sim-target").value });
$("sim-recover").onclick = () => localCommand("recover", { robot_id: $("sim-target").value });

$("shutdown-button").onclick = async () => {
  if (state.stopped || state.stopping || !state.controlToken) return;
  state.stopping = true;
  $("shutdown-button").disabled = true;
  text("shutdown-button", "Shutting down…");
  renderLocalControls();
  try {
    await request("/api/shutdown", { method: "POST", headers: { "X-SwarmLink-Control": state.controlToken } });
    showStopped();
  } catch (error) {
    if (state.stopped) return;
    state.stopping = false;
    text("shutdown-button", "Shut down dashboard");
    $("shutdown-button").disabled = false;
    toast(error.message, true);
    renderLocalControls();
  }
};

$("scan-toggle").onclick = () => { state.showScans = !state.showScans; drawMap(); };
$("heading-toggle").onclick = () => {
  const robot = state.snapshot?.robots.find(r => r.robot_id === state.selected);
  if (state.stopped || !canFlip(robot) || !robot.payload.pose) return;
  headingOffsets.set(robot.robot_id, headingOffset(robot) ? 0 : Math.PI);
  drawMap();
};

function closeExport() {
  $("export-menu").hidden = true;
  $("export-toggle").setAttribute("aria-expanded", "false");
}
$("export-toggle").onclick = () => {
  $("export-menu").hidden = !$("export-menu").hidden;
  $("export-toggle").setAttribute("aria-expanded", String(!$("export-menu").hidden));
};
document.addEventListener("click", event => { if (!event.target.closest(".export-wrap")) closeExport(); });
document.addEventListener("keydown", event => { if (event.key === "Escape") closeExport(); });
$("export-menu").onclick = async (event) => {
  const format = event.target.dataset.format, run = state.snapshot?.run_id;
  if (!format || !run || !state.connected) return;
  closeExport();
  const env = state.environment;
  const { signal } = state.controller;
  try {
    const response = await request(`${feeds[env]}/runs/${encodeURIComponent(run)}/export?format=${format}`, { signal });
    const blob = await response.blob();
    if (signal.aborted) return;
    const url = URL.createObjectURL(blob), a = document.createElement("a");
    a.href = url;
    a.download = `swarmlink-${env}-${run}.${format}`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast(`Downloaded ${a.download}`);
  } catch (error) {
    if (!signal.aborted) toast(error.message, true);
  }
};

async function demoAction(action) {
  if (state.environment !== "demo" || state.stopped) return;
  const { signal } = state.controller;
  try {
    await request(`/api/demo/${action}`, { method: "POST" });
    if (action === "interrupt" && !signal.aborted) toast("Synthetic dropout started for the last robot. It resumes after 12 seconds.");
  } catch (error) {
    if (!signal.aborted) toast(error.message, true);
  }
}
$("pause-button").onclick = () => demoAction("pause");
$("interrupt-button").onclick = () => demoAction("interrupt");

new ResizeObserver(renderCanvases).observe($("overview"));
setInterval(() => {
  if (state.stopped || !state.lastMessage) return;
  const delay = Date.now() - state.lastMessage;
  if (delay > 4000) {
    connection(false);
    text("last-update", `NO UPDATE FOR ${Math.floor(delay / 1000)}s · DISPLAYING LAST SNAPSHOT`);
  }
}, 1000);
connect();
