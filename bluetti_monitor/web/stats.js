// Pure statistics logic: no DOM, no storage access, so it can be unit-tested with node.
//
// Energy is integrated from power over the time between two consecutive readings:
//   Wh += W * seconds / 3600
// Output power = AC output + DC output. A reading counts as "charging" when AC input > 0.

export const STATS_KEY = "bluetti-monitor.stats.v1";

// One statistics record per station, so two batteries never mix their energy.
export function statsKeyFor(deviceId) {
  return `${STATS_KEY}:${deviceId}`;
}
export const MAX_GAP_S = 60; // longer gaps (sleep, outage) are not integrated
export const SAMPLE_EVERY_MS = 15000; // stored chart samples: one per 15 s
export const SAMPLE_RETENTION_MS = 24 * 3600 * 1000;
export const DAY_MS = 24 * 3600 * 1000;

export function emptyState() {
  return { version: 1, lastUpdated: null, last: null, lastSampleAt: 0, days: {}, samples: [] };
}

const pad = (n) => String(n).padStart(2, "0");

// Local calendar day, e.g. "2025-11-18".
export function dayKey(ms) {
  const d = new Date(ms);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

function emptyDay() {
  return {
    outNoChargeWh: 0,
    outChargeWh: 0,
    inWh: 0,
    secCharging: 0,
    secIdle: 0,
    socMin: null,
    socMax: null,
  };
}

// Returns a new state with one reading applied. Failed polls (connected false),
// repeated readings and out-of-order readings (not newer than the last one)
// leave the state unchanged.
export function recordSnapshot(state, snap) {
  const ms = snap.updated_at ? Date.parse(snap.updated_at) : NaN;
  if (!snap.connected || Number.isNaN(ms)) return state;
  if (state.lastUpdated !== null && ms <= state.lastUpdated) return state;

  const next = { ...state, days: { ...state.days }, samples: state.samples.slice() };
  const current = {
    soc: snap.battery_soc ?? null,
    acIn: snap.ac_input_power ?? 0,
    acOut: snap.ac_output_power ?? 0,
    dcOut: snap.dc_output_power ?? 0,
  };

  // Integrate the previous reading's power over the elapsed interval.
  if (state.last && state.lastUpdated !== null) {
    const dt = (ms - state.lastUpdated) / 1000;
    if (dt > 0 && dt <= MAX_GAP_S) {
      const key = dayKey(state.lastUpdated);
      const day = { ...emptyDay(), ...next.days[key] };
      const outWh = ((state.last.acOut + state.last.dcOut) * dt) / 3600;
      if (state.last.acIn > 0) {
        day.outChargeWh += outWh;
        day.inWh += (state.last.acIn * dt) / 3600;
        day.secCharging += dt;
      } else {
        day.outNoChargeWh += outWh;
        day.secIdle += dt;
      }
      next.days[key] = day;
    }
  }

  if (current.soc !== null) {
    const key = dayKey(ms);
    const day = { ...emptyDay(), ...next.days[key] };
    day.socMin = day.socMin === null ? current.soc : Math.min(day.socMin, current.soc);
    day.socMax = day.socMax === null ? current.soc : Math.max(day.socMax, current.soc);
    next.days[key] = day;
  }

  if (ms - state.lastSampleAt >= SAMPLE_EVERY_MS) {
    next.samples.push({ t: ms, soc: current.soc, acIn: current.acIn, acOut: current.acOut, dcOut: current.dcOut });
    next.lastSampleAt = ms;
    const cutoff = ms - SAMPLE_RETENTION_MS;
    next.samples = next.samples.filter((s) => s.t >= cutoff);
  }

  next.lastUpdated = ms;
  next.last = current;
  return next;
}

// Totals and rates for one calendar day.
export function daySummary(state, key) {
  const d = { ...emptyDay(), ...state.days[key] };
  const totalWh = d.outNoChargeWh + d.outChargeWh;
  const trackedS = d.secCharging + d.secIdle;
  return {
    key,
    totalWh,
    outNoChargeWh: d.outNoChargeWh,
    outChargeWh: d.outChargeWh,
    inWh: d.inWh,
    hoursCharging: d.secCharging / 3600,
    hoursIdle: d.secIdle / 3600,
    pctCharging: trackedS > 0 ? (d.secCharging / trackedS) * 100 : 0,
    avgOutW: trackedS > 0 ? totalWh / (trackedS / 3600) : 0,
    socMin: d.socMin,
    socMax: d.socMax,
    trackedHours: trackedS / 3600,
  };
}

// Last `days` calendar days ending today, oldest first, for bar charts.
export function dailySeries(state, days, nowMs) {
  const out = [];
  for (let i = days - 1; i >= 0; i--) {
    const ms = nowMs - i * DAY_MS;
    const key = dayKey(ms);
    const s = daySummary(state, key);
    out.push({
      key,
      label: new Date(ms).toLocaleDateString("es-ES", { weekday: "short", day: "numeric" }),
      outNoChargeWh: s.outNoChargeWh,
      outChargeWh: s.outChargeWh,
      inWh: s.inWh,
    });
  }
  return out;
}

// Stored samples with t >= sinceMs, oldest first.
export function recentSamples(state, sinceMs) {
  return state.samples.filter((s) => s.t >= sinceMs);
}

// Parses stored JSON defensively; anything unexpected starts from an empty state.
export function parseState(raw) {
  try {
    const parsed = JSON.parse(raw);
    if (parsed && parsed.version === 1 && parsed.days && Array.isArray(parsed.samples)) {
      return { ...emptyState(), ...parsed };
    }
  } catch (_) {
    /* corrupt or missing: start fresh */
  }
  return emptyState();
}

// Validates a GET /api/stats payload. Days and samples are already integrated by the
// server, so they are used as they are. Returns null when the shape is unexpected,
// so the caller can keep the last good data.
export function parseServerStats(payload) {
  if (!payload || typeof payload !== "object") return null;
  if (!payload.days || typeof payload.days !== "object" || Array.isArray(payload.days)) return null;
  if (!Array.isArray(payload.samples)) return null;
  return {
    days: payload.days,
    samples: payload.samples.filter((s) => s && typeof s.t === "number"),
  };
}

// Fields sent for one stored day and one stored sample, as the server expects them.
const IMPORT_DAY_KEYS = ["outNoChargeWh", "outChargeWh", "inWh", "secCharging", "secIdle", "socMin", "socMax"];
const IMPORT_NULLABLE_KEYS = ["socMin", "socMax"];

// Decides the one-time import of one station's browser-saved statistics. Returns null when
// there is nothing to send; otherwise the localStorage key to remove once the server has
// the data, and the POST body. Corrupt data becomes an empty import, never an error.
export function planLocalImport(deviceId, raw) {
  if (!deviceId || raw === null || raw === undefined) return null;
  const state = parseState(raw);

  const days = {};
  for (const [dayKeyName, day] of Object.entries(state.days)) {
    const source = day && typeof day === "object" ? day : {};
    const out = {};
    for (const field of IMPORT_DAY_KEYS) {
      out[field] = source[field] ?? (IMPORT_NULLABLE_KEYS.includes(field) ? null : 0);
    }
    days[dayKeyName] = out;
  }

  // A sample without an integer timestamp cannot be placed on a chart: dropped, so it cannot block the import.
  const samples = state.samples
    .filter((s) => s && Number.isInteger(s.t))
    .map((s) => ({ t: s.t, soc: s.soc ?? null, acIn: s.acIn ?? null, acOut: s.acOut ?? null, dcOut: s.dcOut ?? null }));

  return { key: statsKeyFor(deviceId), body: { station: deviceId, days, samples } };
}

// The server has the data when it answered 201 (imported) or 409 (it already had data):
// either way the local copy is obsolete. Anything else keeps the local copy for a retry.
export function isImportDone(status) {
  return status === 201 || status === 409;
}
