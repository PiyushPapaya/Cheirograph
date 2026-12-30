#!/usr/bin/env python3
"""verify_check_dataset.py - prove check_dataset.py catches each fault it claims to.

Generates a small clean synthetic dataset, confirms the checker PASSES it,
then plants one fault at a time in a copy and confirms the checker FAILS with
the expected message. Same idea as the verify_*.mjs scripts for the dashboard.

Usage:
    python verify_check_dataset.py
Exit code 0 = every check passed.
"""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PY = sys.executable


def run_checker(folder, *extra):
    r = subprocess.run([PY, str(HERE / "check_dataset.py"), str(folder), *extra],
                       capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def edit_first_row(path, fn):
    """Apply fn(list_of_fields) -> list_of_fields to the first data row of a CSV."""
    lines = path.read_text(encoding="utf-8").splitlines()
    i = next(k for k, l in enumerate(lines) if l and not l.startswith("#") and not l.startswith("label"))
    lines[i] = ",".join(fn(lines[i].split(",")))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def col(name):
    from batch_io import EXPECTED_HEADER
    return EXPECTED_HEADER.index(name)


def set_fields(**vals):
    def fn(f):
        for k, v in vals.items():
            f[col(k)] = v
        return f
    return fn


def edit_meta(path, fn):
    """Apply fn(dict) -> dict to the '# meta {...}' line. fn returning None drops the line."""
    out = []
    for l in path.read_text(encoding="utf-8").splitlines():
        if l.startswith("# meta "):
            m = fn(json.loads(l[7:]))
            if m is None:
                continue
            l = "# meta " + json.dumps(m)
        out.append(l)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def pinky_accel(vec):
    return set_fields(pinky_ax=f"{vec[0]:.5f}", pinky_ay=f"{vec[1]:.5f}", pinky_az=f"{vec[2]:.5f}")


def main():
    sys.path.insert(0, str(HERE))
    import numpy as np
    from batch_io import DEFAULT_OFFSETS
    results = []

    def check(name, ok, out=""):
        results.append(ok)
        print(f"  [{'ok' if ok else 'FAIL'}] {name}")
        if not ok:
            print("        " + out.replace("\n", "\n        ")[:1500])

    with tempfile.TemporaryDirectory() as tmp:
        clean = Path(tmp) / "clean"
        subprocess.run([PY, str(HERE / "make_synthetic_batch.py"), "--out", str(clean),
                        "--letters", "AB", "--sessions", "3", "--reps", "10"],
                       check=True, capture_output=True)

        code, out = run_checker(clean)
        check("clean data passes", code == 0 and "RESULT: PASS" in out, out)
        code, out = run_checker(clean, "--strict")
        check("--strict passes when every letter has 30 reps over 3 sessions",
              code == 0, out)
        code, out = run_checker(clean, "--strict", "--goal-reps", "40")
        check("--strict fails when a letter is short", code == 1 and "SHORT" in out, out)

        # (description, function that breaks the copied folder, text expected in the output)
        def first_file(d):
            return sorted(d.glob("*.csv"))[0]

        def legacy(d):
            p = first_file(d)
            p.write_text(p.read_text(encoding="utf-8").replace("hand-relative", "own-zero"), encoding="utf-8")

        def duplicate_file(d):
            p = first_file(d)
            shutil.copy(p, d / p.name.replace(".csv", "1.csv"))

        def stuck(d):
            p = first_file(d)
            lines = p.read_text(encoding="utf-8").splitlines()
            rows = [k for k, l in enumerate(lines) if l and not l[0] in "#l"]
            a, b = lines[rows[0]].split(","), lines[rows[1]].split(",")
            s = col("thumb_ax")
            b[s:s + 6] = a[s:s + 6]                     # thumb raw frozen across two reps
            lines[rows[1]] = ",".join(b)
            p.write_text("\n".join(lines) + "\n", encoding="utf-8")

        faults = [
            ("pre-fix export (no hand-relative marker)", legacy, "pre-2026-10-06 export"),
            ("dropped sensor (all-zero accel)",
             lambda d: edit_first_row(first_file(d), set_fields(ring_ax="0", ring_ay="0", ring_az="0")),
             "ring: dropped"),
            ("accel far from 1 g",
             lambda d: edit_first_row(first_file(d), set_fields(index_ax="1.5")), "index: |a| ="),
            ("non-unit quaternion",
             lambda d: edit_first_row(first_file(d), set_fields(middle_qw="0.5", middle_qx="0.5",
                                                                middle_qy="0", middle_qz="0")),
             "not unit"),
            ("unpinned sign (qw < 0)",
             lambda d: edit_first_row(first_file(d), set_fields(pinky_qw="-1", pinky_qx="0",
                                                                pinky_qy="0", pinky_qz="0")),
             "qw < 0"),
            ("NaN", lambda d: edit_first_row(first_file(d), set_fields(hand_gx="nan")), "NaN/inf"),
            ("short row", lambda d: edit_first_row(first_file(d), lambda f: f[:-3]), "columns, expected"),
            ("stuck sensor", stuck, "thumb: raw values identical"),
            ("same export saved twice", duplicate_file, "exact duplicate"),
        ]
        for name, breaker, expect in faults:
            broken = Path(tmp) / "broken"
            if broken.exists():
                shutil.rmtree(broken)
            shutil.copytree(clean, broken)
            breaker(broken)
            code, out = run_checker(broken)
            check(f"catches {name}", code == 1 and expect in out, out)

        # accel offsets and the meta line (WP-09). A real pinky reads 0.75 g raw, so the 1 g
        # gate must run on raw minus the offsets stored in the file. The planted first row has
        # the pinky's true gravity pointing against its offset, which makes the raw |a| 0.66 g.
        OFF = DEFAULT_OFFSETS[5]
        g_unit = -OFF / np.linalg.norm(OFF)

        def planted(name, true_a, meta_offsets, drop_meta=False, break_meta=False):
            d = Path(tmp) / name
            if d.exists():
                shutil.rmtree(d)
            shutil.copytree(clean, d)
            f = first_file(d)
            edit_first_row(f, pinky_accel(true_a + OFF))
            def put(m):
                if drop_meta:
                    return None
                if meta_offsets is not None:
                    m["offsets"][5] = list(meta_offsets)
                return m
            edit_meta(f, put)
            if break_meta:
                f.write_text(f.read_text(encoding="utf-8").replace("# meta {", "# meta {{", 1), encoding="utf-8")
            return run_checker(d)

        code, out = planted("off1", g_unit, OFF)
        check("pinky raw 0.66 g passes when the file's offsets explain it", code == 0, out)
        code, out = planted("off2", g_unit, [0, 0, 0])
        check("same data with zero offsets in meta fails on the pinky |a|",
              code == 1 and "pinky: |a| =" in out, out)
        code, out = planted("off3", g_unit, None, drop_meta=True)
        check("same data without a meta line warns about default offsets and passes",
              code == 0 and "default offsets" in out, out)
        code, out = planted("off4", 0.70 * g_unit, OFF)
        check("pinky true |a| 0.70 g still fails after the right offsets",
              code == 1 and "pinky: |a| = 0.70" in out, out)
        code, out = planted("off5", -OFF, OFF)    # raw = 0: the firmware sent zeros
        check("pinky all-zero row reads as dropped, not as bad accel",
              code == 1 and "pinky: dropped" in out and "pinky: |a|" not in out, out)
        code, out = planted("off6", g_unit, OFF, break_meta=True)
        check("broken meta JSON is reported", code == 1 and "bad meta JSON" in out, out)

        # unrenamed file: warning only, still passes
        unnamed = Path(tmp) / "unnamed"
        unnamed.mkdir()
        shutil.copy(first_file(clean), unnamed / "handrig_batch_1760000000000.csv")
        edit_meta(first_file(unnamed), lambda m: None)
        code, out = run_checker(unnamed)
        check("un-renamed file warns but passes", code == 0 and "session unknown" in out, out)

        # the names and the meta session the dashboard writes: set name, and session 01 on three days
        days = Path(tmp) / "days"
        days.mkdir()
        for i, p in enumerate(sorted(clean.glob("*.csv"))):
            q = days / f"handrig_batch_STARTER_01_{1760000000000 + i}.csv"
            shutil.copy(p, q)
            n = p.name.split("_")[3]
            edit_meta(q, lambda m: {**m, "session": {"set": "STARTER", "number": "01", "id": f"202611{n}-01"}})
        code, out = run_checker(days, "--strict")
        check("session 01 on three days counts as three sessions (meta.session.id)", code == 0, out)
        check("a set name in the file name is not taken for a letter", "file name says" not in out, out)

        # one session number used for two sittings, in a subfolder, next to a raw stream
        gap = Path(tmp) / "gap"
        (gap / "raw").mkdir(parents=True)
        for i, p in enumerate(sorted(clean.glob("*.csv"))[:2]):
            q = gap / "raw" / f"handrig_batch_STARTER_01_{1760000000000 + i}.csv"
            shutil.copy(p, q)
            edit_meta(q, lambda m: {**m, "session": {"set": "STARTER", "number": "01", "id": "20261101-01"}})
        late = gap / "raw" / "handrig_batch_STARTER_01_1760000000001.csv"
        lines = late.read_text(encoding="utf-8").splitlines()
        k0 = next(k for k, l in enumerate(lines) if l.startswith("label,"))
        for k in range(k0 + 1, len(lines)):
            f = lines[k].split(",")
            f[2] = str(int(f[2]) + 90 * 24 * 3600 * 1000)
            lines[k] = ",".join(f)
        late.write_text("\n".join(lines) + "\n", encoding="utf-8")
        (gap / "raw" / "handrig_raw_1760000000002.csv").write_text("t_ms,hand_ax\n1,2\n", encoding="utf-8")
        code, out = run_checker(gap)
        check("a long pause inside one session id warns", "min pause inside it" in out, out)
        check("subfolders are searched, raw streams skipped", "Checked 2 file(s)" in out, out)
        code, out = run_checker(clean)
        check("no pause warning on clean sessions", "min pause inside it" not in out, out)

        remap = Path(tmp) / "remap"
        remap.mkdir()
        shutil.copy(first_file(clean), remap)
        edit_meta(first_file(remap), lambda m: {**m, "handRemap": "hand_fwd_pY"})
        code, out = run_checker(remap)
        check("a hand remap the feature code does not know is reported", code == 1 and "handRemap" in out, out)

    print(f"\n{sum(results)}/{len(results)} checks passed")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
