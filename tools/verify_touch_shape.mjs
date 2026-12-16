#!/usr/bin/env node
// verify_touch_shape.mjs - checks the ring touch drawing in tools/handrig_dashboard.html (no
// DOM, no three.js), on the ring templates of the real v3 session (its straight holds are
// ignored: guided calibration keeps ring touches only, DECISIONS 2026-12-16):
//
// 1. ringWeights: 1 for the thumb and the touching finger, null for the rest.
// 2. A touch drawn as a ring bends PIP/DIP clearly more than the plain split, and the tips meet.
// 3. NaN in, no NaN out; no touch leaves the old joint split untouched.
//
// Usage: node tools/verify_touch_shape.mjs

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const html = readFileSync(join(here, "handrig_dashboard.html"), "utf8");
const script = html.match(/<script>([\s\S]*)<\/script>/)[1];
const anchors = script.match(/const FINGER_ANCHORS=\{[\s\S]*?\n\};/);
const frac = script.match(/const THUMB_BASE_FRAC=[^\n]*/);
const kin = script.match(/\/\/ ===== hand kinematics =====[\s\S]*?\/\/ ===== end hand kinematics =====/);
if (!anchors || !frac || !kin) { console.error("FAIL: kinematics section not found"); process.exit(1); }
const K = new Function(anchors[0] + "\n" + frac[0] + "\n" + kin[0] +
  "\nreturn {buildWarp,thumbWarp,warpHand,handDefault,digitTip,digitLocal,digitJoints,digitSegs,contactFix,ringWeights,unrollQs,qPow,qMul,PAIR_FINGER,FINGER_BASE_FRAC,FINGER_TIP_FRAC,THUMB_BASE_FRAC,FINGER_SEGS,THUMB_SEGS,FINGER_ANCHORS,DIGIT_NAMES,RING_EXTRA_DEG};")();

const cal = JSON.parse(readFileSync(join(here, "..", "10-touch-detection", "calibration_2026-11-07_v3.json"), "utf8"));
const T = cal.templates.filter(t => t.shape === "ring"), rolls = cal.rolls, MX = -1, hand0 = K.handDefault();
const warpAnchors = K.buildWarp(T, [], hand0, MX, rolls);

let failed = 0;
const check = (ok, msg) => { console.log((ok ? "ok   " : "FAIL ") + msg); if (!ok) failed++; };
const ang = (a, b) => {   // angle between two rotations, deg
  const d = Math.abs(a[0]*b[0] + a[1]*b[1] + a[2]*b[2] + a[3]*b[3]);
  return 2*Math.acos(Math.min(1, d))*180/Math.PI;
};
const finite = v => v.flat(2).every(Number.isFinite);
const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
const mean2 = J => (ang(J[0], J[1]) + ang(J[1], J[2]))/2;

// 1. weights
for (const p of ["TI", "TM", "TR", "TP"]) {
  const ws = K.ringWeights([p]), f = K.PAIR_FINGER[p];
  check(ws[0] === 1 && ws[f] === 1 && ws.filter(w => w === null).length === 3, `${p}: thumb and its finger get w = 1, the other three digits null`);
}
check(K.ringWeights([]).every(w => w === null), "no touch: every digit keeps the plain split");

// 2. drawn ring, from each ring template's held orientation, contact closed
for (const p of ["TI", "TM", "TR", "TP"]) {
  const t = T.find(t => t.pairs[0] === p), f = K.PAIR_FINGER[p], qs = K.unrollQs(t.q, rolls), ws = K.ringWeights([p]);
  const hand = K.warpHand(hand0, K.thumbWarp(warpAnchors, t.mean), MX);   // the learned thumb movement, as live
  const C = K.contactFix(qs, [p], hand, MX, ws);
  const ring = mean2(K.digitJoints(f, qs[f], 1)), plain = mean2(K.digitJoints(f, qs[f], null));
  const gap = dist(K.digitTip(f, qs[f], hand, MX, C[f], ws[f]), K.digitTip(0, qs[0], hand, MX, C[0], ws[0]));
  check(ring - plain >= 20, `${p}: mean PIP/DIP ring ${ring.toFixed(0)} vs plain split ${plain.toFixed(0)} deg`);
  check(gap < 0.1, `${p}: tips meet, gap ${gap.toFixed(3)}`);
}

// Segments nested in the scene graph multiply back to the joint totals.
{
  const q = K.unrollQs(T[0].q, rolls)[1], seg = K.digitSegs(1, q, 1), J = K.digitJoints(1, q, 1);
  const tot = K.qMul(K.qMul(seg[0], seg[1]), seg[2]);
  check(ang(tot, J[2]) < 1e-3 && ang(J[1], q) < 1e-3, "segments compose to the totals; middle phalanx stays the measured q");
}

// 3. NaN and no touch
{
  check(finite(K.digitJoints(1, [1, 0, 0, 0], NaN)) && finite(K.digitJoints(0, [1, 0, 0, 0], NaN)), "NaN weight: falls back to the plain split");
  const none = K.ringWeights([]), qs = K.unrollQs(T[0].q, rolls), hand = hand0;
  // the old digitLocal, written out
  const oldLocal = (i, q) => {
    const L = i === 0 ? hand.thumbLen : K.FINGER_ANCHORS[K.DIGIT_NAMES[i]].len*hand.scale[i - 1];
    const rot = (q, v) => { const [w, x, y, z] = q, tx = 2*(y*v[2] - z*v[1]), ty = 2*(z*v[0] - x*v[2]), tz = 2*(x*v[1] - y*v[0]);
      return [v[0] + w*tx + y*tz - z*ty, v[1] + w*ty + z*tx - x*tz, v[2] + w*tz + x*ty - y*tx]; };
    const add = (a, b) => a.map((c, k) => c + b[k]), z = l => [0, 0, l];
    if (i === 0) return add(rot(K.qPow(q, K.THUMB_BASE_FRAC), z(L*K.THUMB_SEGS[0])), rot(q, z(L*K.THUMB_SEGS[1])));
    return add(add(rot(K.qPow(q, K.FINGER_BASE_FRAC), z(L*K.FINGER_SEGS[0])), rot(q, z(L*K.FINGER_SEGS[1]))),
      rot(K.qPow(q, 1 + K.FINGER_TIP_FRAC), z(L*K.FINGER_SEGS[2])));
  };
  const same = [0, 1, 2, 3, 4].every(i => dist(K.digitLocal(i, qs[i], hand, none[i]), oldLocal(i, qs[i])) === 0);
  const C1 = K.contactFix(qs, ["TI"], hand, MX, none), C2 = K.contactFix(qs, ["TI"], hand, MX);
  check(same && JSON.stringify(C1) === JSON.stringify(C2), "no touch: pose identical to the old one");
}

console.log(failed ? `\n${failed} check(s) FAILED` : "\nall checks passed");
process.exit(failed ? 1 : 0);
