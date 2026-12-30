#!/usr/bin/env python3
"""after_session.py - the one command after a data session.

    python tools/after_session.py

Reads every batch CSV under ml/dataset/ (or the paths given) and does, in order:
  1. check_dataset.py. Stops if a file has problems.
  2. compares all feature sets with logistic regression, leave-one-session-out.
     Needs two sessions. With one session there is no honest score, so none is printed.
  3. trains the final model on all reps and writes ml/out/letter_model.json, which the
     dashboard loads (Advanced > Letter model) to show the letter live.
  4. with two or more sessions: per-letter recall, confused pairs and ml/out/confusion.png

The best feature set is picked by the same score that is printed, out of ten, so that score is
a little optimistic. Sets within 1 point count as equal: then one without heading drift wins,
then the smaller one.
"""
import argparse
import subprocess
import sys
from pathlib import Path

import numpy as np

from batch_io import find_csvs, load_batch, session_key
from train_baseline import FEATURE_SETS, HEADING_SETS, confusion, features, scorable, warn_unscored
from train_classifier import export_json, fit, loso

ROOT = Path(__file__).resolve().parent.parent
ONE_SESSION_SET = "G18+P5"      # not compared yet with one session: gravity only, so nothing drifts
TIE = 0.01


def compare(files, y, yi, sess, C, ok):
    """[(accuracy, kind, dims, predictions)], best first."""
    rows = []
    for kind in FEATURE_SETS:
        X = np.concatenate([features(f, kind) for f in files])
        pred = loso(X, yi, sess, C, "logreg").argmax(1)
        rows.append((float(np.mean((pred == yi)[ok])), kind, X.shape[1], pred))
    top = max(r[0] for r in rows)
    near = [r for r in rows if r[0] >= top - TIE]
    best = min(near, key=lambda r: (r[1] in HEADING_SETS, r[2]))
    rest = sorted((r for r in rows if r is not best), key=lambda r: -r[0])
    return [best] + rest


def confusion_png(m, labels, title, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    share = m / np.maximum(m.sum(1, keepdims=True), 1)
    size = 2.5 + 0.45 * len(labels)
    fig, ax = plt.subplots(figsize=(size, size))
    ax.imshow(share, cmap="Greys", vmin=0, vmax=1)
    for i, j in zip(*np.nonzero(m)):
        ax.text(j, i, m[i, j], ha="center", va="center", color="white" if share[i, j] > 0.5 else "black")
    ax.set_xticks(range(len(labels)), labels, rotation=90 if max(map(len, labels)) > 2 else 0)
    ax.set_yticks(range(len(labels)), labels)
    ax.set_xlabel("predicted")
    ax.set_ylabel("true")
    ax.set_title(title, fontsize=10)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="*", default=[str(ROOT / "ml" / "dataset")])
    ap.add_argument("--out", default=str(ROOT / "ml" / "out"))
    ap.add_argument("--tau", type=float, default=0.8, help="reject threshold stored in the model")
    args = ap.parse_args()
    if not find_csvs(args.paths):
        sys.exit(f"no batch CSV under {', '.join(args.paths)}. Move the export into ml/dataset/raw/ first.")

    print("== 1. Check ==", flush=True)
    if subprocess.run([sys.executable, str(Path(__file__).with_name("check_dataset.py")), *args.paths]).returncode:
        sys.exit("\nStopped: fix or re-record the rows marked FAIL first.")

    files = [f for f in map(load_batch, find_csvs(args.paths)) if f.labels]
    y = np.array([lab for f in files for lab in f.labels])
    sess = np.array([session_key(f) for f in files for _ in f.labels])
    classes = sorted(set(y))
    if len(classes) < 2:
        sys.exit("\nOnly one letter recorded, nothing to train.")
    yi = np.array([classes.index(c) for c in y])
    sessions = sorted(set(sess))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    print("\n== 2. Score ==")
    ok = scorable(y, sess)
    kind = ONE_SESSION_SET
    if len(sessions) < 2 or "?" in sessions or not ok.any():
        print("No honest score yet: that needs the same letters in two sessions (glove off and on in between).")
    else:
        warn_unscored(y, ok)
        ranked = compare(files, y, yi, sess, len(classes), ok)
        acc, kind, _, pred = ranked[0]
        print(f"Leave-one-session-out, logistic regression, {int(ok.sum())} reps, {len(sessions)} sessions:")
        for a, k, dims, _ in ranked:
            print(f"  {k:<10}{dims:>3} numbers {a:>7.1%}{'  <- used' if k == kind else ''}")
        names = np.array(classes)
        labels = sorted(set(y[ok]) | set(names[pred[ok]]))
        m = confusion(y[ok], names[pred[ok]], labels)
        print("\nRecall per letter, worst first:")
        n = m.sum(1)
        for i in sorted(np.flatnonzero(n), key=lambda i: m[i, i] / n[i]):
            wrong = ", ".join(f"{m[i, j]}x {labels[j]}" for j in np.argsort(-m[i]) if j != i and m[i, j])
            print(f"  {labels[i]:<7}{m[i, i] / n[i]:>6.0%}  ({m[i, i]}/{n[i]}){'  read as ' + wrong if wrong else ''}")
        confusion_png(m, labels, f"{kind}, leave-one-session-out, {acc:.0%}", out / "confusion.png")
        print(f"wrote {out / 'confusion.png'}")

    print("\n== 3. Model ==")
    model = fit(np.concatenate([features(f, kind) for f in files]), yi, len(classes), "logreg")
    path = out / "letter_model.json"
    export_json(model, classes, kind, args.tau, sessions, path)
    print(f"wrote {path}\n  {len(y)} reps, {len(classes)} letters, {len(sessions)} session(s), features {kind}")
    print("Dashboard: Advanced > Letter model > pick this file, then hold a letter.")


if __name__ == "__main__":
    main()
