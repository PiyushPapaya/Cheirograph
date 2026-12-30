#!/usr/bin/env node
// verify_mount_turn.mjs - does the hand-mount check (learnMount) see a real hand turn, and only that?
// Batch Capture stays locked until it has passed once, so a turn it misses blocks a data session.
//   1. the hand-turn stage of the three recorded guided runs: seen in all three
//   2. everything else in those runs (fist, spread, touches): never
//   3. motion tests of 2026-10-31: only T5 (the whole hand turns) triggers it
// Usage: node tools/verify_mount_turn.mjs
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { loadPage, frameOf } from "./selftest_replay_lib.mjs";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
let failed = 0;
const check = (ok, msg) => { console.log((ok ? "ok   " : "FAIL ") + msg); if (!ok) failed++; };

// Plays rows of [t_ms, mask, 36 values], finishes the calibration after calRows rows, returns the seconds until the check passed.
function run(rows, calRows, offsets) {
  const L = loadPage();
  if (offsets) offsets.forEach((o, i) => { L.ACC_OFFSET[i] = o.slice(); });
  L.startCal();
  for (let i = 0; i < rows.length; i++) {
    L.T.now = rows[i][0] - rows[0][0];
    L.parseFrame(frameOf(rows[i], i));
    if (i === calRows) L.finishCalibration();
    if (i > calRows && L.mountOk()) return (rows[i][0] - rows[calRows][0]) / 1000;
  }
  return null;
}
for (const f of ["2026-11-07_v3", "2026-12-16_run1", "2026-12-16_run2"]) {
  const cal = JSON.parse(readFileSync(join(root, "10-touch-detection", `calibration_${f}.json`), "utf8")), R = cal.raw.rows;
  const still = cal.marks.find((m) => m.name === "STILL"), move = cal.marks.find((m) => m.name === "MOVE"), off = cal.session.sensors.map((s) => s.accOffset);
  const seen = run(R.slice(0, move.f1), still.f1, off), other = run([...R.slice(0, still.f1 + 1), ...R.slice(move.f1)], still.f1, off);
  check(seen !== null, `${f}: hand turn seen ${seen === null ? "never" : `after ${(seen - (move.fHold - move.f0) / 50).toFixed(1)} s of turning`}`);
  check(other === null, `${f}: the other stages never pass as a hand turn`);
}
const dir = join(root, "09-firmware-hardening", "motion-tests", "before-fix_2026-10-31");
for (const f of readdirSync(dir).filter((x) => x.endsWith(".csv")).sort()) {
  const rows = readFileSync(join(dir, f), "utf8").split(/\r?\n/).filter((l) => /^\d/.test(l)).map((l) => { const v = l.split(",").map(Number); return [v[0], 63, ...v.slice(1)]; });
  const t = run(rows, rows.findIndex((r) => r[0] - rows[0][0] > 3000));
  check((t !== null) === f.startsWith("T5"), `${f.slice(0, 2)}: ${t === null ? "not a hand turn" : `hand turn after ${t.toFixed(1)} s`}`);
}
process.exit(failed ? 1 : 0);
