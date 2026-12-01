// Run with: node --test tests/js/server-stats.test.mjs
// Pure checks of the GET /api/stats payload handling: no DOM, no fetch.
import { test } from "node:test";
import assert from "node:assert/strict";
import { parseServerStats, daySummary, recentSamples } from "../../bluetti_monitor/web/stats.js";

const payload = {
  station: "AC50B-123",
  days: {
    "2025-11-18": {
      outNoChargeWh: 1200,
      outChargeWh: 300,
      inWh: 800,
      secCharging: 1800,
      secIdle: 5400,
      socMin: 20,
      socMax: 95,
    },
  },
  samples: [
    { t: 1000, soc: 50, acIn: 0, acOut: 100, dcOut: 0 },
    { t: 16000, soc: 51, acIn: 200, acOut: 0, dcOut: 10 },
  ],
};

test("accepts the server payload and keeps days and samples as they are", () => {
  const state = parseServerStats(payload);
  assert.notEqual(state, null);
  assert.deepEqual(state.days, payload.days);
  assert.deepEqual(state.samples, payload.samples);
});

test("server day totals feed daySummary without any browser integration", () => {
  const state = parseServerStats(payload);
  const s = daySummary(state, "2025-11-18");
  assert.equal(s.totalWh, 1500);
  assert.equal(s.inWh, 800);
  assert.equal(s.socMin, 20);
  assert.equal(s.socMax, 95);
  assert.equal(s.trackedHours, 2);
});

test("server samples feed recentSamples by timestamp in milliseconds", () => {
  const state = parseServerStats(payload);
  assert.deepEqual(
    recentSamples(state, 10000).map((p) => p.t),
    [16000],
  );
});

test("empty station response is a valid empty state", () => {
  const state = parseServerStats({ station: null, days: {}, samples: [] });
  assert.deepEqual(state, { days: {}, samples: [] });
});

test("malformed payloads are rejected so the caller keeps the last good data", () => {
  assert.equal(parseServerStats(null), null);
  assert.equal(parseServerStats("not json object"), null);
  assert.equal(parseServerStats({ station: null, samples: [] }), null);
  assert.equal(parseServerStats({ station: null, days: [], samples: [] }), null);
  assert.equal(parseServerStats({ station: null, days: {}, samples: "x" }), null);
});

test("samples without a numeric timestamp are dropped", () => {
  const state = parseServerStats({
    station: null,
    days: {},
    samples: [{ soc: 1 }, { t: "17", soc: 2 }, { t: 5, soc: 3, acIn: 0, acOut: 0, dcOut: 0 }],
  });
  assert.deepEqual(
    state.samples.map((s) => s.t),
    [5],
  );
});
