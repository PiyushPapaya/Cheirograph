#!/usr/bin/env node
// verify_touch_real_runs.mjs - the touch detector (nearest class + cap, near misses count as touches)
// on the three real guided-calibration exports, through the page's REAL code:
//   templates: makeTemplate + finishTemplates on the holds each export recorded (what guidedDone does),
//   live frames: the raw black box replayed through parseFrame, Madgwick and touchDirs.
// Checks, per file:
//   1. every recorded hold reads what it should (replayCheck, near misses as touches),
//   2. the hand-turn stage (fingers straight, hand moving) reads no touch,
//   3. leave one shape out: templates without the ring holds still read the ring holds, and the
//      other way round (a different pose of the same touch, a stand-in for a sloppy repeat),
//   4. 2026-11-07 v3 only: the self-test repeats after the run (the old detector scored 0 % on all
//      four) read the right pair, and the flat hand reads nothing,
//   5. 2026-12-16 run1 only: the three firmware dropouts (ring twice, index once) are bridged and
//      the heading carried across each one is small.
// The numbers match tools/eval_touch_methods.py (method C1), which built them on replayed frames.
// Usage: node tools/verify_touch_real_runs.mjs
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { loadPage, frameOf } from "./selftest_replay_lib.mjs";

const here = dirname(fileURLToPath(import.meta.url));
let failed = 0;
const check = (ok, msg) => { console.log((ok ? "ok   " : "FAIL ") + msg); if (!ok) failed++; };
const PAIR_OF = { index: "TI", middle: "TM", ring: "TR", pinky: "TP" };

function stageOf(s) {
  if (s.kind === "touch") { const [p, shape] = s.name.split(" "); return { kind: "touch", pairs: p.split("+"), shape }; }
  const near = /^NEAR(T[IMRP])$/.exec(s.name);
  return near ? { kind: "neg", pairs: [near[1]], label: s.name } : { kind: "neg", label: s.name };
}
function build(L, cal, keep = () => true) {
  const templates = [], negs = [];
  for (const s of cal.stages) {
    const st = stageOf(s);
    if (!keep(st)) continue;
    const t = L.makeTemplate(st, s.rows, null);
    if (st.kind === "touch") templates.push(t); else negs.push({ label: st.label, mean: t.mean, pairs: st.pairs });
  }
  return L.finishTemplates(templates, negs);
}
function replayRun(L, cal) {
  const rows = cal.raw.rows, t0 = rows[0][0], dirs = [];
  cal.session.sensors.forEach((s, i) => { L.ACC_OFFSET[i] = s.accOffset.slice(); });
  L.setHandMount(cal.session.mount.psiDeg * Math.PI / 180);
  const still = cal.marks.find(m => m.name === "STILL"), self = cal.marks.find(m => m.name.startsWith("SELF"));
  L.startCal(); L.setMode({ phase: "still" }, null);
  for (let i = 0; i < rows.length; i++) {
    L.T.now = rows[i][0] - t0;
    if (i === still.f1) { L.finishCalibration(); L.setMode({ phase: "run" }, null); }
    if (self && i === self.f0) L.setMode(null, { i: 0 });
    L.parseFrame(frameOf(rows[i], i));
    dirs.push(L.touchDirs(L.T.now));
  }
  return dirs;
}
const reads = (L, tpls, rs) => rs.map(r => Object.keys(L.templateTouch({}, tpls, r)));
const frac = (xs, f) => xs.filter(f).length / xs.length;

for (const file of ["calibration_2026-11-07_v3.json", "calibration_2026-12-16_run1.json", "calibration_2026-12-16_run2.json"]) {
  console.log(`\n== ${file}`);
  const cal = JSON.parse(readFileSync(join(here, "..", "10-touch-detection", file), "utf8"));
  const L = loadPage();
  const tpls = build(L, cal);

  // 1
  const rp = L.replayCheck(cal.stages.map(s => ({ ...stageOf(s), name: s.name, rows: s.rows })), tpls);
  check(rp.ok === rp.total, `recorded holds read correctly: ${rp.ok}/${rp.total}${rp.bad.length ? " (" + rp.bad.join(", ") + ")" : ""}`);

  // 2
  const dirs = replayRun(L, cal);
  const move = cal.marks.find(m => m.name === "MOVE");
  const mv = dirs.slice(move.fHold + 150, move.f1).filter(Boolean);
  const mvFalse = frac(reads(L, tpls, mv), on => on.length > 0);
  check(mvFalse === 0, `hand turning, fingers straight: ${(100 * mvFalse).toFixed(1)} % of ${mv.length} frames read a touch (limit 0)`);

  // 3
  const shapeRec = [];
  for (const left of ["ring", "straight"]) {
    const t2 = build(L, cal, st => st.shape !== left);
    const test = cal.stages.filter(s => s.kind === "touch" && stageOf(s).shape === left && stageOf(s).pairs.length === 1);
    const rec = test.map(s => frac(reads(L, t2, s.rows), on => on.length === 1 && on[0] === stageOf(s).pairs[0]));
    console.log(`     trained without the ${left} holds, the ${left} holds read their pair: TI TM TR TP ${rec.map(r => r.toFixed(2)).join(" ")}`);
    shapeRec.push(...rec);
  }
  const sm = shapeRec.reduce((a, b) => a + b, 0) / shapeRec.length;
  check(sm >= 0.85, `leave one shape out: ${(100 * sm).toFixed(0)} % of the left-out holds read their pair (limit 85 %)`);

  // 4
  for (const m of cal.marks.filter(x => x.name.startsWith("SELF"))) {
    const rs = dirs.slice(m.fHold, m.f1).filter(Boolean), on = reads(L, tpls, rs);
    const p = PAIR_OF[m.name.split(" ").pop()];
    if (!p) { check(frac(on, o => o.length === 0) === 1, `self-test flat hand reads nothing (${rs.length} frames)`); continue; }
    const r = frac(on, o => o.length === 1 && o[0] === p), wrong = frac(on, o => o.length && o[0] !== p);
    check(r >= 0.9 && wrong === 0, `self-test ${p} repeat reads ${p}: ${(100 * r).toFixed(0)} %, wrong pair ${(100 * wrong).toFixed(0)} % (old detector: 0 %)`);
  }

  // 5
  const fixes = L.BB.filter(b => b[0] === "heading restored").map(b => b[1]);
  if (file.includes("run1")) {
    check(fixes.length === 3, `three dropouts bridged (${fixes.map(f => `sid ${f.sid}: ${f.deg} deg`).join(", ")})`);
    check(fixes.every(f => Math.abs(f.deg) < 6), "the heading lost in each dropout was under 6 deg");
  } else check(fixes.length === 0, "no dropouts, nothing to bridge");
}

console.log(failed ? `\n${failed} check(s) failed` : "\nall real-run touch checks passed");
process.exit(failed ? 1 : 0);
