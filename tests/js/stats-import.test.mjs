// Run with: node --test tests/js/stats-import.test.mjs
// Pure checks of the one-time import of browser statistics: no DOM, no fetch, no storage.
import { test } from "node:test";
import assert from "node:assert/strict";
import { planLocalImport, isImportDone, statsKeyFor } from "../../bluetti_monitor/web/stats.js";

const legacy = JSON.stringify({
  version: 1,
  lastUpdated: 1700000000000,
  last: null,
  lastSampleAt: 0,
  days: {
    "2025-11-18": {
      outNoChargeWh: 120.5,
      outChargeWh: 30,
      inWh: 200,
      secCharging: 900,
      secIdle: 1800,
      socMin: 20,
      socMax: 95,
    },
  },
  samples: [{ t: 1700000000000, soc: 55, acIn: 0, acOut: 100, dcOut: 10 }],
});

test("no station id or no stored key means nothing to import", () => {
  assert.equal(planLocalImport(null, legacy), null);
  assert.equal(planLocalImport("", legacy), null);
  assert.equal(planLocalImport("SER1", null), null);
});

test("builds the POST body from the stored key of this station only", () => {
  const plan = planLocalImport("SER1", legacy);
  assert.equal(plan.key, statsKeyFor("SER1"));
  assert.equal(plan.key, "bluetti-monitor.stats.v1:SER1");
  assert.deepEqual(plan.body, {
    station: "SER1",
    days: {
      "2025-11-18": {
        outNoChargeWh: 120.5,
        outChargeWh: 30,
        inWh: 200,
        secCharging: 900,
        secIdle: 1800,
        socMin: 20,
        socMax: 95,
      },
    },
    samples: [{ t: 1700000000000, soc: 55, acIn: 0, acOut: 100, dcOut: 10 }],
  });
});

test("corrupt or foreign data is sent as an empty import, never as garbage", () => {
  const plan = planLocalImport("SER1", "{not json");
  assert.deepEqual(plan.body, { station: "SER1", days: {}, samples: [] });
});

test("missing day fields are filled with the defaults the server expects", () => {
  const raw = JSON.stringify({
    version: 1,
    days: { "2025-11-18": { outNoChargeWh: 5 } },
    samples: [],
  });
  const day = planLocalImport("SER1", raw).body.days["2025-11-18"];
  assert.deepEqual(day, {
    outNoChargeWh: 5,
    outChargeWh: 0,
    inWh: 0,
    secCharging: 0,
    secIdle: 0,
    socMin: null,
    socMax: null,
  });
});

test("samples without an integer timestamp are dropped so one bad sample cannot block the import", () => {
  const raw = JSON.stringify({
    version: 1,
    days: {},
    samples: [{ soc: 1 }, { t: 1.5, soc: 2 }, { t: "17", soc: 3 }, { t: 5, soc: 4, acIn: 0, acOut: 0, dcOut: 0 }],
  });
  const body = planLocalImport("SER1", raw).body;
  assert.deepEqual(body.samples, [{ t: 5, soc: 4, acIn: 0, acOut: 0, dcOut: 0 }]);
});

test("missing sample fields become null, not dropped keys", () => {
  const raw = JSON.stringify({ version: 1, days: {}, samples: [{ t: 9 }] });
  assert.deepEqual(planLocalImport("SER1", raw).body.samples, [
    { t: 9, soc: null, acIn: null, acOut: null, dcOut: null },
  ]);
});

test("only 201 and 409 mean the server has the data: the local copy is then removed", () => {
  assert.equal(isImportDone(201), true);
  assert.equal(isImportDone(409), true);
  assert.equal(isImportDone(400), false);
  assert.equal(isImportDone(403), false);
  assert.equal(isImportDone(404), false);
  assert.equal(isImportDone(500), false);
  assert.equal(isImportDone(0), false);
});
