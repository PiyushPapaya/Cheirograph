#!/usr/bin/env node
// touch_traj_dump.mjs - replays a version 3 guided-calibration export through the dashboard's
// real sensor pipeline (selftest_replay_lib.mjs) and prints the per-frame touch features as JSON,
// so tools/eval_touch_methods.py can study them with numpy. Every 2nd frame (25 Hz) is kept.
// Per kept frame: t (ms from start), mask (firmware validity bits), dirs (15 numbers or null),
// q (5 hand-relative quaternions w,x,y,z or null).
// Usage: node tools/touch_traj_dump.mjs <export.json> [page.html]
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { loadPage, frameOf } from "./selftest_replay_lib.mjs";

const cal = JSON.parse(readFileSync(resolve(process.argv[2]), "utf8"));
const L = loadPage(process.argv[3] ? resolve(process.argv[3]) : undefined);
const rows = cal.raw.rows, t0 = rows[0][0];
cal.session.sensors.forEach((s, i) => { L.ACC_OFFSET[i] = s.accOffset.slice(); });
L.setHandMount(cal.session.mount.psiDeg * Math.PI / 180);
const still = cal.marks.find(m => m.name === "STILL");
const self = cal.marks.find(m => m.name.startsWith("SELF"));
const r4 = v => Math.round(v * 1e4) / 1e4;
const out = { t: [], mask: [], dirs: [], q: [] };
L.startCal();
L.setMode({ phase: "still" }, null);
for (let i = 0; i < rows.length; i++) {
  L.T.now = rows[i][0] - t0;
  if (i === still.f1) { L.finishCalibration(); L.setMode({ phase: "run" }, null); }
  if (self && i === self.f0) L.setMode(null, { i: 0 });
  L.parseFrame(frameOf(rows[i], i));
  if (i % 2) continue;
  const d = L.touchDirs(L.T.now);
  out.t.push(Math.round(L.T.now)); out.mask.push(rows[i][1]);
  out.dirs.push(d ? d.map(r4) : null);
  out.q.push(d ? [1, 2, 3, 4, 5].map(id => L.handRelQuat(id).map(r4)) : null);
}
process.stdout.write(JSON.stringify(out));
