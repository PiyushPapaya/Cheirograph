#!/usr/bin/env python3
"""check_dataset.py - quality gate for Phase 8 batch-capture CSVs.

Run it on every export before the file goes anywhere near training. It reads
one or more batch CSVs (or folders of them) written by the dashboard's
"Export batch CSV" button and reports two things:

1. Problems that make a row or a file unusable (these fail the exit code):
   - file has no "hand-relative" marker: exported before the 2026-10-06 fix,
     so its quaternions are each sensor against its own zero, not against the
     hand (see DECISIONS.md, 2026-10-06). Recapture, don't convert.
   - header or column count doesn't match the format in batch_io.py
   - NaN / inf anywhere
   - a quaternion that isn't unit length (|q| off by more than 0.01), or one
     with w < 0 (the dashboard pins w >= 0 so q and -q can't both appear)
   - a sensor whose median |accel| isn't near 1 g. The pose is held still, so
     the only acceleration is gravity. Near 0 g means the firmware sent zeros
     for a dropped sensor.
   - a sensor whose six raw medians are bit-identical to the previous rep:
     a live IMU dithers by ~20 LSB, so this means a frozen register (the
     "stuck thumb" fault in 08-ble-wireless-dashboard/README.md)
   - the same row twice (one export re-saved, or the pre-fix double export)

2. Things worth a look (warnings, they never fail the run):
   - a rep that looks like another letter: its 3 nearest reps of the same session all
     carry one other label. Usually the wrong shape was held, or the shape was sloppy.
   - fingers that lost frames since the last calibration (meta dropped)
   - one session id with a pause of over 45 min in it: probably two sittings that share
     a number, which leave-one-session-out would treat as one

3. Coverage: reps per letter per session, against the Phase 8 target
   (--goal-reps total per letter, spread over --goal-sessions sessions).
   Missing coverage is a warning, not a failure, unless --strict.

The session is meta.session.id, as in training. Files without it use the number in the
file name, so rename those first:
    handrig_batch_<letter>_<session#>_<timestamp>.csv
(see ml/future-data-collection-plan.md).

Usage:
    python check_dataset.py path/to/exports/
    python check_dataset.py a.csv b.csv --strict

Exit code: 0 = no problems, 1 = problems found (or coverage short with --strict).
"""

import argparse
import sys
from collections import defaultdict

import numpy as np

from batch_io import META_SCHEMA, SENSORS, find_csvs, load_batch, offsets_of, session_key
from train_baseline import features, standardise_fit

QUAT_NORM_TOL = 0.01      # exported at 6 decimals, so a real unit quaternion is far inside this
ACCEL_MIN_G = 0.8         # held-still pose: |a| should be ~1 g. Wider than the
ACCEL_MAX_G = 1.2         # noise-baseline check on purpose, it's a sanity bound
HAND_REMAP = "hand_fwd_pX"   # REMAP_HAND in train_baseline.py
SUSPECT_K = 3             # neighbours that must all agree on another label
SESSION_GAP_MIN = 45      # same number as SESSION_GAP_MS in the dashboard
DROPPED_G = 0.05          # firmware sends all-zero for a sensor whose read failed


def check_file(bf, problems, warnings):
    name = bf.path.name

    def bad(msg):
        problems.append(f"{name}: {msg}")

    if not bf.hand_relative:
        bad("no 'hand-relative' marker in the header comment -> pre-2026-10-06 export, "
            "quaternions are NOT hand-relative. Recapture.")
    if not bf.header_ok:
        bad("column header missing or different from the expected batch format")
    for lineno, why in bf.bad_lines:
        bad(f"line {lineno}: {why}")
    if bf.synthetic:
        warnings.append(f"{name}: SYNTHETIC test data, not a glove capture")
    if session_key(bf) == "?":
        warnings.append(f"{name}: not renamed to handrig_batch_<letter>_<session#>_<ts>.csv, "
                        "session unknown")

    if bf.meta is None:
        warnings.append(f"{name}: no meta line, default offsets used")
    elif not isinstance(bf.meta.get("schema"), int) or bf.meta["schema"] > META_SCHEMA:
        bad(f"unknown meta schema {bf.meta.get('schema')!r}")
    elif bf.meta.get("handRemap", HAND_REMAP) != HAND_REMAP:
        bad(f"handRemap {bf.meta['handRemap']!r}, the gravity features assume {HAND_REMAP!r}")

    n = len(bf.labels)
    if n == 0:
        bad("no data rows")
        return

    letter_in_name = name.split("_")[2].upper() if bf.session != "?" else None
    # A set name (STARTER, FIST, POSES, ...) holds many labels on purpose.
    if letter_in_name and len(letter_in_name) == 1 and set(bf.labels) != {letter_in_name}:
        warnings.append(f"{name}: file name says {letter_in_name} but rows are labelled "
                        f"{sorted(set(bf.labels))}")

    if not np.all(np.isfinite(bf.raw)) or not np.all(np.isfinite(bf.quat)):
        rows = sorted(set(np.where(~np.isfinite(bf.raw).all(axis=(1, 2))
                                   | ~np.isfinite(bf.quat).all(axis=(1, 2)))[0]))
        bad(f"NaN/inf in rows {rows[:10]}")

    norms = np.linalg.norm(bf.quat, axis=2)                       # (rows, 6)
    for r, s in zip(*np.where(np.abs(norms - 1) > QUAT_NORM_TOL)):
        bad(f"rep {bf.labels[r]}#{bf.reps[r]} {SENSORS[s]}: |q| = {norms[r, s]:.4f}, not unit")
    for r, s in zip(*np.where(bf.quat[:, :, 0] < 0)):
        bad(f"rep {bf.labels[r]}#{bf.reps[r]} {SENSORS[s]}: qw < 0, sign not pinned")

    # Dropped test on the RAW value: a zero row minus the pinky offset would read 0.36 g and
    # look like bad accel instead of dropped. Then the 1 g gate on the offset-corrected value,
    # because the CSV keeps raw accel and a good pinky reads 0.75 g raw (zero-point error).
    raw_mag = np.linalg.norm(bf.raw[:, :, :3], axis=2)            # (rows, 6) in g
    amag = np.linalg.norm(bf.raw[:, :, :3] - offsets_of(bf)[None], axis=2)
    dropped = raw_mag < DROPPED_G
    for r, s in zip(*np.where(dropped)):
        bad(f"rep {bf.labels[r]}#{bf.reps[r]} {SENSORS[s]}: dropped (all-zero)")
    for r, s in zip(*np.where(((amag < ACCEL_MIN_G) | (amag > ACCEL_MAX_G)) & ~dropped)):
        bad(f"rep {bf.labels[r]}#{bf.reps[r]} {SENSORS[s]}: |a| = {amag[r, s]:.2f} g")

    # Frozen register: all six medians exactly equal to the previous rep's.
    for r in range(1, n):
        same = np.all(bf.raw[r] == bf.raw[r - 1], axis=1)       # (6,) per sensor
        for s in np.where(same)[0]:
            bad(f"rep {bf.labels[r]}#{bf.reps[r]} {SENSORS[s]}: raw values identical to the "
                "previous rep -> stuck sensor")

    seen = defaultdict(list)
    for r in range(n):
        seen[(bf.labels[r], bf.reps[r])].append(r)
    for (lab, rep), rows in seen.items():
        if len(rows) > 1:
            bad(f"rep {lab}#{rep} appears {len(rows)} times")


def by_session(files):
    """{session: [(file, row), ...]} over all files, unknown sessions left out."""
    out = defaultdict(list)
    for bf in files:
        for r in range(len(bf.labels)):
            if session_key(bf) != "?":
                out[session_key(bf)].append((bf, r))
    return out


def suspect_labels(files):
    """Reps whose SUSPECT_K nearest reps of the same session all carry one other label.

    Distance is over the standardised quat features. Only sensible inside one session, where
    the reps of a letter sit close together. A letter with too few reps to have SUSPECT_K
    neighbours of its own is skipped."""
    out = []
    X = {id(bf): features(bf, "quat") for bf in files if len(bf.labels)}
    for sess, rows in sorted(by_session(files).items()):
        F = np.array([X[id(bf)][r] for bf, r in rows])
        y = [bf.labels[r] for bf, r in rows]
        if not np.all(np.isfinite(F)):
            continue                              # reported as a problem already
        mu, sd = standardise_fit(F)
        Z = (F - mu) / sd
        for i, (bf, r) in enumerate(rows):
            if y.count(y[i]) <= SUSPECT_K:
                continue
            d = ((Z - Z[i]) ** 2).sum(1)
            d[i] = np.inf                         # not its own neighbour
            near = {y[j] for j in np.argsort(d)[:SUSPECT_K]}
            if len(near) == 1 and y[i] not in near:
                out.append(f"{bf.path.name}: rep {y[i]}#{bf.reps[r]} looks like {near.pop()} "
                           "(its nearest reps this session). Wrong shape or sloppy hold?")
    return out


def session_gaps(files):
    out = []
    for sess, rows in sorted(by_session(files).items()):
        t = np.sort([bf.t_ms[r] for bf, r in rows])
        gap = np.diff(t).max() / 60000 if len(t) > 1 else 0
        if gap > SESSION_GAP_MIN:
            out.append(f"session {sess}: {gap:.0f} min pause inside it. If the glove came off, these are "
                       "two sessions and need two numbers")
    return out


def dropout_notes(files):
    out = []
    for bf in files:
        d = bf.meta.get("dropped") if isinstance(bf.meta, dict) else None
        if not isinstance(d, list) or not any(d):
            continue
        per = [f"{SENSORS[s]} {n}" for s in range(6) if (n := sum(s in row for row in d))]
        out.append(f"{bf.path.name}: {sum(map(bool, d))} of {len(d)} reps were taken after a sensor lost frames "
                   f"({', '.join(per)}). Gravity features are fine, headings (quat, dir) were bridged")
    return out


def coverage_report(files, goal_reps, goal_sessions):
    """Print a letter x session table. Returns the letters short of the goal."""
    counts = defaultdict(lambda: defaultdict(int))     # letter -> session -> reps
    for bf in files:
        for lab in bf.labels:
            counts[lab][session_key(bf)] += 1
    if not counts:
        return []

    sessions = sorted({s for per in counts.values() for s in per})
    print(f"\nCoverage (goal: >= {goal_reps} reps over >= {goal_sessions} sessions per letter)")
    width = max(6, max(map(len, sessions)) + 2)
    print("letter " + "".join(f"{'s' + s:>{width}}" for s in sessions) + "  total  status")
    short = []
    for lab in sorted(counts):
        per = counts[lab]
        total = sum(per.values())
        n_sess = sum(1 for s in per if s != "?")
        ok = total >= goal_reps and n_sess >= goal_sessions
        if not ok:
            short.append(lab)
        cells = "".join(f"{per.get(s, 0):>{width}}" for s in sessions)
        print(f"{lab:<7}{cells}  {total:>5}  {'ok' if ok else 'SHORT'}")

    totals = [sum(per.values()) for per in counts.values()]
    print(f"\n{len(counts)} letters, {sum(totals)} reps. "
          f"Smallest class {min(totals)}, largest {max(totals)} "
          f"(ratio {min(totals) / max(totals):.2f}; aim for > 0.7 so no letter is drowned out)")
    return short


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="+", help="batch CSV files and/or folders of them")
    ap.add_argument("--goal-reps", type=int, default=30)
    ap.add_argument("--goal-sessions", type=int, default=3)
    ap.add_argument("--strict", action="store_true",
                    help="also fail if any letter is short of the coverage goal")
    args = ap.parse_args()

    paths = find_csvs(args.paths)
    if not paths:
        print("no .csv files found")
        sys.exit(1)

    problems, warnings, files = [], [], []
    for p in paths:
        bf = load_batch(p)
        check_file(bf, problems, warnings)
        files.append(bf)

    # Same row in two files = an export that was saved twice. Compare the numbers,
    # not the label/rep, since rep numbers legitimately restart in a new browser.
    first_seen = {}
    for bf in files:
        for r in range(len(bf.labels)):
            key = (bf.raw[r].tobytes(), bf.quat[r].tobytes())
            where = f"{bf.path.name} rep {bf.labels[r]}#{bf.reps[r]}"
            if key in first_seen:
                problems.append(f"{where}: exact duplicate of {first_seen[key]}")
            else:
                first_seen[key] = where

    warnings += dropout_notes(files) + session_gaps(files)
    if all(bf.header_ok for bf in files):
        warnings += suspect_labels(files)

    print(f"Checked {len(files)} file(s), {sum(len(bf.labels) for bf in files)} rows.")
    for w in warnings:
        print(f"  warn: {w}")
    for p in problems:
        print(f"  FAIL: {p}")
    if not problems:
        print("  no problems found")

    short = coverage_report(files, args.goal_reps, args.goal_sessions)

    failed = bool(problems) or (args.strict and bool(short))
    print("\nRESULT:", "FAIL" if failed else "PASS")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
