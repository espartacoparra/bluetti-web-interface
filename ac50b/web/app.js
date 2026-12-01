// Live dashboard: consumes /api/events (SSE) for live values, manages station
// selection, loads daily statistics from /api/stats, and renders values and charts.
// All station text goes through textContent, never innerHTML.
import {
  emptyState,
  parseServerStats,
  daySummary,
  dayKey,
  dailySeries,
  recentSamples,
  statsKeyFor,
  planLocalImport,
  isImportDone,
} from "./stats.js";
import { drawLines, drawBars } from "./charts.js";

const HOUR = 3600 * 1000;
const DAY = 24 * HOUR;
const CHART_EVERY_MS = 5000;
const STATS_EVERY_MS = 10000;
const STATS_ERROR_MS = 5000;

const el = (id) => document.getElementById(id);

// Statistics as returned by the server for the active station.
let stats = emptyState();
// Station whose statistics are loaded (serial, or address when there is no serial).
let statsStationId = null;
let statsErrorTimer = null;
let latest = null;
let lastChartDraw = 0;

const fmtNum = (v, digits = 0) => (v === null || v === undefined ? "--" : Number(v).toFixed(digits));

function fmtEnergy(wh) {
  if (wh === null || wh === undefined || Number.isNaN(wh)) return "--";
  if (Math.abs(wh) >= 1000) return `${(wh / 1000).toFixed(2)} kWh`;
  return `${wh.toFixed(0)} Wh`;
}

function fmtDuration(hours) {
  const totalMin = Math.round(hours * 60);
  const h = Math.floor(totalMin / 60);
  const m = totalMin % 60;
  return h > 0 ? `${h} h ${String(m).padStart(2, "0")} min` : `${m} min`;
}

const getCss = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

// ---------- statistics from the server ----------

// The server integrates energy; the browser only reads the totals and samples.
// On failure the last good statistics stay on screen and the error shows briefly.
async function loadStats() {
  const requestedId = statsStationId;
  try {
    const resp = await fetch("/api/stats", { cache: "no-store" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const parsed = parseServerStats(await resp.json());
    if (!parsed) throw new Error("respuesta inesperada");
    // The station changed while this request was in flight: drop the stale answer.
    if (requestedId !== statsStationId) return;
    stats = parsed;
  } catch (_) {
    showStatsError();
    return;
  }
  renderToday(Date.now());
  drawCharts(Date.now());
}

function showStatsError() {
  showError("No se pudieron cargar las estadísticas; se muestran los últimos datos.");
  clearTimeout(statsErrorTimer);
  statsErrorTimer = setTimeout(() => showError(latest?.error), STATS_ERROR_MS);
}

// Stations whose browser-saved statistics were already offered to the server in this page load.
const importAttempted = new Set();

// Moves this station's localStorage statistics to the server, once per page load. Never rejects.
// Network or 400 errors keep the local copy, so the next page load retries.
async function importLocalStats(serial) {
  if (importAttempted.has(serial)) return;
  importAttempted.add(serial);
  let raw;
  try {
    raw = localStorage.getItem(statsKeyFor(serial));
  } catch (_) {
    return; // storage not accessible: nothing to move
  }
  const plan = planLocalImport(serial, raw);
  if (!plan) return;
  try {
    const resp = await fetch("/api/stats/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(plan.body),
    });
    if (isImportDone(resp.status)) localStorage.removeItem(plan.key);
  } catch (_) {
    /* server not reachable: keep the local copy and retry on the next load */
  }
}

// ---------- rendering ----------

function showError(message) {
  const error = el("error");
  error.hidden = !message;
  error.textContent = message ? `Error: ${message}` : "";
}

function setStatus(snapshot) {
  const pill = el("status");
  if (snapshot.connected) {
    pill.textContent = "Conectado";
    pill.className = "pill pill-ok";
  } else if (snapshot.updated_at) {
    pill.textContent = "Sin conexión · último dato conocido";
    pill.className = "pill pill-bad";
  } else {
    pill.textContent = snapshot.device?.address ? "Conectando…" : "Sin estación seleccionada";
    pill.className = "pill pill-wait";
  }
}

function renderDeviceHeader(snapshot) {
  const d = snapshot.device;
  if (!d) {
    el("device-current").textContent = "Ninguna estación seleccionada.";
    return;
  }
  const parts = [d.name, d.serial ? `serie ${d.serial}` : null, d.address].filter(Boolean);
  el("device-current").textContent = `Activa: ${parts.join(" · ")}`;
}

function renderLive(snapshot) {
  setStatus(snapshot);
  renderDeviceHeader(snapshot);
  el("soc").textContent = fmtNum(snapshot.battery_soc);
  el("ring").style.setProperty("--soc", snapshot.battery_soc ?? 0);

  const charging = (snapshot.ac_input_power ?? 0) > 0;
  el("charge-state").textContent = !snapshot.updated_at ? "--" : charging ? "Cargando" : "Sin carga";

  el("ac-out").textContent = fmtNum(snapshot.ac_output_power);
  el("ac-in").textContent = fmtNum(snapshot.ac_input_power);
  el("dc-out").textContent = fmtNum(snapshot.dc_output_power);
  el("remaining").textContent = fmtNum(snapshot.time_remaining_hours, 1);

  el("updated").textContent = snapshot.updated_at
    ? `Última lectura: ${new Date(snapshot.updated_at).toLocaleTimeString("es-ES")}`
    : "Sin datos todavía.";
  showError(snapshot.error);
}

function renderToday(now) {
  const s = daySummary(stats, dayKey(now));
  el("today-total").textContent = fmtEnergy(s.totalWh);
  el("today-idle").textContent = fmtEnergy(s.outNoChargeWh);
  el("today-charge-out").textContent = fmtEnergy(s.outChargeWh);
  el("today-in").textContent = fmtEnergy(s.inWh);
  el("today-hours-charging").textContent = fmtDuration(s.hoursCharging);
  el("today-pct").textContent =
    s.trackedHours > 0 ? `${s.pctCharging.toFixed(0)} % del tiempo registrado` : "Sin tiempo registrado hoy";
  el("today-avg").textContent = s.trackedHours > 0 ? `${s.avgOutW.toFixed(0)} W` : "--";
  el("today-soc").textContent = s.socMin === null ? "--" : `${s.socMin}–${s.socMax} %`;
}

const timeLabel = (t) => new Date(t).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });

function drawCharts(now) {
  const socPoints = recentSamples(stats, now - DAY)
    .filter((p) => p.soc !== null)
    .map((p) => ({ t: p.t, v: p.soc }));
  drawLines(el("chart-soc"), {
    series: [{ color: getCss("--accent"), points: socPoints }],
    tMin: now - DAY,
    tMax: now,
    yMin: 0,
    yMax: 100,
    timeLabel,
  });

  const hour = recentSamples(stats, now - HOUR);
  drawLines(el("chart-power"), {
    series: [
      { color: getCss("--accent"), points: hour.map((p) => ({ t: p.t, v: p.acOut })) },
      { color: getCss("--warn"), points: hour.map((p) => ({ t: p.t, v: p.dcOut })) },
      { color: getCss("--ok"), points: hour.map((p) => ({ t: p.t, v: p.acIn })) },
    ],
    tMin: now - HOUR,
    tMax: now,
    yMin: 0,
    timeLabel,
  });

  drawBars(el("chart-days"), {
    unit: "Wh",
    bars: dailySeries(stats, 7, now).map((d) => ({
      label: d.label,
      segments: [
        { color: getCss("--accent"), value: d.outNoChargeWh },
        { color: getCss("--ok"), value: d.outChargeWh },
      ],
    })),
  });
}

// ---------- live stream ----------

function onSnapshot(snapshot) {
  latest = snapshot;
  const id = snapshot.device?.serial ?? snapshot.device?.address ?? null;
  if (id !== statsStationId) {
    // Another station is active: drop the previous station's statistics and reload.
    statsStationId = id;
    stats = emptyState();
    lastChartDraw = 0;
    const serial = snapshot.device?.serial ?? null;
    // With a serial, move the browser's copy first so the server's totals already include it.
    if (serial) importLocalStats(serial).then(loadStats);
    else loadStats();
  }
  renderLive(snapshot);
  const now = Date.now();
  renderToday(now);
  if (now - lastChartDraw >= CHART_EVERY_MS) {
    lastChartDraw = now;
    drawCharts(now);
  }
}

function connect() {
  const source = new EventSource("/api/events");
  source.onmessage = (event) => onSnapshot(JSON.parse(event.data));
  source.onerror = () => {
    const pill = el("status");
    pill.textContent = "Servidor no disponible · reintentando…";
    pill.className = "pill pill-bad";
  };
}

// ---------- station selection ----------

function renderDevices(state) {
  const list = el("device-list");
  list.replaceChildren();
  for (const device of state.devices) {
    const li = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "device-item";
    button.dataset.address = device.address;
    button.setAttribute("aria-current", String(device.address === state.active));

    const name = document.createElement("span");
    name.textContent = device.name || "AC50B";
    const address = document.createElement("small");
    address.textContent = device.address;
    button.append(name, address);
    button.addEventListener("click", () => selectDevice(device.address));

    li.append(button);
    list.append(li);
  }
  if (state.devices.length === 0 && state.scanned_at) {
    el("device-msg").hidden = false;
    el("device-msg").textContent = "No se encontraron estaciones cercanas. Revisa que estén encendidas y la app del teléfono cerrada.";
  } else {
    el("device-msg").hidden = true;
  }
}

async function postJson(url, body) {
  const resp = await fetch(url, {
    method: "POST",
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
  return resp.json();
}

async function scanDevices() {
  const button = el("scan");
  button.disabled = true;
  button.textContent = "Buscando…";
  try {
    renderDevices(await postJson("/api/devices/scan"));
  } catch (err) {
    showError(`No se pudo buscar estaciones (${err.message}).`);
  } finally {
    button.disabled = false;
    button.textContent = "Buscar estaciones";
  }
}

async function selectDevice(address) {
  for (const b of document.querySelectorAll(".device-item")) b.disabled = true;
  try {
    renderDevices(await postJson("/api/devices/select", { address }));
  } catch (err) {
    showError(`No se pudo cambiar de estación (${err.message}).`);
  } finally {
    for (const b of document.querySelectorAll(".device-item")) b.disabled = false;
  }
}

async function loadDevices() {
  try {
    const resp = await fetch("/api/devices");
    if (resp.ok) renderDevices(await resp.json());
  } catch (_) {
    /* server not reachable yet: the stream will retry */
  }
}

// ---------- wiring ----------

el("scan").addEventListener("click", scanDevices);

// Deleting statistics is an open decision: the button stays hidden and does nothing.
el("reset").hidden = true;
el("reset").addEventListener("click", () => {
  // no-op guard: deletion is not implemented yet
});

el("close-app").addEventListener("click", async () => {
  if (!window.confirm("¿Cerrar la aplicación? Se detendrá la lectura de la estación.")) return;
  try {
    await fetch("/api/shutdown", { method: "POST" });
  } catch (_) {
    /* the server may close the connection before answering: that is expected */
  }
  document.body.innerHTML =
    '<main class="card"><h1>Aplicación cerrada</h1><p class="muted">Ya podés cerrar esta pestaña.</p></main>';
});

window.addEventListener("resize", () => drawCharts(Date.now()));

renderToday(Date.now());
drawCharts(Date.now());
loadDevices();
loadStats();
setInterval(loadStats, STATS_EVERY_MS);
connect();
