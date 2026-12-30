#!/usr/bin/env node
// replay_batch_capture.mjs - turns a real guided-calibration export into a batch CSV, through the
// dashboard's own Batch Capture code. The guided holds are real, labelled, held poses, so this runs
// gates, sampling, export, checker and training on glove data before the first letter session exists.
//
// Every hold gives up to REPS reps: "Space" is pressed 1 s into the hold and again every 2 s, and the
// page decides if and when it saves. FIST and SPREAD keep their name, ring and straight touches of a
// pair share one label (DECISIONS 2026-12-16), near misses, rock and the hand turn are left out.
// Reps of one hold are near copies of each other. Only a comparison ACROSS exports means anything.
//
// Usage: node tools/replay_batch_capture.mjs <export.json> <session number> <out folder>
import { readFileSync, writeFileSync } from "node:fs";
import { basename, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { loadPage, frameOf } from "./selftest_replay_lib.mjs";

const REPS = 4, FIRST_MS = 1000, EVERY_MS = 2000;
export const labelOf = (name) => name === "FIST" || name === "SPREAD" ? name : (name.match(/^(T[IMRP]) (ring|straight)$/) || [])[1] || null;

export function replayBatch(file, session) {
  const cal = JSON.parse(readFileSync(resolve(file), "utf8"));
  const L = loadPage(undefined, { batch: true });
  const rows = cal.raw.rows, t0 = rows[0][0];
  cal.session.sensors.forEach((s, i) => { L.ACC_OFFSET[i] = s.accOffset.slice(); });
  L.setHandMount(cal.session.mount.psiDeg * Math.PI / 180);
  const still = cal.marks.find((m) => m.name === "STILL");
  const holds = cal.marks.filter((m) => m.outcome === "kept" && labelOf(m.name));
  const presses = [], offsets = [];
  let mountChecked = false;
  L.startCal();
  for (let i = 0; i < rows.length; i++) {
    L.T.now = rows[i][0] - t0;
    L.parseFrame(frameOf(rows[i], i));
    if (i === still.f1) {
      L.finishCalibration();
      L.arm("POSES", String(session));
    }
    if (i > still.f1 && i % 5 === 0) L.runTimers();   // the page polls every 100 ms while it waits for a still moment
    const h = holds.find((m) => i >= m.fHold && i < m.f1);
    if (!h) continue;
    if (h.next === undefined) { h.next = rows[h.fHold][0] - t0 + FIRST_MS; h.count = 0; mountChecked = L.mountOk(); L.mountOk(true); }   // 2026-11-07 never turned the hand enough for the mount check
    if (L.T.now >= h.next && h.count < REPS) {
      h.count++; h.next += EVERY_MS;
      L.setLabel(labelOf(h.name));
      const n = L.rows().length;
      presses.push({ hold: h.name, at: L.T.now, before: n });
      L.cap();
    }
    offsets.push(JSON.stringify(L.ACC_OFFSET));
  }
  const reps = L.rows().slice(), meta = L.meta();
  const saved = L.exportCsv();
  return { L, presses, reps, meta, saved, mountChecked, offsetSets: new Set(offsets).size };
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [file, session, out] = process.argv.slice(2);
  const r = replayBatch(file, session);
  const path = join(out, r.saved.name);
  writeFileSync(path, r.saved.text);
  const rejected = r.L.STATUS.filter((s) => s.startsWith("rep not saved"));
  console.log(`${basename(file)}: ${r.reps.length} of ${r.presses.length} presses saved, ${r.reps.filter((x) => x.dropped.length).length} flagged as dropped -> ${path}`);
  rejected.forEach((s) => console.log("  " + s));
}
