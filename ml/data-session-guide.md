# Data session guide (FIVE set)

One data session is about 25 min: calibrate, check the noise, capture 50 reps, export. Everything happens on the dashboard's main view. Nothing under Advanced is needed. Written 2026-12-16, updated 2026-12-30. It replaces the data part of [session-01-guide.md](session-01-guide.md), which is kept for the record.

Glove on the left hand, mouse and keyboard with the right hand.

## Before

- Glove powered over USB (v6 firmware), Chrome or Edge on the desktop.
- Open `tools/handrig_dashboard.html`.

## Steps

1. **Connect.** The status line should show about 50 Hz and lost near 0 %.
2. **Calibrate.** Elbow on the table, hand in the air, palm down, fingers straight and together. Press Calibrate and hold still for 20 s. Then tilt and roll the whole hand, fingers straight, until HEALTH goes from `turn hand 40%` to `OK` (2 to 10 s, faster turns count sooner).
3. **Noise check.** Same pose, hand still. Press Record, wait 60 s, press Stop, then press Check noise. Capture needs a GO. On NO-GO, calibrate again and repeat.
4. **Capture.** Check the set (`FIVE`) and the session number. Press Start batch. It calibrates once more: same pose as in step 2, palm down, hold still for 20 s. Then for each prompt:
   1. Form the letter shown, in the posture shown.
   2. Hold it still and press Space. The dashboard waits up to 2.5 s for a still moment and shows SAVED.
   3. Keep the hand still for 5 s (bias refresh, any pose).
   4. Relax the hand.

   5 letters x 10 rounds = 50 reps. After the last one the batch stops by itself.

   - **Wrong letter or sloppy pose:** press Backspace. The rep is removed and the prompt comes back.
   - **Rep refused:** the reason is on the screen. "Hold still (PINKY)" means press Space again. "Lost track" means Esc, then Start batch (20 s calibration). The prompt goes on where it was.
   - **HEALTH shows `zero? ring`:** a finger lead dropped out for a moment. Keep going, those reps are saved and marked in the file.
   - **Page closed or crashed:** open it again, the reps and the prompt position are still there. Connect, Calibrate and Noise check, then Start batch.
5. **Export.** Press Export batch CSV and move the file to `ml/dataset/raw/`. The name is set by the dashboard: `handrig_batch_FIVE_<nn>_<ts>.csv`.
6. **Next session.** Press Start new session (click twice). It clears the reps and sets the next session number. If you forget it, the dashboard moves the number on by itself once the last export is more than 45 min old. The next session needs the glove taken off and put back on, and at least 1 h in between.

## The five letters (left hand, static)

| Letter | Shape |
|---|---|
| A | Fist, thumb resting against the side of the index |
| B | Flat hand, four fingers straight and together, thumb folded across the palm |
| L | Index straight up, thumb straight out to the side, other fingers curled |
| V | Index and middle straight and spread, thumb holds ring and pinky down |
| Y | Thumb and pinky straight out, the other three curled |

## Postures by round

| Rounds | Code | Posture |
|---|---|---|
| 1 to 4 | N | Neutral: forearm about 45 deg up, palm forward |
| 5, 6 | F | Wrist flexed about 20 deg |
| 7, 8 | P | Forearm turned about 30 deg toward the face |
| 9 | H | Hand at face height |
| 10 | L | Hand at chest height |

## After (done on the computer)

```
python tools/after_session.py
```

It checks every file, compares the feature sets, writes `ml/out/confusion.png` and trains `ml/out/letter_model.json`. With one session there is no honest score yet, only a model.

To see it live: dashboard, Advanced, Letter model, pick `ml/out/letter_model.json`. Calibrate, turn the hand, then hold a letter. A dot means moving or not sure. It is hidden while a batch runs, so the guess can't influence how you hold the pose.

Look at the warnings of the check right after the session, while you still remember it. "rep V#4 looks like L" means the wrong shape was probably held.

Don't fix the feature set in advance. On the replayed guided holds `quat` and `G18` beat `G18z` (100 % and 100 % vs 89 %), but that was one hand attitude. The letters with their five postures decide.
