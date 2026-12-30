#!/usr/bin/env node
// verify_batch_capture_real.mjs - Batch Capture on real glove frames, through the page's own code.
//   1. the three recorded exports: nearly every press on a held pose saves a rep, also after a finger
//      dropout (2026-12-16 run 1), and the dropped fingers are flagged per row
//   2. the accel offsets don't move while reps wait for export
//   3. the files pass check_dataset.py, and leave-one-session-out over the three runs beats 90 %
//   4. a moved label is reported as suspect
//   5. reasons, waiting, undo, end of the plan, hand dropout and clip still block
// Usage: node tools/verify_batch_capture_real.mjs
import { mkdtempSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";
import { replayBatch } from "./replay_batch_capture.mjs";

const here = dirname(fileURLToPath(import.meta.url)), data = join(here, "..", "10-touch-detection");
let failed = 0;
const check = (ok, msg) => { console.log((ok ? "ok   " : "FAIL ") + msg); if (!ok) failed++; };
const py = (...a) => spawnSync(process.platform === "win32" ? "python" : "python3", a, { encoding: "utf8" });

const dir = mkdtempSync(join(tmpdir(), "breal-"));
const files = ["calibration_2026-11-07_v3.json", "calibration_2026-12-16_run1.json", "calibration_2026-12-16_run2.json"];
const runs = files.map((f, i) => replayBatch(join(data, f), i + 1));
runs.forEach((r, i) => {
  check(r.presses.length === 40 && r.reps.length >= 38, `${files[i]}: ${r.reps.length} of ${r.presses.length} presses saved`);
  check(r.offsetSets === 1, `${files[i]}: accel offsets frozen during the batch`);
  writeFileSync(join(dir, r.saved.name), r.saved.text);
});
const d1 = runs[1].meta.dropped;
check(d1.length === runs[1].reps.length && d1.every((x) => x.includes(4)) && !d1.some((x) => x.includes(0)), "run 1: every row names the ring as dropped, none the hand");
check(runs[0].meta.dropped.every((x) => x.length === 0), "2026-11-07: no dropout, no flag");

let r = py(join(here, "check_dataset.py"), dir);
check(r.status === 0 && !/looks like/.test(r.stdout) && /reps were taken after a sensor lost frames/.test(r.stdout), "check_dataset.py: PASS, no false suspect, dropout warning shown");
r = py(join(here, "train_baseline.py"), dir);
const quat = Number((r.stdout.match(/^quat .*?([\d.]+)%\s+([\d.]+)%/m) || [])[2]);
check(quat >= 90, `train_baseline.py: quat leave-one-session-out ${quat} % on six real poses`);

// plant one wrong label
const lines = runs[0].saved.text.split("\n"), at = lines.findIndex((l) => l.startsWith("TI,3,"));
lines[at] = lines[at].replace("TI,3,", "TR,99,");
writeFileSync(join(dir, runs[0].saved.name), lines.join("\n"));
r = py(join(here, "check_dataset.py"), dir);
check(/rep TR#99 looks like TI/.test(r.stdout) && r.stdout.match(/looks like/g).length === 1, "a rep with the wrong label is the only one reported");
rmSync(dir, { recursive: true });

// 5: the page state left by the last replay, driven by hand
const { L } = runs[2], S = L.S, now = L.T.now;
L.arm("FIVE", "9"); L.setLabel("A");
S.forEach((s) => { s.last = now; s.tiltErr = 0; s.clipT = s.dropT = -Infinity; s.relHist = Array(30).fill([1, 0, 0, 0]); for (const k in s.rawHist) s.rawHist[k] = Array(30).fill(0); });
check(L.block("A") === null, "still hand, clean sensors: nothing blocks");
S[3].dropT = now - 2000; S[3].zeroT = now - 5000;
check(L.block("A") === null, "a finger that came back 2 s ago does not block");
S[3].dropT = now - 300;
check(L.block("A").wait, "a finger that came back 0.3 s ago: wait");
S[3].dropT = -Infinity;
S[0].dropT = now - 2000; S[0].zeroT = now - 5000;
check(/HAND lost track/.test(L.block("A").why) && !L.block("A").wait, "a hand dropout needs a calibration");
S[0].dropT = -Infinity; S[2].clipT = now - 2000; S[2].zeroT = now - 5000;
check(/INDEX lost track/.test(L.block("A").why), "a clipped finger needs a calibration");
S[2].clipT = -Infinity;
L.mountOk(false);
check(/tilt and roll/.test(L.block("A").why), "unchecked mount says what to do");
L.mountOk(true);

const gx = S[5].rawHist.gx.slice();
S[5].rawHist.gx = gx.map((_, i) => (i % 2 ? 9 : -9));
const n0 = L.rows().length;
L.cap();
check(L.rows().length === n0, "moving finger: not saved yet");
S[5].rawHist.gx = gx; L.T.now += 100; L.runTimers();
check(L.rows().length === n0 + 1, "saved by itself once the hand is still");
L.undo();
check(L.rows().length === n0, "undo takes it back");
S[5].rawHist.gx = gx.map((_, i) => (i % 2 ? 9 : -9));
L.arm("FIVE", "9"); L.cap();
for (let k = 0; k < 40; k++) { L.T.now += 100; S.forEach((s) => { s.last = L.T.now; }); L.runTimers(); }
check(L.rows().length === n0 && /rep not saved: hold still \(PINKY\)/.test(L.STATUS.at(-1)), `after 2.5 s it gives up and names the finger (${L.STATUS.at(-1)})`);
process.exit(failed ? 1 : 0);
