#!/usr/bin/env python3
"""verify_after_session.py - runs after_session.py on synthetic FIVE data.

One session: no score, but a model. Two sessions: score, confusion matrix, model.
A broken file: stops before training. No file: says where to put it."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run(name, *args):
    r = subprocess.run([sys.executable, str(HERE / name), *map(str, args)], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def main():
    fails = []

    def check(name, ok, out=""):
        print(f"{'ok  ' if ok else 'FAIL'} {name}")
        if not ok:
            fails.append(name)
            print(out)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for n in (1, 2):
            code, out = run("make_synthetic_batch.py", "--letters", "ABLVY", "--sessions", n, "--reps", 10, "--out", tmp / f"s{n}")
            assert code == 0, out
        code, out = run("after_session.py", tmp / "s1", "--out", tmp / "o1")
        check("one session: no score, model written", code == 0 and "No honest score yet" in out
              and "%" not in out.split("== 2. Score ==")[-1] and (tmp / "o1" / "letter_model.json").exists(), out)
        code, out = run("after_session.py", tmp / "s2", "--out", tmp / "o2")
        check("two sessions: score, matrix and model", code == 0 and "<- used" in out and (tmp / "o2" / "confusion.png").exists(), out)
        m = json.loads((tmp / "o2" / "letter_model.json").read_text())
        check("model has the five letters and both sessions", m["classes"] == list("ABLVY") and len(m["trainedOn"]) == 2, str(m)[:300])
        f = next((tmp / "s1").rglob("*.csv"))
        f.write_text(f.read_text(encoding="utf-8").replace("hand-relative", "x"), encoding="utf-8")
        code, out = run("after_session.py", tmp / "s1", "--out", tmp / "o3")
        check("a broken file stops it before training", code == 1 and "Stopped" in out and not (tmp / "o3").exists(), out)
        (tmp / "empty").mkdir()
        code, out = run("after_session.py", tmp / "empty")
        check("empty folder: says where the export goes", code == 1 and "ml/dataset/raw/" in out, out)
    print("FAIL" if fails else "PASS")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
