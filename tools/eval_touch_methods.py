#!/usr/bin/env python3
"""eval_touch_methods.py: compares touch detectors offline on real guided-calibration exports.

Each export (version 3, raw frames of all 6 sensors) is replayed through the dashboard's real
sensor pipeline by tools/touch_traj_dump.mjs (node). That gives the 15 'dir' numbers per frame
exactly as the page computes them. Gravity features come straight from the raw accel.

Training data is always the guided holds of the same session (the last 7 s of each 10 s hold).
FLATCHECK is never trained on, it is a test. Test sets:
  self    the self-test repeats after the run (only 2026-11-07 v3 has them): real repeats.
  neg     frames that must read no touch: MOVE (hand turning, fingers straight), FLATCHECK,
          and the self-test flat hand.
  ringLO  leave the ring holds out: train on near misses (+ the rest), test the ring holds.
          A different pose of the same touch, a stand-in for a sloppy repeat. (Until 2026-12-16
          this left one shape out of ring and straight. Guided calibration now keeps ring touches
          only, so the straight holds of the older exports are not loaded at all.)
  drift   the touch holds with each digit turned by the offset the run itself measured
          between its start and FLATCHECK (sideways about the hand's +Y, bend about +X).
  negLO   the fist and the spread hand, each left out of training, must read no touch.
  near    the 1 cm near-miss holds, scored as touches (L7), for models that were not trained on
          them (M0 trains on them as negatives, so M0 scores 0 by design).
Metrics: recall = frames that read exactly the right pair; wrong = frames that read another
pair; false = negative frames that read any touch.

Methods:
  M0   the dashboard until 2026-12-16: nearest template, radius max(0.3, 3 spread), cut to half
       the distance to FLAT, fist, spread and the near misses, shared by both shapes of a pair.
  A    M0 with near misses relabelled as touches (L7): they become templates, not limits.
  C    per pair, in that pair's digits only: nearest class must be the pair, its distance below
       0.7 x the nearest other class (ratio test, S05 7.3 design A) and below an absolute cap.
       Classes: the four pairs (touch + near, L7) and NONE (start flat, fist, spread).
  C85  C with ratio 0.85.   C1  C with ratio 1 (nearest class wins, cap only).
  Cmah C with a Mahalanobis distance (pooled within-hold covariance).
  Cp   C on bend only (the y component of each digit: heading-free).
  Cg   C on gravity: up vectors of hand, thumb and finger (heading-free, but attitude-bound).
  D    C after re-anchoring each digit's sideways angle at FLATCHECK (v3 self-test only).

Usage: python tools/eval_touch_methods.py [export.json ...]     (default: the three real runs)
       python tools/eval_touch_methods.py --json    (machine-readable, used by a verify test)
Needs numpy and node.
"""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DEFAULT = ["calibration_2026-11-07_v3.json", "calibration_2026-12-16_run1.json", "calibration_2026-12-16_run2.json"]
PAIRS = {"TI": 1, "TM": 2, "TR": 3, "TP": 4}
RATIO = 0.7                     # S05 7.3 design A
CAP_DEG = 20.0                  # a priori: repeat-to-repeat pose scatter seen on the glove is 10-20 deg
SKIP = 150                      # raw frames: the first 3 s of a hold are the hand settling
REMAP_HAND = np.array([[0, -1, 0], [0, 0, -1], [1, 0, 0]], float)
REMAP_FINGER = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], float)


def load(path):
    d = json.loads(Path(path).read_text(encoding="utf8"))
    out = subprocess.run(["node", str(ROOT / "tools" / "touch_traj_dump.mjs"), str(path)],
                         capture_output=True, text=True, check=True).stdout
    tr = json.loads(out)
    dirs = np.array([x if x else [np.nan] * 15 for x in tr["dirs"]])
    raw = np.array(d["raw"]["rows"], float)[::2]          # same frames the dump kept
    acc = raw[:, 2:].reshape(len(raw), 6, 6)[:, :, :3] - np.array([s["accOffset"] for s in d["session"]["sensors"]])
    acc = np.einsum("sij,rsj->rsi", np.array([REMAP_HAND] + [REMAP_FINGER] * 5), acc)
    k = np.ones(5) / 5                                     # 0.2 s moving average against accel noise
    acc = np.apply_along_axis(lambda v: np.convolve(v, k, "same"), 0, acc)
    grav = acc / np.linalg.norm(acc, axis=-1, keepdims=True)
    return d, dirs, grav


def window(d, name, self_test=False):
    m = next(x for x in d["marks"] if x["name"] == name)
    a = m["fHold"] if self_test else m["fHold"] + SKIP
    return np.arange(a // 2, m["f1"] // 2)


def stage_class(name):
    """(class, kind): class is a pair or NONE."""
    if name.startswith("NEAR"):
        return name[4:], "near"
    if name[:2] in PAIRS and "+" not in name:
        return name[:2], name.split()[1]
    return "NONE", name


def feats(kind, dirs, grav, pair):
    f = PAIRS[pair]
    if kind == "pitch":
        return dirs[:, [1, 3 * f + 1]]
    if kind == "grav":
        return grav[:, [0, 1, f + 1], :].reshape(len(grav), -1)
    return dirs[:, [0, 1, 2, 3 * f, 3 * f + 1, 3 * f + 2]]


def cap_of(kind):
    th = np.radians(CAP_DEG)
    return th * np.sqrt({"pitch": 2, "grav": 3}.get(kind, 2))


class Session:
    def __init__(self, path):
        self.name = Path(path).stem
        self.d, self.dirs, self.grav = load(path)
        self.holds = {}                                    # name -> frame indices
        for m in self.d["marks"]:
            if m["name"] in ("STILL", "MOVE") or m["name"].startswith("SELF"):
                continue
            if "+" in m["name"]:
                continue                                   # the old two-pair rock stage
            if m["name"].endswith(" straight"):
                continue                                   # dropped 2026-12-16: ring touches only
            self.holds[m["name"]] = window(self.d, m["name"])
        st = next(x for x in self.d["marks"] if x["name"] == "STILL")
        self.start = np.arange(st["f1"] // 2, st["f1"] // 2 + 25)   # first 1 s after the zero, hand still flat
        self.drift = self.measure_drift()

    def ok(self, idx):
        return idx[~np.isnan(self.dirs[idx, 0])]

    def measure_drift(self):
        """Per digit: (sideways, bend) angle in rad, FLATCHECK minus start."""
        a = np.nanmean(self.dirs[self.start], 0).reshape(5, 3)
        b = np.nanmean(self.dirs[self.holds["FLATCHECK"]], 0).reshape(5, 3)
        side = np.arctan2(b[:, 0], b[:, 2]) - np.arctan2(a[:, 0], a[:, 2])
        bend = np.arcsin(np.clip(b[:, 1], -1, 1)) - np.arcsin(np.clip(a[:, 1], -1, 1))
        return side, bend

    def train(self, use=lambda name, cls, kind: True):
        """List of (class, kind, frame indices) for the training holds."""
        out = [("NONE", "FLAT", self.ok(self.start))]
        for name, idx in self.holds.items():
            cls, kind = stage_class(name)
            if name == "FLATCHECK" or not use(name, cls, kind):
                continue
            out.append((cls, kind, self.ok(idx)))
        return out


# ---------- detectors: each returns a function rows(dirs, grav) -> list of predicted pair or None

def m0_like(S, holds, near_is_touch):
    """M0 (near_is_touch False) and A (True). Templates on dir, thumb + finger digits."""
    tpls = []
    for cls, kind, idx in holds:
        if cls == "NONE" or (kind == "near" and not near_is_touch):
            continue
        X = feats("dir", S.dirs[idx], None, cls)
        mu = X.mean(0)
        spread = np.sqrt(np.mean(np.sum((X - mu) ** 2, 1)))
        tpls.append({"pair": cls, "kind": kind, "mu": mu, "r": max(0.3, 3 * spread)})
    limits = [(cls, kind, S.dirs[idx].mean(0)) for cls, kind, idx in holds
              if cls == "NONE" or (kind == "near" and not near_is_touch)]
    for t in tpls:
        f = PAIRS[t["pair"]]
        cols = [0, 1, 2, 3 * f, 3 * f + 1, 3 * f + 2]
        for _, _, m in limits:
            t["r"] = min(t["r"], np.linalg.norm(t["mu"] - m[cols]) / 2)
        if near_is_touch:                                  # other pairs' templates limit too
            for cls, kind, idx in holds:
                if cls not in ("NONE", t["pair"]):
                    t["r"] = min(t["r"], np.linalg.norm(t["mu"] - S.dirs[idx].mean(0)[cols]) / 2)
    for p in PAIRS:                                        # a pair's tightest radius holds for all its poses
        mine = [t for t in tpls if t["pair"] == p]
        r = min(t["r"] for t in mine) if mine else 0
        for t in mine:
            t["r"] = r

    def run(dirs, grav):
        out = []
        for row in dirs:
            on = {t["pair"] for t in tpls if np.linalg.norm(feats("dir", row[None], None, t["pair"])[0] - t["mu"]) < t["r"]}
            out.append(on.pop() if len(on) == 1 else ("MULTI" if on else None))
        return out
    return run


def ratio_detector(S, holds, kind="dir", maha=False, anchor=None, ratio=RATIO):
    """C family. anchor: per-digit sideways correction (rad) applied to live rows (method D)."""
    cents = {p: [] for p in PAIRS}                         # per pair: list of (class, centroid) in its subspace
    icov = {}
    for p in PAIRS:
        within = []
        for cls, k, idx in holds:
            X = feats(kind, S.dirs[idx], S.grav[idx], p)
            cents[p].append((cls, X.mean(0)))
            within.append(X - X.mean(0))
        if maha:
            W = np.concatenate(within)
            C = np.cov(W.T)
            C += 0.1 * np.trace(C) / len(C) * np.eye(len(C))
            icov[p] = np.linalg.inv(C)
    cap = cap_of(kind)

    def dist(p, x, c):
        v = x - c
        return float(np.sqrt(v @ icov[p] @ v)) if maha else float(np.linalg.norm(v))

    def run(dirs, grav):
        if anchor is not None:
            dirs = rotate(dirs, -anchor, np.zeros(5))
        out = []
        for i in range(len(dirs)):
            if np.isnan(dirs[i, 0]):
                out.append(None)
                continue
            best = None
            for p in PAIRS:
                x = feats(kind, dirs[i:i + 1], grav[i:i + 1], p)[0]
                ds = {}
                for cls, c in cents[p]:
                    ds[cls] = min(ds.get(cls, 9e9), dist(p, x, c))
                dp = ds[p]
                other = min(v for c, v in ds.items() if c != p)
                if dp < ratio * other and (maha or dp < cap) and (best is None or dp < best[1]):
                    best = (p, dp)
            out.append(best[0] if best else None)
        return out
    return run


def rotate(dirs, side, bend):
    """Turn each digit's direction by side (about hand +Y) then bend (about hand +X), rad per digit."""
    out = dirs.copy()
    for g in range(5):
        v = dirs[:, 3 * g:3 * g + 3]
        cs, ss = np.cos(side[g]), np.sin(side[g])
        x, y, z = v[:, 0] * cs + v[:, 2] * ss, v[:, 1], -v[:, 0] * ss + v[:, 2] * cs
        cb, sb = np.cos(bend[g]), np.sin(bend[g])
        out[:, 3 * g:3 * g + 3] = np.stack([x, y * cb - z * sb, y * sb + z * cb], 1)
    return out


def score(pred, want):
    pred = [p for p in pred]
    n = len(pred)
    if want is None:
        return {"n": n, "false": sum(p is not None for p in pred) / n}
    return {"n": n, "recall": sum(p == want for p in pred) / n,
            "wrong": sum(p is not None and p != want for p in pred) / n}


def evaluate(S):
    res = {}
    full = S.train()
    makers = {
        "M0": lambda h: m0_like(S, h, False),
        "A": lambda h: m0_like(S, h, True),
        "C": lambda h: ratio_detector(S, h),
        "C85": lambda h: ratio_detector(S, h, ratio=0.85),
        "C1": lambda h: ratio_detector(S, h, ratio=1.0),
        "Cmah": lambda h: ratio_detector(S, h, maha=True),
        "Cp": lambda h: ratio_detector(S, h, "pitch"),
        "Cg": lambda h: ratio_detector(S, h, "grav"),
    }
    self_marks = [m for m in S.d["marks"] if m["name"].startswith("SELF")]
    flat_self = [m for m in self_marks if "Flat" in m["name"]]
    for mname, make in makers.items():
        r = res[mname] = {}
        det = make(full)
        neg = list(S.ok(window(S.d, "MOVE"))) + list(S.ok(S.holds["FLATCHECK"]))
        if flat_self:
            neg += list(S.ok(window(S.d, flat_self[0]["name"], True)))
        neg = np.array(neg)
        r["neg"] = score(det(S.dirs[neg], S.grav[neg]), None)
        # held-out non-touch shapes: train without the fist, test the fist; same for spread
        rec = []
        for shape in ("FIST", "SPREAD"):
            other = make(S.train(lambda n, c, k: n != shape))
            idx = S.ok(S.holds[shape])
            rec.append(score(other(S.dirs[idx], S.grav[idx]), None))
        r["negLO"] = merge(rec)
        # drift: touch holds with this run's own start-to-FLATCHECK offset added
        if mname not in ("Cg",):
            rec = []
            for name, idx in S.holds.items():
                cls, kind = stage_class(name)
                if kind == "ring":
                    rec.append(score(det(rotate(S.dirs[S.ok(idx)], *S.drift), S.grav[S.ok(idx)]), cls))
            r["drift"] = merge(rec)
        # ringLO: leave the ring holds out, test them
        rec = []
        other = make(S.train(lambda n, c, k: k != "ring"))
        for name, idx in S.holds.items():
            cls, kind = stage_class(name)
            if kind == "ring":
                rec.append(score(other(S.dirs[S.ok(idx)], S.grav[S.ok(idx)]), cls))
        r["ringLO"] = merge(rec)
        # near misses, scored as touches (L7), by a model not trained on them
        if mname != "M0":
            nonear = make(S.train(lambda n, c, k: k != "near"))
            rec = []
            for name, idx in S.holds.items():
                cls, kind = stage_class(name)
                if kind == "near":
                    rec.append(score(nonear(S.dirs[S.ok(idx)], S.grav[S.ok(idx)]), cls))
            r["near"] = merge(rec)
        if self_marks:
            per = {}
            for m in self_marks:
                if "Flat" in m["name"]:
                    continue
                p = {"index": "TI", "middle": "TM", "ring": "TR", "pinky": "TP"}[m["name"].split()[-1]]
                idx = S.ok(window(S.d, m["name"], True))
                per[p] = score(det(S.dirs[idx], S.grav[idx]), p)
            r["self"] = merge(list(per.values()))
            r["self_per"] = {p: round(v["recall"], 2) for p, v in per.items()}
    if any(m["name"] == "SELF Flat hand, nothing touching" for m in self_marks):
        # D: re-anchor the sideways angle at FLATCHECK (the last moment the pose is known)
        det = ratio_detector(S, full, anchor=S.drift[0])
        per = {}
        for m in self_marks:
            idx = S.ok(window(S.d, m["name"], True))
            if "Flat" in m["name"]:
                res.setdefault("D", {})["neg"] = score(det(S.dirs[idx], S.grav[idx]), None)
                continue
            p = {"index": "TI", "middle": "TM", "ring": "TR", "pinky": "TP"}[m["name"].split()[-1]]
            per[p] = score(det(S.dirs[idx], S.grav[idx]), p)
        res["D"]["self"] = merge(list(per.values()))
        res["D"]["self_per"] = {p: round(v["recall"], 2) for p, v in per.items()}
    return res


def merge(scores):
    n = sum(s["n"] for s in scores)
    out = {"n": n}
    for k in ("recall", "wrong", "false"):
        if k in scores[0]:
            out[k] = round(sum(s[k] * s["n"] for s in scores) / n, 3)
    return out


def repeat_distances(S):
    """v3 only: how far each self-test touch sits from its nearest hold, and from its near miss,
    in the pair's digits, split into the part the FLATCHECK sideways re-anchor removes and the rest."""
    out = {}
    for m in S.d["marks"]:
        if not m["name"].startswith("SELF") or "Flat" in m["name"]:
            continue
        p = {"index": "TI", "middle": "TM", "ring": "TR", "pinky": "TP"}[m["name"].split()[-1]]
        idx = S.ok(window(S.d, m["name"], True))
        x = feats("dir", S.dirs[idx], None, p).mean(0)
        xa = feats("dir", rotate(S.dirs[idx], -S.drift[0], np.zeros(5)), None, p).mean(0)
        touch = [feats("dir", S.dirs[i], None, p).mean(0) for n, i in S.holds.items() if n.startswith(p + " ")]
        near = feats("dir", S.dirs[S.holds["NEAR" + p]], None, p).mean(0)
        out[p] = {"to_touch": round(min(np.linalg.norm(x - t) for t in touch), 3),
                  "to_touch_reanchored": round(min(np.linalg.norm(xa - t) for t in touch), 3),
                  "near_to_touch": round(min(np.linalg.norm(near - t) for t in touch), 3)}
    return out


def main():
    as_json = "--json" in sys.argv
    files = [a for a in sys.argv[1:] if not a.startswith("--")] or [str(ROOT / "10-touch-detection" / f) for f in DEFAULT]
    allres = {}
    for f in files:
        S = Session(f)
        res = evaluate(S)
        res["_drift_deg"] = {"side": np.round(np.degrees(S.drift[0]), 1).tolist(),
                             "bend": np.round(np.degrees(S.drift[1]), 1).tolist()}
        if any(m["name"].startswith("SELF") for m in S.d["marks"]):
            res["_repeat"] = repeat_distances(S)
        allres[S.name] = res
    if as_json:
        print(json.dumps(allres))
        return
    for name, res in allres.items():
        print(f"\n== {name} ==")
        print(f"start-to-FLATCHECK offset per digit (thumb..pinky), deg: sideways {res['_drift_deg']['side']}  bend {res['_drift_deg']['bend']}")
        if "_repeat" in res:
            print("self-test touch distance to its nearest hold / after sideways re-anchor / near miss to touch:")
            for p, v in res["_repeat"].items():
                print(f"  {p}: {v['to_touch']:.2f} / {v['to_touch_reanchored']:.2f} / {v['near_to_touch']:.2f}")
        print(f"{'method':6} {'self rec':>8} {'self wrong':>10} {'ringLO rec':>10} {'ringLO wrong':>12} {'drift rec':>9} {'near rec':>8} {'false':>6} {'falseLO':>7}")
        for m, r in res.items():
            if m.startswith("_"):
                continue
            g = lambda k, f: f"{r[k][f]:.2f}" if k in r and f in r[k] else "-"
            print(f"{m:6} {g('self', 'recall'):>8} {g('self', 'wrong'):>10} {g('ringLO', 'recall'):>10} {g('ringLO', 'wrong'):>12}"
                  f" {g('drift', 'recall'):>9} {g('near', 'recall'):>8} {g('neg', 'false'):>6} {g('negLO', 'false'):>7}"
                  + (f"   self per pair {r['self_per']}" if "self_per" in r else ""))


if __name__ == "__main__":
    main()
