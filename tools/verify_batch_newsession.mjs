#!/usr/bin/env node
// verify_batch_newsession.mjs - the two-click "Start new session" button.
//   1. FIVE is the first set (the default in the select) and holds A B L V Y
//   2. first click only arms it and says how many reps it would clear
//   3. the second click clears rows, counts, the browser backup and the prompt plan, and moves the session number on
//   4. the arming lapses after 4 s
//   5. with nothing captured one click is enough and the session number stays
// Usage: node tools/verify_batch_newsession.mjs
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
  el("batchSession").value = "1"; el("batchSet").value = "FIVE"; el("batchPromptOn").checked = true;
  const env = {
    document: { getElementById: el, activeElement: null }, window: {}, performance: { now: () => 1000 },
    localStorage: { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, String(v)), removeItem: (k) => store.delete(k) },
    THREE: { Quaternion: class { copy() { return this; } invert() { return this; } multiply() { return this; } } },
    META: ["HAND", "THUMB", "INDEX", "MIDDLE", "RING", "PINKY"].map((name, id) => ({ id, name })),
    ACC_OFFSET: Array(6).fill([0, 0, 0]), ZEROS: [], LINK: { hzN: 0, hzSum: 0, lost: 0 }, DISPLAY: {}, REMAP_OF: ["hand_fwd_pX"],
    device: { gatt: { connected: true } }, deviceName: "HandRig-6IMU-v6", lastMask: 0x7F, guided: null, selfT: null, linkHz: 50,
    mountChecked: true, mountTiltDeg: 0, handMount: 0, DEG: Math.PI / 180, HEAL_MIN_HZ: 40, HEAL_TILT_OK_DEG: 4, DASH_VERSION: "test",
    CAL_INITIAL_MS: 1, CAL_RECAL_MS: 1, scriptHash: () => "x", r3: (v) => +v.toFixed(4), meanQuat: () => [1, 0, 0, 0],
    sensorTrusted: () => true, resetMountCheck() {}, setStatus() {}, updateButtons() {}, cancelCalibration() {}, clearTimeout: (id) => { if (id) env.timers[id - 1] = null; }, setTimeout: (f, ms) => { env.timers.push({ f, ms }); return env.timers.length; }, timers: [],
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
    return {start:startBatchCapture,stop:stopBatchCapture,cap:captureBatchSample,restore:restoreBatchRows,exportCsv:exportBatchCSV,cur:promptCurrent,rows:()=>batchRows,counts:()=>batchRepCounts,newSess:startNewSession};`)(...Object.values(env));
  return { P, env, el, saved: () => saved, meta: () => JSON.parse(saved.text.split("\n").find((l) => l.startsWith("# meta ")).slice(7)) };
}
const key = (c) => c && `${c.round}/${c.posture}/${c.label}`;


const KEY = "gestura_batchRows_v2";
// 1: set list (read from the script itself, the stub has no select)
const sets = new Function(src.slice(src.indexOf("const BATCH_SETS"), src.indexOf("const BATCH_ROUNDS")) + "return BATCH_SETS;")();
check(Object.keys(sets)[0] === "FIVE" && sets.FIVE.join() === "A,B,L,V,Y", "FIVE is the first set and holds A,B,L,V,Y");

// 2 and 3: three reps, then the two clicks
const A = load();
A.P.start(); for (let i = 0; i < 3; i++) A.P.cap();
A.P.stop();
check(A.P.rows().length === 3 && store.has(KEY), "three reps captured and backed up");
A.P.newSess();
check(A.P.rows().length === 3 && A.el("newSession").textContent === "Click again to clear 3 reps", `first click only arms (${A.el("newSession").textContent})`);
check(A.env.timers.filter((x) => x && x.ms === 4000).length === 1, "arming lapses after 4 s");
A.P.newSess();
check(A.P.rows().length === 0 && Object.keys(A.P.counts()).length === 0 && !store.has(KEY), "second click clears rows, counts and the backup");
check(A.el("batchSession").value === 2, `session number moves on (${A.el("batchSession").value})`);
check(A.P.cur() === null && A.el("newSession").textContent === "Start new session", "prompt plan reset, button label back");
A.P.start();
check(A.P.cur() && A.P.cur().round === 1, "the next batch starts a fresh plan at round 1");
A.P.stop();

// 4: arm, let it lapse, click again: only re-arms
const B = load();
B.P.start(); B.P.cap(); B.P.stop();
B.P.newSess();
B.env.timers.find((x) => x && x.ms === 4000).f();
check(B.el("newSession").textContent === "Start new session", "lapse puts the label back");
B.P.newSess();
check(B.P.rows().length === 1, "a click after the lapse only arms again, nothing cleared");

// 5: nothing to clear, one click, session stays
const C = load();
C.el("batchSession").value = "4";
C.P.newSess();
check(C.el("batchSession").value === "4" && !C.env.timers.some((x) => x && x.ms === 4000), "empty session: one click, number kept");
process.exit(failed ? 1 : 0);
