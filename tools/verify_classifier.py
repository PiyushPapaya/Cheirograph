#!/usr/bin/env python3
"""verify_classifier.py - checks train_classifier.py and the kNN in train_baseline.py.

  1. no leakage: in every leave-one-session-out fold the held-out session's rows never reach
     fit(), and moving them far away does not change that fold's model
  2. the reject rule needs both tau and margin, and NaN is always rejected
  3. a feature that is constant in training and not in the test session (R5 is exactly 0
     whenever gravity lies along the fingers) must not blow the scaled value up
  4. JSON and C header agree: the header is parsed and run in float32, as the device would,
     including weights that are whole numbers ("0f" is not a C literal)

Prints PASS or FAIL per check and exits 1 on any failure.
"""
import re
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import train_baseline as tb                                          # noqa: E402
import train_classifier as tc                                        # noqa: E402

failures = []


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'} - {name}" + (f"  [{detail}]" if detail else ""))
    if not ok:
        failures.append(name)


def blobs(rng, n_sess=3, reps=8, C=3, d=6):
    """Three well separated classes, every session a little shifted."""
    centres = rng.normal(0, 3, (C, d))
    X, y, s = [], [], []
    for k in range(n_sess):
        shift = rng.normal(0, 0.2, d)
        for c in range(C):
            X.append(centres[c] + shift + rng.normal(0, 0.3, (reps, d)))
            y += [c] * reps
            s += [f"20261101-{k + 1:02d}"] * reps
    return np.concatenate(X), np.array(y), np.array(s)


def leakage(rng):
    X, yi, sess = blobs(rng)
    seen = []
    real = tc.fit

    def spy(Xtr, *a, **k):
        seen.append(Xtr.copy())
        return real(Xtr, *a, **k)

    tc.fit = spy
    try:
        tc.loso(X, yi, sess, 3, "logreg")
    finally:
        tc.fit = real
    bad = 0
    for s, Xtr in zip(np.unique(sess), seen):
        held = {r.tobytes() for r in X[sess == s]}
        bad += sum(r.tobytes() in held for r in Xtr)
    check("LOSO: no held-out row reaches fit()", len(seen) == 3 and bad == 0, f"{bad} rows")

    # move the held-out session far away: its fold's model must stay what it was
    last = sess == np.unique(sess)[-1]
    X2 = X.copy()
    X2[last] += 50
    a, b = real(X[~last], yi[~last], 3, "logreg"), real(X2[~last], yi[~last], 3, "logreg")
    P = tc.loso(X2, yi, sess, 3, "logreg")
    check("LOSO: the held-out session does not change its own fold's scaling",
          np.array_equal(a["mean"], b["mean"]) and np.allclose(P[last], tc.proba(a, X2[last])))

    # kNN: one test row far away must not change how the other test rows are read
    Xte = X[last]
    far = np.vstack([Xte, np.full((1, X.shape[1]), 1e6)])
    check("kNN: scaled with training statistics only",
          np.array_equal(tb.knn_predict(X[~last], yi[~last], Xte, 5),
                         tb.knn_predict(X[~last], yi[~last], far, 5)[:-1]))


def reject():
    P = np.array([[0.85, 0.10, 0.05], [0.79, 0.11, 0.10], [0.55, 0.45, 0.0], [np.nan] * 3])
    check("reject: tau 0.8", tc.accept(P, 0.8).tolist() == [True, False, False, False])
    check("reject: margin 0.2 still applies at a low tau", tc.accept(P, 0.5).tolist() == [True, True, False, False])


def constant_feature(rng):
    X, yi, sess = blobs(rng)
    X = np.hstack([X, np.zeros((len(X), 1))])
    te = sess == np.unique(sess)[-1]
    X[te, -1] = 10.0                                  # 10 deg, only in the held-out session
    for kind in ("logreg", "mlp"):
        m = tc.fit(X[~te], yi[~te], 3, kind)
        z = (X[te] - m["mean"]) / m["std"]
        acc = np.mean(tc.proba(m, X[te]).argmax(1) == yi[te])
        check(f"{kind}: constant training feature stays in scale", np.abs(z[:, -1]).max() <= 10 and acc > 0.9,
              f"max scaled {np.abs(z[:, -1]).max():.3g}, accuracy {acc:.0%}")
    near = X[te].copy()
    near[: len(near) // 2, -1] = 0.0                  # half of them at the training value
    pred = tb.knn_predict(X[~te], yi[~te], near, 5)
    check("kNN: constant training feature does not decide", np.mean(pred == yi[te]) > 0.9)


def parse_header(text):
    nums = {}
    for m in re.finditer(r"static const float MODEL_(\w+)((?:\[\d+\])+) = \{(.*?)\};", text, re.S):
        lits = re.findall(r"[^\s,{}]+", m.group(3))
        # C++: a floating literal needs a point or an exponent before the f suffix
        bad = [v for v in lits if not re.fullmatch(r"-?(\d+\.\d*|\.\d+|\d+(\.\d*)?e[+-]?\d+)(e[+-]?\d+)?f", v)]
        shape = [int(n) for n in re.findall(r"\[(\d+)\]", m.group(2))]
        nums[m.group(1)] = (np.array([float(v[:-1]) for v in lits], np.float32).reshape(shape), bad)
    return nums


def run_header(nums, X):
    """The device's arithmetic: float32 all the way."""
    g = {k: v[0] for k, v in nums.items()}
    Z = (X.astype(np.float32) - g["MEAN"]) / g["STD"]
    if "W" in g:
        s = Z @ g["W"].T + g["b"]
    else:
        s = np.maximum(Z @ g["W1"].T + g["b1"], np.float32(0)) @ g["W2"].T + g["b2"]
    e = np.exp(s - s.max(1, keepdims=True))
    return e / e.sum(1, keepdims=True)


def parity(rng):
    X, yi, sess = blobs(rng)
    X = np.hstack([X, np.zeros((len(X), 1))])         # a constant column: mean 0, whole-number std
    with tempfile.TemporaryDirectory() as tmp:
        for kind in ("logreg", "mlp"):
            m = tc.fit(X, yi, 3, kind)
            jp, hp = Path(tmp) / f"{kind}.json", Path(tmp) / f"{kind}.h"
            tc.export_json(m, ["A", "B", "REST"], "quat", 1.0, sorted(set(sess)), jp)
            d = tc.load_json(jp)
            tc.export_header(d, jp.name, hp)
            text = hp.read_text(encoding="utf-8")
            nums = parse_header(text)
            bad = [b for _, bs in nums.values() for b in bs]
            check(f"{kind}: every C number is a valid float literal", not bad, f"{bad[:3]}")
            P, H = tc.predict_json(d, X), run_header(nums, X)
            check(f"{kind}: C header in float32 = JSON", np.abs(P - H).max() < 1e-4 and
                  np.array_equal(P.argmax(1), H.argmax(1)), f"max diff {np.abs(P - H).max():.1e}")
            tau = float(re.search(r"MODEL_TAU (\S+)f", text).group(1))
            names = re.search(r"MODEL_CLASSES\[MODEL_C\] = \{ (.*) \}", text).group(1)
            check(f"{kind}: sizes, tau, margin and class order in the header",
                  f"MODEL_D {X.shape[1]}\n" in text and "MODEL_C 3\n" in text and tau == 1.0
                  and f"MODEL_MARGIN {tc.MARGIN}f" in text and names == '"A", "B", "REST"')


def main():
    rng = np.random.default_rng(0)
    leakage(rng)
    reject()
    constant_feature(rng)
    parity(rng)
    print("RESULT: " + ("PASS" if not failures else f"FAIL ({len(failures)})"))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
