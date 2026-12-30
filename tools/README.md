# tools/

Python scripts that plot and check captures from the glove, the live BLE
dashboard, and small test scripts that check the dashboard's logic. Everything
listed here exists and runs.

---

## Implemented

### `plot_imu_3d.py`  *(Phase 2)*
3D visualiser for a single-sensor raw capture. Reads a 3-column `x,y,z` CSV
(skips `#` comments and a header row), draws the samples as a time-coloured path
through 3D space, and either opens a window or saves a PNG.
- Dependency: `numpy`, `matplotlib`.
- Used to plot the Phase 2 accel/gyro bench captures.
```bash
python plot_imu_3d.py <capture.csv> --kind gyro
```

### `analyze_multi_imu.py`  *(Phase 3/4)*
Cross-sensor coherence + noise check for a multi-IMU mux bench capture.
Computes cross-sensor spread per axis, pairwise correlation against a
reference sensor, and a frame-to-frame noise estimate over the calmest
stretch of the run.
- Dependency: `numpy`.
```bash
python analyze_multi_imu.py ../04-all-six-imus-raw/movement_test.csv
```

### `analyze_calibration.py`  *(Phase 4)*
Per-sensor at-rest bias/noise check for the full 6-sensor contract format
(`millis,sensor_id,ax,ay,az,gx,gy,gz`). Reports mean accel vector + magnitude
and gyro mean/std per sensor_id — the mean accel magnitude close to 1 g is
the liveness check; a sensor stuck at exact zeros (dead mid-run) shows up
immediately.
- Dependency: `numpy`.
```bash
python analyze_calibration.py ../04-all-six-imus-raw/capture_02_full_session.csv
```

### `plot_6imu_3d.py`  *(Phase 4)*
3D accelerometer trajectory (static PNG) and animated 3D vector quiver (GIF)
for the six-sensor capture. The static plot overlays all six sensors' accel
paths, time-implicit in the curve; a sensor that dropped out shows as a
trajectory that stops dead at a point. The GIF redraws each sensor's
instantaneous accel vector as an arrow from the origin, frame by frame.
- Dependency: `numpy`, `matplotlib`, `pillow` (for the GIF writer).
```bash
python plot_6imu_3d.py ../04-all-six-imus-raw/capture_02_full_session.csv \
    --save-static ../04-all-six-imus-raw/6imu_accel_3d.png \
    --save-gif ../04-all-six-imus-raw/6imu_accel_3d.gif --stride 4
```

### `plot_multi_imu.py`  *(Phase 3/4)*
Static multi-sensor time-series plot: one subplot per gyro axis (gx/gy/gz),
one coloured line per sensor, plus a cross-sensor-spread subplot on a shared
time axis.
- Dependency: `numpy`, `matplotlib`.
```bash
python plot_multi_imu.py ../04-all-six-imus-raw/movement_test.csv --save ../04-all-six-imus-raw/five_imu_movement.png
```

---

### `handrig_dashboard.html`  *(Phase 7.5)*
Live BLE dashboard — no build step, no server, open the file directly in
Chrome or Edge (desktop or Android, needs Web Bluetooth). Connects to the
glove's Nordic UART service, decodes the 80-byte binary frame (sync, seq, timestamp, validity mask, six sensors, XOR checksum) streamed by
`08-ble-wireless-dashboard/08_ble_dashboard.ino`, runs Madgwick fusion
per-sensor client-side in JS, and renders a live Three.js 3D hand plus raw
accel/gyro trace canvases and a 20-second gyro-bias calibration per sensor.
Also has Record / Export CSV, a Noise Check (GO/NO-GO on a recorded buffer),
and Batch Capture (labelled static-pose samples, hand-relative quaternions,
A-Z coverage grid, crash-safe via localStorage). The look is monochrome
(see DECISIONS.md, 2026-10-06). `verify_*.mjs` in this folder test its pure logic.
Flags a sensor "bad" and freezes it in the 3D view if its calibrated accel
magnitude, gyro bias, or gyro noise falls outside a healthy-at-rest range,
so a broken finger sensor can't make the whole hand look broken.
Two Display controls wait on a hardware check. **Curl sign** picks how pitch
becomes the curl %: `|pitch|` (the old reading), `+pitch = curl` or
`-pitch = curl`. The signed modes read 0 for bending the other way. To choose,
curl one finger slowly and keep the mode where its % rises. **Model hand**
switches the 3D rig between the original right-hand model (thumb at +X) and a
left-hand model mirrored to match the glove. To choose, swing the thumb away
from the index and keep the model where it moves away too. Both are display
only and saved in localStorage. Record, Export CSV, Noise Check and Batch
Capture produce the same numbers whatever they are set to.
Self-healing (2026-10-31, not yet tried on the glove): per sensor it detects
stillness, tracks gyro bias slowly while still, raises the Madgwick beta in
proportion to the tilt error to snap back, and re-zeroes automatically when the
hand lies flat in the calibration pose.
Calibrate with the hand in the air, palm down, fingers straight and together, elbow on the table: hold still. Palm down keeps the mount-tilt read and heading alignment working (`refHeading()` returns null with fingers up). Lifting the hand off the table stops the table pressing on the back of the hand. The header **HEALTH** cell shows `OK`,
`re-zero`, `slow link` (under 40 Hz) or `zero? <fingers>` for sensors that
clipped or dropped frames since their last zero. Batch Capture rejects a rep on a slow
link, a clip or a hand dropout. A finger dropout is saved and flagged (`meta.dropped`). The drawn hand is eased (40 ms) for smoothness. None of this
changes the raw CSV or the batch CSV format. It expects v5 firmware (gyro
±2000 °/s); v4 gyro reads 4x too large here.
Live accel-offset learning: the same sphere fit as `fit_accel_offsets.py`, run
in the browser. While a sensor is quiet (steady gyro, accel not creeping) for
0.5 s, one raw accel sample every 0.25 s feeds running least-squares sums (no
samples stored). It refits every 10 samples after 60 and only trusts the result
if the samples cover enough directions and the fit is a clean sphere (radius
within 0.05 of 1 g, rms under 0.03 g). A trusted offset is applied and saved in
localStorage (`gestura_acc_offset_v1`); the built-in constants are the defaults.
It needs about 15 s of still time over different hand orientations. Tested on
synthetic frames only (unverified on the glove). It is frozen while a batch
runs or reps wait for export, so one file has one offset set. Batch Capture reps also need
every sensor's tilt error under 2 deg. Space waits up to 2.5 s for a still window, a
refused rep says why, Backspace removes the last one.
- Dependency: none (vanilla JS + Three.js from CDN).
- Frame format and the clone-IMU init bug this uncovered are documented in
  `08-ble-wireless-dashboard/README.md`.

---

### `check_dataset.py`  *(Phase 8)*
Quality gate for the dashboard's **Export batch CSV** files. Run it on every
export before it goes into training. It fails on anything that makes a row
unusable: a pre-2026-10-06 export (quaternions not hand-relative), NaN, a
non-unit or unpinned (`qw < 0`) quaternion, a sensor not reading ~1 g after its
accel offsets are subtracted (zeros = dropped, tested on the raw value first), a sensor whose raw values repeat exactly between reps (frozen
register), or the same rows saved twice. Then it prints reps per letter per
session against the target (30 reps over 3 sessions). It reads the session
number from the renamed file name (`handrig_batch_<letter>_<session#>_<ts>.csv`).
Warnings that never fail the run: a rep whose 3 nearest reps of the session all carry another
label, fingers that dropped out, and a pause of over 45 min inside one session id.
Exit code 0 = pass, 1 = problems (`--strict` also fails on short coverage).
The offsets come from the file's `# meta` line (see `batch_io.py`). A file without
one gets the built-in offsets (only the pinky has one) and a warning. A meta schema
newer than 1 fails.
- Dependency: `numpy`. Shares the file loader `batch_io.py`.
```bash
python check_dataset.py path/to/exports/
```
`verify_check_dataset.py` plants each of those faults in synthetic data and
checks the gate catches every one, plus the offset, meta and session cases.

### `after_session.py`  *(Phase 8 and 9)*
The one command after a data session: checks all files under `ml/dataset/`, compares the
feature sets with logistic regression (leave-one-session-out, from two sessions on), writes
`ml/out/confusion.png` and the model `ml/out/letter_model.json`.
- Dependency: `numpy`, `matplotlib`.

### Live letter model in the dashboard  *(Phase 9)*
Advanced > Letter model loads that JSON and shows the letter on the stage. It uses the same
0.6 s window as a batch rep. No letter while the hand moves (gyro std over 8 deg/s), and a
dot when the model is unsure. `verify_letter_model.mjs` checks that JS and Python give the
same probabilities for all feature sets.

### Whole-session tests
`verify_session_browser.py` plays a complete `FIVE` session in headless Chrome with a fake
Bluetooth glove that sends recorded frames. `verify_mount_turn.mjs` checks that the hand-turn
check sees the recorded turns and nothing else.

### `replay_batch_capture.mjs`  *(Phase 8)*
Turns a guided-calibration export (`10-touch-detection/calibration_*.json`) into a batch
CSV through the page's own capture code, so the data path can be tested on real glove
frames. Reps of one hold are near copies: only compare across exports.
```bash
node replay_batch_capture.mjs ../10-touch-detection/calibration_2026-12-16_run2.json 3 <out folder>
```
`verify_batch_capture_real.mjs` runs it on all three exports and checks the result.

### `make_synthetic_batch.py`  *(Phase 8, testing only)*
Writes fake batch CSVs in the exact export format (10 rough fingerspelling
shapes, a random hand tilt per rep, a per-session yaw error on each finger's
quaternion) so the data tools can be built before real data exists. Every
file is marked `# SYNTHETIC` and `check_dataset.py` warns about it. Never mix
these into the real dataset.
```bash
python make_synthetic_batch.py --out synth/ --sessions 3 --reps 30
```

### `pose_labels.py` and `train_touch.py`  *(Phase 8, touch detection)*
`pose_labels.py` is the one table from pose name to touch set (14 poses, pairs
TI TM TR TP). `train_touch.py` fits one logistic regression per pair on the 15
`dir` numbers of `POSES` exports, evaluates leave-one-session-out, prints
`GATE PASS` or `GATE FAIL` (recall >= 90 %, near-miss false alarms <= 10 %) and
writes a JSON model the dashboard can load. Synthetic results are not glove
results. Plan and guided calibration: `10-touch-detection/`.
- Dependency: `numpy`.
```bash
python train_touch.py path/to/exports/ --out touch_model.json
```
Checks: `python verify_touch_model.py` (end to end, including gate pass and
fail cases), `node verify_touch_js.mjs` (dashboard maths matches Python),
`node verify_guided_touch.mjs` (guided calibration stages and templates), `node verify_hand_fit.mjs` (kinematics, finger roll, thumb warp and contact correction; the old hand fit was removed), `node verify_real_calibration.mjs` (replays the real export `10-touch-detection/calibration_2026-11-07.json`: held-out detection, tip gaps, and the real page fed the real holds). `node verify_blackbox.mjs` (runs the page's real export code on simulated 17-stage runs, clean and broken, through the Python report). `analyze_touch_calibration.py` reads the version 3 black box export (and still the version 1 file); it flags frozen sensors and pinned gyro axes, and each section runs on its own so a damaged file still prints a partial report.

### `train_baseline.py`  *(Phase 9 prep)*
A k-nearest-neighbours baseline to compare Edge Impulse against. Compares three
feature sets built from the hand-relative quaternions: `quat` (raw, 20 numbers),
`dir` (the direction each finger points in the hand's frame, 15) and `curl`
(only the palm-ward component of that direction, 5, which yaw drift can't
touch). Reports accuracy on a random 80/20 split and with leave-one-session-out,
plus a confusion matrix and the most confused letter pairs. Leave-one-session-out
is the number to trust: the random split mixes reps from the same sitting.
- Dependency: `numpy`.
```bash
python train_baseline.py path/to/exports/
```
On synthetic data (illustration of the method only, NOT a glove result) the
pattern is: random split says 100 % at any yaw error; leave-one-session-out drops
from 100 % to ~87 % for `quat` as the per-session yaw error grows from 0 to 25°;
`curl` holds ~90 % regardless but can never separate U from V.

### `analyze_drift.py`  *(Phase 5)*
Roll/pitch/yaw drift in deg/min per sensor from a still fused capture
(`millis,sensor_id,qw,qx,qy,qz,roll,pitch,yaw`). Fits a line through each
unwrapped angle (skipping the first 2 s of filter snap-in) and reports the
slope. `--compare` prints two captures side by side, for the Phase 5 closing
test: one still run with `SUBTRACT_GYRO_BIAS 0`, one with `1`, same session.
- Dependency: `numpy`.
```bash
python analyze_drift.py bias_off.csv --compare bias_on.csv
```

### `analyze_motion_test.py`  *(Phase 8)*
Checks a dashboard raw CSV from a motion test (`09-firmware-hardening/motion-tests/`):
frame rate, dropped frames, clipped gyro samples (`--clip`, default 2000 °/s),
|a|, and the return error between the start hold and the end hold.
- Dependency: `numpy`.
```bash
python analyze_motion_test.py path/to/test.csv
```

### `fit_accel_offsets.py`  *(Phase 8)*
Sphere fit over quasi-static samples to find each sensor's accel zero-g offset
and radius. Used to get the pinky `ACC_OFFSET` in the dashboard.
- Dependency: `numpy`.
```bash
python fit_accel_offsets.py path/to/test.csv
```

### `selftest_replay_lib.mjs` and `verify_selftest_replay.mjs`  *(Phase 8, touch detection)*
`selftest_replay_lib.mjs` replays the raw frames of a dashboard export (version 3)
through the page's real code, so the offline numbers are the numbers the page shows.
`verify_selftest_replay.mjs` uses it on the 2026-11-07 v3 session
(`10-touch-detection/calibration_2026-11-07_v3.json`). It checks the guided holds and the
drawn thumb gaps during the self-test touches. Optional first argument: path to the
dashboard page (default `tools/handrig_dashboard.html`).
- Dependency: Node.
```bash
node verify_selftest_replay.mjs [path/to/handrig_dashboard.html]
```

### `verify_batch_recal.mjs`  *(Phase 8, Batch Capture)*
Replays the same 2026-11-07 v3 session and runs a 5 s recal while the hand holds a fist.
Checks that the between-rep recal refreshes gyro bias only: the index `q_rel` stays within 1 degree
of a run with no recal, every `qRef` is unchanged, the bias changes by less than 3 deg/s. A control
run with a full calibration instead must move the pose by more than 20 degrees, so the test can see the bug.
```bash
node verify_batch_recal.mjs [path/to/handrig_dashboard.html]
```

### `verify_batch_rezero.mjs`  *(Phase 8, Batch Capture)*
Replays the same v3 session through the flat-check window with Batch Capture on and checks that the
auto re-zero leaves every `qRef` unchanged (under 0.01 degrees). With Batch Capture off the same frames
must move `qRef`, so the test can see the bug. In the recorded session the hand and thumb sit outside
the re-zero pose window, so the test re-anchors the calibration "up" once all sensors are still.
```bash
node verify_batch_rezero.mjs [path/to/handrig_dashboard.html]
```

### `verify_bias_tilt.mjs`  *(Phase 8, calibration)*
Feeds one finger synthetic frames through the real `parseFrame`: calibration, 5 s still, then a 1 deg/s
tilt for 30 s with matching gyro and accel. The background bias tracker must not move the bias by
0.1 deg/s or more. A control with a perfectly still finger and a 0.5 deg/s gyro offset must move it by
more than 0.2, so the test also shows the tracker still works.
```bash
node verify_bias_tilt.mjs [path/to/handrig_dashboard.html]
```

## Dropped from the original plan

The first plan had three more Python scripts. The dashboard covers all of them, so they were never built:
- `plot_raw.py` (live serial plotter): replaced by the dashboard's live traces.
- `skeleton_viz.py` (3D hand from relative quaternions): replaced by the dashboard's 3D hand.
- `capture_data.py` (labelled capture): replaced by Batch Capture plus `check_dataset.py`.

---

## Serial data contract

Stable formats — do not change without updating the relevant parser in the same commit.

**Raw (Phases 1–4):**
```
millis,sensor_id,ax,ay,az,gx,gy,gz
```

**Fused (Phase 5):**
```
millis,sensor_id,qw,qx,qy,qz,roll_deg,pitch_deg,yaw_deg[,ax,ay,az,gx,gy,gz]
```

**BLE (Phase 7.5+):** 80-byte binary frames, documented in
`08-ble-wireless-dashboard/README.md`. The dashboard's CSV export records the
raw sensor frame; Batch Capture exports hand-relative quaternions.

`sensor_id`: 0 = hand (onboard XIAO), 1–5 = fingers (mux channels 0–4 = thumb–pinky).

---

## Run all checks

```bash
python tools/run_all_checks.py
```
One PASS/FAIL line per check, exit code 1 if any fails. It covers: the three
dashboard copies match (md5), every `verify_*.mjs` and `verify_*.py` passes,
`make_synthetic_batch.py` output passes `check_dataset.py`, no dead relative
links in tracked `.md` files, and `Data/` mirrors every tracked csv, json,
sketch, image and html file from the numbered stage folders. Standard library
only. Run it before every commit.

---

## Setup

```bash
cd tools
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

`requirements.txt` is pinned. Update it in the same commit as any script that
adds a dependency. Tested with Python 3.12 (numpy 2.5.4, matplotlib 3.11.2).

Tests: `python verify_check_dataset.py`, and `node verify_*.mjs` for the
dashboard logic.
`verify_thumb_rig.mjs` checks that the thumb stays out of the palm box and that
the flex axis reads the right sign.

### `analyze_posture.py`  *(calibration posture test, S03)*

Judges the table-vs-air posture test. Point it at the folder with the dashboard raw CSVs (`T1_table.csv`, `T2_air.csv`, and so on). Files are matched by name prefix (T1, T2, A1, M1, R1 ...).

```bash
python analyze_posture.py <folder> [--offsets file.json]
python analyze_posture.py --selftest
```

Per file it drops the first 10 s (5 s if the file is 30 s or shorter), subtracts the accel offsets, and warns if a sensor's gyro std is above 3 deg/s. Per pair (T1->T2, T2->T3, T1->T3, T4->T5, T5->T6, T4->T6, A1->A2, M1->M3, T1->R1, T1->A1) it prints the tilt change theta per sensor and `shift = theta_hand - median(theta of index, middle, ring, pinky)`. Shift 0 means the hand IMU moved with the fingers. A large shift means it moved against them. A turn about the gravity axis is invisible. The selftest builds synthetic files with a different mount rotation per sensor and expects shift 12.0 and 0.0 (within 0.2).

### `train_classifier.py`  *(classifier ladder rungs 2 and 3, S07)*

Trains multinomial logistic regression or a 32-unit ReLU MLP in plain numpy and compares them with the kNN from `train_baseline.py` using leave-one-session-out (LOSO). Standardising uses the training fold only. A prediction is accepted only if the top probability is at least `--tau` (default 0.8) and leads the runner-up by 0.2. Rejected reps count as wrong.

```bash
python train_classifier.py ml/dataset/ --features quat --model logreg
python train_classifier.py ml/dataset/ --model mlp --export ml/model_quat_mlp --fixture ml/fixture.json
python train_classifier.py --selftest
```

Prints LOSO accuracy, per-class recall and precision and a tau sweep. `--export PREFIX` writes `PREFIX.json` (schema 1, weights one row per class) and `PREFIX.h` (`static const float` arrays, same numbers) and checks the reloaded JSON gives the same predictions. `--fixture` writes 50 rows of features and probabilities for JS or C++ checks. Not done yet: confusion PNG, transition rejection against raw windows. Synthetic input is flagged, and accuracies on it say nothing about the glove.

The selftest builds 5 synthetic sessions, checks logreg LOSO is within 3 points of kNN on `quat`, reloads both exported JSON models and compares predictions, and syntax-checks the C headers with `g++` (or the ARM `g++` from the Arduino core if there is no `g++`). With `quat` the margin depends on the seed, because the heading drift differs per session. The selftest pins seed 0.

### `train_baseline.py`: gravity feature sets, session key, drift timing  *(Phase 8, S06)*

Feature sets now also include gravity-only ones (spec S06): `G18` (each sensor's
"up" vector after accel offset and remap, 18 numbers), `G18z` (the same with each
sensor's tilt at calibration, `calUp` in the meta line, rotated away), `P5` (curl of
each finger relative to the hand, in degrees, from the two up vectors), `R5` (the
same about the finger axis, joined as `P5+R5`), plus `G18z+P5`, `G18z+T3` (thumb
direction from the quaternion) and `dir+Ghand`. Gravity sets cannot drift in heading.
`features()` takes a loaded batch file (it needs raw accel and meta); the old call
`features(quat, "dir")` still works for the quaternion sets. `P5` sign is the named
constant `CURL_SIGN` (+1 = toward the palm in the model frame); the curl sign on the
glove is still an open item, so this is a convention, not a measurement.

Sessions are split by `meta.session.id` when a file has it, else by the session in
the file name (`handrig_batch_<letter or SET>_<NN>_<ts>.csv`). The printout adds
per-letter recall. `--report-drift` bins leave-one-session-out accuracy by minutes
since the last calibration or Zero press (`meta.zeros` against each row's `t_ms`).
```bash
python train_baseline.py path/to/exports/ --report-drift
python verify_features.py      # flat hand, 30 deg curl, 20 deg hand roll, tilted calUp
```

### `analyze_touch_poses.py`  *(Phase 8, touch-pose test, S05 7.3)*

Scores two touch detectors on the TOUCHTEST files (one per attitude: 01 palm
forward, 02 palm down, 03 palm toward the face). Design A: nearest class centroid on
`dir`, accepted only if the nearest is < 0.7 x the second nearest. Design C:
multinomial logistic regression on `G18z`, rejected below probability 0.6. Near misses
count as touches (L7) and are also reported on their own. Prints touch recall,
wrong-pair rate, false accepts on REST and FREE and near-miss acceptance for
leave-one-attitude-out and leave-one-rep-out, then the S05 7.4 decision.
```bash
python make_synthetic_batch.py --poses touchtest --out synth_touch/   # testing only
python analyze_touch_poses.py synth_touch/
```
`--poses` with no value still writes the older thumb-pair `POSES` files for
`train_touch.py`. Synthetic results are not glove results.
