#!/usr/bin/env node
// verify_batch_session.mjs - one batch session that gets interrupted.
// Runs the dashboard's whole batch section (capture, prompt, persist, restore, export) with stubs.
//   1. stop and start (the only way to recalibrate after a clip) keeps the prompt plan's place
//   2. each exported row names the calibration it was captured under (meta calUps + calRow)
//   3. a page reload keeps session, set, zeros, calibration and the prompt plan of the rows it restores
//   4. undo gives the prompt back, the batch stops by itself after the last round
//   5. a sitting more than 45 min after the last export gets the next session number
// Usage: node tools/verify_batch_session.mjs
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const script = readFileSync(join(here, "handrig_dashboard.html"), "utf8").match(/<script>([\s\S]*)<\/script>/)[1];
const src = script.slice(script.indexOf("// ===== batch capture ====="),
  script.indexOf('document.addEventListener("keydown"', script.indexOf("function exportBatchCSV(){")));
let failed = 0;
const check = (ok, msg) => { console.log((ok ? "ok   " : "FAIL ") + msg); if (!ok) failed++; };

const store = new Map();
function load() {   // a fresh page, same localStorage
  const cls = { toggle() {}, add() {}, remove() {} };
  const els = {}, el = (id) => els[id] || (els[id] = { value: "", textContent: "", checked: false, disabled: false, classList: cls, className: "", querySelector: () => ({}) });
  el("batchSession").value = "1"; el("batchSet").value = "STARTER"; el("batchPromptOn").checked = true;
  const env = {
    document: { getElementById: el, activeElement: null }, window: {}, performance: { now: () => 1000 },
    localStorage: { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, String(v)), removeItem: (k) => store.delete(k) },
    THREE: { Quaternion: class { copy() { return this; } invert() { return this; } multiply() { return this; } } },
    META: ["HAND", "THUMB", "INDEX", "MIDDLE", "RING", "PINKY"].map((name, id) => ({ id, name })),
    ACC_OFFSET: Array(6).fill([0, 0, 0]), ZEROS: [], LINK: { hzN: 0, hzSum: 0, lost: 0 }, DISPLAY: {}, REMAP_OF: ["hand_fwd_pX"],
    device: { gatt: { connected: true } }, deviceName: "HandRig-6IMU-v6", lastMask: 0x7F, guided: null, selfT: null, linkHz: 50,
    mountChecked: true, mountTiltDeg: 0, handMount: 0, DEG: Math.PI / 180, HEAL_MIN_HZ: 40, HEAL_TILT_OK_DEG: 4, DASH_VERSION: "test",
    CAL_INITIAL_MS: 1, CAL_RECAL_MS: 1, scriptHash: () => "x", r3: (v) => +v.toFixed(4), meanQuat: () => [1, 0, 0, 0],
    sensorTrusted: () => true, resetMountCheck() {}, setStatus() {}, updateButtons() {}, cancelCalibration() {}, clearTimeout() {}, setTimeout() {},
    S: Array.from({ length: 6 }, () => ({ bias: [0, 0, 0], noise: [0, 0, 0], calUp: null, alive: true, bad: false, last: 1000, tiltErr: 0, clipT: -1e9, dropT: -1e9, zeroT: 0, rel: {},
      rawHist: Object.fromEntries(["ax", "ay", "az", "gx", "gy", "gz"].map((k) => [k, Array(30).fill(0)])), relHist: Array(30).fill([1, 0, 0, 0]) })),
  };
  let saved = null;
  env.downloadCSV = (text, name) => { saved = { text, name }; };
  env.setCalUp = (u) => env.S.forEach((s) => { s.calUp = u; });
  env.nextUp = [0, 1, 0];
  // the real calibration sets calUp and pushes a zero, then calls back
  env.startCalibration = (ms, done, kind) => { if (kind === "initial") { env.setCalUp(env.nextUp.slice()); env.ZEROS.push(5000 + env.ZEROS.length); } done(); };
  const P = new Function(...Object.keys(env), `let calState="idle";${src}
    window.BatchGate.setGo(true);
    return {start:startBatchCapture,stop:stopBatchCapture,cap:captureBatchSample,restore:restoreBatchRows,exportCsv:exportBatchCSV,cur:promptCurrent,rows:()=>batchRows,undo:undoLastRep,active:()=>batchActive,field:restoreSessionField,newSess:startNewSession};`)(...Object.values(env));
  return { P, env, el, saved: () => saved, meta: () => JSON.parse(saved.text.split("\n").find((l) => l.startsWith("# meta ")).slice(7)) };
}
const key = (c) => c && `${c.round}/${c.posture}/${c.label}`;

// 1 and 2: capture, stop, recalibrate, capture
const A = load();
A.el("batchSession").value = "3"; A.el("batchSet").value = "FIST";
A.P.start();
A.P.cap(); A.P.cap();
const at = key(A.P.cur());
A.P.stop();
A.env.nextUp = [0.6, 0.8, 0];
A.P.start();
check(A.P.rows().length === 2 && key(A.P.cur()) === at, `stop and start keeps the prompt's place (${at} -> ${key(A.P.cur())})`);
A.P.cap();

// 3: reload before the export, then export
const B = load();
B.P.restore();
check(B.P.rows().length === 3, "reload: three rows restored");
check(B.el("batchSession").value === "03" || B.el("batchSession").value === "3", `reload: session number kept (${B.el("batchSession").value})`);
check(B.el("batchSet").value === "FIST", `reload: set kept (${B.el("batchSet").value})`);
const atB = key(B.P.cur());
B.P.start();
check(B.P.rows().length === 3 && key(B.P.cur()) === atB && atB !== null, `reload: the plan goes on at ${atB}, not at round 1`);
B.P.stop();
B.P.exportCsv();
let m = B.meta();
check(m.session.number === "03" && m.session.set === "FIST" && /_FIST_03_/.test(B.saved().name), "reload: export carries the session it was captured in");
check(m.zeros.length === 3, `reload: calibration times kept, plus the restart (${m.zeros.length} of 3)`);
const ups = m.calUps && m.calRow && m.calRow.map((i) => m.calUps[i] && m.calUps[i][2].join());
check(ups && ups.join(" ") === "0,1,0 0,1,0 0.6,0.8,0", `each row names its own calibration (${ups ? ups.join(" | ") : "no calUps"})`);

// a new session number
const C = load();
C.P.start();
for (let i = 0; i < 3; i++) C.P.cap();
const atC = key(C.P.cur());
C.P.stop();
C.el("batchSession").value = "2";
C.P.start();
check(key(C.P.cur()) === atC, "another session number: refused while reps are waiting for export");
C.P.exportCsv();
m = C.meta();
check(m.session.number === "01" && /_STARTER_01_/.test(C.saved().name), "those reps are exported as session 01, not as the number now in the field");
C.P.start();
C.P.cap();
check(C.P.rows().length === 1 && C.P.cur().round === 1 && JSON.parse(store.get("gestura_batchRows_v2")).session.number === "02", "after the export session 02 starts its own plan");
check(m.calUps.length === 1 && m.calRow.join() === "0,0,0", "one calibration is stored once");

// 4: undo and the end of the plan
store.clear();
const D = load();
D.el("batchSet").value = "FIVE";
D.P.start();
const first = key(D.P.cur()), lab = D.P.cur().label;
D.P.cap();
D.P.undo();
check(D.P.rows().length === 0 && key(D.P.cur()) === first && !store.has("gestura_batchRows_v2"), `undo gives the prompt back (${first})`);
D.P.cap();
check(D.P.rows()[0].label === lab && D.P.rows()[0].idx === 1, "the repeated rep takes the freed number");
for (let i = 0; i < 60; i++) D.P.cap();
const per = {}; D.P.rows().forEach((r) => { per[r.label] = (per[r.label] || 0) + 1; });
check(D.P.rows().length === 50 && Object.values(per).every((n) => n === 10), `extra Space presses add nothing after round 10 (${D.P.rows().length} reps, ${JSON.stringify(per)})`);
check(!D.P.active(), "the batch stops by itself after the last rep");
D.P.exportCsv();

// 5: session numbers across a reload
const LAST = "gestura_lastSession_v1", age = (min) => { const l = JSON.parse(store.get(LAST)); l.t -= min * 60000; store.set(LAST, JSON.stringify(l)); };
let E = load(); E.P.field();
check(Number(E.el("batchSession").value) === 1 && E.el("batchSet").value === "FIVE", "reload right after the export: same session, same set");
E.P.newSess();
check(E.el("batchSession").value === 2, "Start new session after that reload moves the number on");
age(60);
E = load(); E.P.field();
check(E.el("batchSession").value === 2, "reload an hour after the export: next session number");
E = load();                       // field says 1 again, the user just presses Start batch
E.P.start();
check(E.el("batchSession").value === 2, "Start batch an hour later with the old number: moved on");
process.exit(failed ? 1 : 0);
