#!/usr/bin/env node
// verify_letter_model.mjs - the dashboard's live letter model against the Python it was trained with.
//   1. every feature set and both model kinds give the same probabilities in JS and Python on real rows
//   2. live: a model trained on two of the three recorded runs reads the held poses of the third run,
//      frame by frame, through the page's own windows. A moving hand must get no letter.
//   3. damaged model files are refused
// Usage: node tools/verify_letter_model.mjs
import { mkdtempSync, readFileSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";
import { labelOf, replayBatch } from "./replay_batch_capture.mjs";
import { loadPage, frameOf } from "./selftest_replay_lib.mjs";

const here = dirname(fileURLToPath(import.meta.url)), data = join(here, "..", "10-touch-detection");
let failed = 0;
const check = (ok, msg) => { console.log((ok ? "ok   " : "FAIL ") + msg); if (!ok) failed++; };
const files = ["calibration_2026-11-07_v3.json", "calibration_2026-12-16_run1.json", "calibration_2026-12-16_run2.json"];
const dir = mkdtempSync(join(tmpdir(), "bletter-"));
files.forEach((f, i) => writeFileSync(join(dir, `b${i + 1}.csv`), replayBatch(join(data, f), i + 1).saved.text));

// Python trains on files 1 and 2 and writes, per feature set and kind, the model and its probabilities on file 3.
const py = `
import json, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, ${JSON.stringify(here)})
from batch_io import load_batch
from train_baseline import FEATURE_SETS, features
from train_classifier import export_json, fit, load_json, predict_json
d = Path(sys.argv[1])
b = [load_batch(d / f"b{i}.csv") for i in (1, 2, 3)]
y = np.array(b[0].labels + b[1].labels)
classes = sorted(set(y)); yi = np.array([classes.index(c) for c in y])
out = []
for kind in FEATURE_SETS + ["G18+P5"]:
    X = np.concatenate([features(f, kind) for f in b[:2]])
    for m in ("logreg", "mlp"):
        p = d / "m.json"
        export_json(fit(X, yi, len(classes), m), classes, kind, 0.8, ["a", "b"], p)
        F = features(b[2], kind)
        out.append({"model": json.loads(p.read_text()), "x": F.tolist(), "p": predict_json(load_json(p), F).tolist()})
(d / "out.json").write_text(json.dumps(out))
`;
const r = spawnSync(process.platform === "win32" ? "python" : "python3", ["-c", py, dir], { encoding: "utf8" });
if (r.status !== 0) { console.log(r.stderr); process.exit(1); }
const cases = JSON.parse(readFileSync(join(dir, "out.json"), "utf8"));

// 1: same numbers from the CSV rows
const L = loadPage(undefined, { batch: true });
const lines = readFileSync(join(dir, "b3.csv"), "utf8").split("\n");
const meta = JSON.parse(lines.find((l) => l.startsWith("# meta ")).slice(7));
const rows = lines.filter((l) => l && !l.startsWith("#") && !l.startsWith("label,")).map((l) => l.split(",").slice(3).map(Number));
let dx = 0, dp = 0;
for (const c of cases) {
  if (!L.validLetterModel(c.model)) check(false, `model refused: ${c.model.features} ${c.model.kind}`);
  rows.forEach((v, i) => {
    const acc = [0, 1, 2, 3, 4, 5].map((s) => v.slice(6 * s, 6 * s + 3)), q = [0, 1, 2, 3, 4, 5].map((s) => v.slice(36 + 4 * s, 40 + 4 * s));
    const x = L.letterFeatures(c.model.features, acc, q, meta.offsets, meta.calUps[meta.calRow[i]]);
    if (x.length !== c.x[i].length) dx = Infinity;
    x.forEach((a, k) => { dx = Math.max(dx, Math.abs(a - c.x[i][k])); });
    L.letterProbs(c.model, x).forEach((a, k) => { dp = Math.max(dp, Math.abs(a - c.p[i][k])); });
  });
}
check(cases.length === 22 && rows.length > 30 && dx < 1e-9 && dp < 1e-9, `${cases.length} models x ${rows.length} rows: JS and Python agree (features ${dx.toExponential(1)}, probabilities ${dp.toExponential(1)})`);

// 2: live on the run the model has never seen
function live(model) {
  const cal = JSON.parse(readFileSync(join(data, files[2]), "utf8")), P = loadPage(undefined, { batch: true });
  const raw = cal.raw.rows, t0 = raw[0][0], still = cal.marks.find((m) => m.name === "STILL");
  cal.session.sensors.forEach((s, i) => { P.ACC_OFFSET[i] = s.accOffset.slice(); });
  P.setHandMount(cal.session.mount.psiDeg * Math.PI / 180);
  P.setLetterModel(model);
  P.startCal();
  const n = { held: 0, right: 0, wrong: 0, unsure: 0, moving: 0, typed: 0 };
  const std = (i, c) => { const v = raw.slice(i - 29, i + 1).map((r) => r[c]), a = v.reduce((s, x) => s + x, 0) / 30; return Math.sqrt(v.reduce((s, x) => s + (x - a) ** 2, 0) / 30); };
  const gyroCols = raw[0].map((_, c) => c).filter((c) => c >= 2 && (c - 2) % 6 >= 3);
  for (let i = 0; i < raw.length; i++) {
    P.T.now = raw[i][0] - t0;
    P.parseFrame(frameOf(raw[i], i));
    if (i === still.f1) P.finishCalibration();
    if (i <= still.f1 || i % 5) continue;
    const m = cal.marks.find((k) => i >= k.f0 && i < k.f1), want = m && labelOf(m.name);
    if (!want) continue;
    P.mountOk(true);
    const g = P.letterNow(P.T.now);
    if (i < m.fHold) {   // on the way to the pose. Clearly moving = over 20 deg/s on any sensor (S07 section 3)
      if (gyroCols.some((c) => std(i, c) > 20)) { n.moving++; if (g.ok) n.typed++; }
      continue;
    }
    n.held++;
    if (!g.ok) n.unsure++; else if (g.label === want) n.right++; else n.wrong++;
  }
  return n;
}
const pct = (a, b) => (100 * a / b).toFixed(1) + " %";
for (const f of ["quat", "G18", "P5+R5", "G18z"]) {
  const n = live(cases.find((c) => c.model.features === f && c.model.kind === "logreg").model);
  const line = `${f}, unseen run, live: right ${pct(n.right, n.held)}, wrong ${pct(n.wrong, n.held)}, unsure ${pct(n.unsure, n.held)} of ${n.held} looks. Moving hand (${n.moving} looks): names a letter ${pct(n.typed, n.moving)}`;
  if (f === "quat") check(n.right / n.held > 0.8 && n.wrong / n.held < 0.05 && n.moving > 20 && n.typed === 0, line); else console.log("     " + line);
}

// 3: refused files
const ok = cases[0].model, bad = [null, {}, { ...ok, schema: 2 }, { ...ok, features: "nope" }, { ...ok, features: "constructor" }, { ...ok, mean: ok.mean.slice(1) }, { ...ok, W: ok.W.slice(1) },
  { ...ok, std: ok.std.map(() => 0) }, { ...ok, kind: "knn" }];
check(bad.every((m) => !L.validLetterModel(m)), `${bad.length} damaged model files refused`);
rmSync(dir, { recursive: true });
process.exit(failed ? 1 : 0);
