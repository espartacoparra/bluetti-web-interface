// Run with: node --test tests/js/
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  statsKeyFor,
  STATS_KEY,
  emptyState,
  recordSnapshot,
  daySummary,
  dayKey,
  parseState,
  SAMPLE_EVERY_MS,
} from "../../bluetti_monitor/web/stats.js";

const snap = (iso, over = {}) => ({
  connected: true,
  updated_at: iso,
  battery_soc: 50,
  ac_input_power: 0,
  ac_output_power: 0,
  dc_output_power: 0,
  ...over,
});

// Local-time ISO strings so the day key is predictable in any timezone.
const at = (h, m = 0, s = 0) => new Date(2025, 10, 18, h, m, s).toISOString();

test("integrates output power into Wh while not charging", () => {
  let s = emptyState();
  s = recordSnapshot(s, snap(at(10), { ac_output_power: 360, dc_output_power: 0 }));
  s = recordSnapshot(s, snap(at(10, 0, 10), { ac_output_power: 360 }));
  // 360 W for 10 s = 1 Wh
  const day = daySummary(s, dayKey(Date.parse(at(10))));
  assert.ok(Math.abs(day.outNoChargeWh - 1) < 1e-9);
  assert.equal(day.outChargeWh, 0);
  assert.ok(Math.abs(day.hoursIdle - 10 / 3600) < 1e-9);
  assert.equal(day.pctCharging, 0);
});

test("splits consumption while charging from consumption while idle", () => {
  let s = emptyState();
  s = recordSnapshot(s, snap(at(12), { ac_input_power: 300, ac_output_power: 100 }));
  s = recordSnapshot(s, snap(at(12, 0, 36), { ac_input_power: 0, ac_output_power: 100 }));
  s = recordSnapshot(s, snap(at(12, 1, 36), { ac_input_power: 0, ac_output_power: 100 }));
  const day = daySummary(s, dayKey(Date.parse(at(12))));
  // 36 s charging: 300 W in, 100 W out
  assert.ok(Math.abs(day.inWh - (300 * 36) / 3600) < 1e-9);
  assert.ok(Math.abs(day.outChargeWh - (100 * 36) / 3600) < 1e-9);
  // 60 s idle at 100 W out
  assert.ok(Math.abs(day.outNoChargeWh - (100 * 60) / 3600) < 1e-9);
  assert.ok(day.pctCharging > 0 && day.pctCharging < 100);
});

test("failed polls and repeated readings are not counted twice", () => {
  let s = emptyState();
  const good = snap(at(9), { ac_output_power: 200 });
  s = recordSnapshot(s, good);
  s = recordSnapshot(s, snap(at(9, 0, 5), { ac_output_power: 200 }));
  const before = JSON.stringify(s);
  s = recordSnapshot(s, { ...good, connected: false });
  s = recordSnapshot(s, { ...good }); // same updated_at as the last good reading
  assert.equal(JSON.stringify(s), before);
});

test("gaps longer than MAX_GAP_S are not integrated", () => {
  let s = emptyState();
  s = recordSnapshot(s, snap(at(8), { ac_output_power: 1000 }));
  s = recordSnapshot(s, snap(at(9), { ac_output_power: 1000 })); // one hour later
  const day = daySummary(s, dayKey(Date.parse(at(8))));
  assert.equal(day.totalWh, 0);
});

test("tracks daily min and max state of charge", () => {
  let s = emptyState();
  s = recordSnapshot(s, snap(at(7), { battery_soc: 40 }));
  s = recordSnapshot(s, snap(at(7, 0, 10), { battery_soc: 45 }));
  s = recordSnapshot(s, snap(at(7, 0, 20), { battery_soc: 42 }));
  const day = daySummary(s, dayKey(Date.parse(at(7))));
  assert.equal(day.socMin, 40);
  assert.equal(day.socMax, 45);
});

test("stores chart samples at most once per SAMPLE_EVERY_MS", () => {
  let s = emptyState();
  s = recordSnapshot(s, snap(at(6)));
  s = recordSnapshot(s, snap(at(6, 0, 1)));
  s = recordSnapshot(s, snap(at(6, 0, 2)));
  assert.equal(s.samples.length, 1);
  s = recordSnapshot(s, snap(new Date(Date.parse(at(6)) + SAMPLE_EVERY_MS).toISOString()));
  assert.equal(s.samples.length, 2);
});

test("samples older than 24 hours are pruned", () => {
  let s = emptyState();
  s = recordSnapshot(s, snap(at(0)));
  s = recordSnapshot(s, snap(new Date(Date.parse(at(0)) + 25 * 3600 * 1000).toISOString()));
  assert.equal(s.samples.length, 1);
  assert.equal(s.samples[0].t, Date.parse(at(0)) + 25 * 3600 * 1000);
});

test("parseState falls back to an empty state on corrupt data", () => {
  assert.deepEqual(parseState("{not json"), emptyState());
  assert.deepEqual(parseState(JSON.stringify({ version: 2 })), emptyState());
  const ok = parseState(JSON.stringify({ version: 1, days: {}, samples: [] }));
  assert.equal(ok.version, 1);
});

test("each station gets its own statistics key", () => {
  assert.notEqual(statsKeyFor("2437001329221"), statsKeyFor("2408000123456"));
  assert.ok(statsKeyFor("2437001329221").startsWith(STATS_KEY));
});
