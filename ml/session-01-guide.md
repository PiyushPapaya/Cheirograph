# Session 01 guide: flash v6, verify the glove, first letter data

One sitting, about 2 h. It closes the hardware checks that block data collection and records the first real Phase 8 session (`STARTER`, session 01). Written 2026-12-16. Sources: [11 README](../11-firmware-watchdog/README.md) (F tests), [motion tests](../09-firmware-hardening/motion-tests/README.md) (T tests), S05 data protocol.

**Not in this session, on purpose:**
- The touch test (`TOUCHTEST`). Only the `CMD` set (SPACE, BKSP) depends on it, and `STARTER` doesn't.
- The posture test (S03). Calibration in the air is already the agreed procedure (L6).
- F4 and F7, which need leads unplugged or jumpered on the glove. They come in a later session.

## Files go here

| What | Folder | Name |
|---|---|---|
| Serial log | `11-firmware-watchdog/logs/` | `serial_v6_2026-12-16.txt` |
| Check recordings (CSV) | `09-firmware-hardening/motion-tests/v6-check_2026-12-16/` | `T0_still_v6_2026-12-16.csv` and so on |
| Screen and phone videos | same folder | `<ID>_<movement>_v6_2026-12-16_screen.mp4` / `_hand.mp4` |
| Batch export | `ml/dataset/raw/` | the automatic name, `handrig_batch_STARTER_01_<ts>.csv` |
| Raw stream of the batch | `ml/dataset/raw/` | `handrig_raw_STARTER_01.csv` |
| Glove photo | `ml/dataset/raw/` | `session01_glove.jpg` |

## 0. Before (5 min)

1. Charge the battery. Take a photo of the glove from the top.
2. Open `tools/handrig_dashboard.html` in Chrome and press Ctrl+F5.
3. Close the Arduino IDE's Serial Monitor. It holds the COM port, and then the upload fails with "Access is denied".

## 1. F1b: v5 banner (2 min, glove still on v5)

1. Dashboard: Connect, pick the glove (`HandRig-6IMU-v5`).
2. Pass: the banner says `firmware v5 detected, flash v6`. The black box has one `firmware scale` event.
3. Disconnect.

## 2. Flash v6 (5 min)

1. Rollback binaries: `09-firmware-hardening/binaries/09_firmware_hardening.ino.zip` (v5) and `11-firmware-watchdog/binaries/11_firmware_watchdog.ino.zip` (v6). Built 2026-12-16 from the committed sources with the same toolchain.
2. Upload v6: `arduino-cli upload -p <port> --fqbn Seeeduino:nrf52:xiaonRF52840Sense --input-dir 11-firmware-watchdog/binaries 11-firmware-watchdog/11_firmware_watchdog`. No COM port: double-tap RESET.
3. Start the serial log at 115200 and leave it running.

## 3. F1: boot check (5 min)

Read from the serial log:
- [ ] `reset reason=` printed
- [ ] 6/6 `OK`
- [ ] every `# t=` gap under 1.5 s
- [ ] `offs=` printed for the pinky
- [ ] Dashboard: picker shows `HandRig-6IMU-v6`, the hand moves
- [ ] 2 min streaming, no second `# reset reason=` line
- [ ] Power-on check: unplug USB and the battery for 10 s, plug in again. `gpregret2=0x0`

If it ends in a reset loop: the rollback in the [11 README](../11-firmware-watchdog/README.md#rollback-if-it-ends-in-a-reset-loop).

## 4. Glove on, warm-up, calibrate (10 min)

1. Glove on, powered, 5 min warm-up. Don't calibrate before that.
2. Pose: elbow on the table, forearm about 30° up, hand in the air, palm down, fingers straight and together, thumb next to the index.
3. Calibrate (20 s), don't move. Then do the 2 s tilt and roll the dashboard asks for.
4. Noise Check until it says GO.

## 5. Quick verification (20 min)

Same steps for each test:
1. Start the screen recording and the phone video.
2. Press Record.
3. Press Calibrate and hold the pose from step 4.2.
4. Clap once.
5. Hold 5 s still, do the movement, hold 5 s still.
6. Stop, then Export CSV with the name from the table.

| ID | Movement | What to look at |
|---|---|---|
| T0 | 60 s still | Fingers don't creep |
| T1 | Slow fist and back (2 s each way), 3× | Fingers return to flat |
| T2 | Fast fist (snap), 3× | Fingers return to flat. This was the clipping test |
| T5 | Fingers straight, rotate the whole hand: roll, pitch, turn, 2× each | Fingers stay still relative to the hand |

Live checks, nothing recorded:
- [ ] Curl sign: curl the index and write down the sign of its curl value: ______
- [ ] Finger bends: ring shape (thumb to middle) vs straight finger. Does the 3D middle finger bend at the knuckle?
- [ ] Thumb: thumb across the palm and back. Does the 3D thumb follow?
- [ ] Pinky: |a| near 1 g on the HEALTH readout

README clip: during T1 or T5, film 20 to 30 s of the glove and the 3D hand side by side.

## 6. First data session: STARTER, session 01 (30 to 40 min)

Keep the serial log running. It doubles as the F6 soak (`hz`, `skipped=`, `tx_fail=`).

1. If more than 10 min passed since step 4: calibrate again and run Noise Check until GO.
2. Press Record and keep it running for the whole batch.
3. Batch Capture: set `STARTER`, session `01`, prompt mode on.
4. For each prompt:
   1. Form the letter in the posture shown.
   2. Hold still about 1 s and press Space.
   3. Wait for the 5 s bias refresh (hand still, any pose).
   4. Release the hand fully.

   There are 10 classes (A B C D I L V W Y REST) and 10 rounds, so 100 reps.
5. If a rep is refused ("clipped or dropped"), do a full calibration and Noise Check, then go on.
6. At the end: Export batch, stop Record, and save the raw CSV as `handrig_raw_STARTER_01.csv`.

Postures by round: 1 to 4 neutral (forearm about 45° up, palm forward), 5 and 6 wrist flexed about 20°, 7 and 8 forearm turned about 30° toward the face, 9 hand at face height, 10 hand at chest height.

## 7. Optional, after the data is safe: fault tests (15 min)

Use a jumper wire to GND only. Never short to 3V3.
- F2: D4 (SDA) to GND for 1 s. Fingers drop and come back within 3 s, no reboot.
- F3: D5 (SCL) to GND for 3 s. Reboot within about 2 s, `reset reason=0x2`, dashboard shows the watchdog notice once.
- F5: upload v6 again, then double-tap RESET while it runs. Does the UF2 drive stay up for 30 s?

## 8. Session 02, the same day (optional)

S05 allows a second session on the same day if the glove is taken off and put back on and at least 1 h passes. Repeat steps 4 and 6 with session `02`. Two sessions are the minimum for a leave-one-session-out accuracy number.

## After

```
python tools/check_dataset.py ml/dataset/raw/
python tools/analyze_motion_test.py 09-firmware-hardening/motion-tests/v6-check_2026-12-16/T1_slow-fist_v6_2026-12-16.csv
python tools/train_baseline.py ml/dataset/raw/        # needs 2 sessions for the LOSO number
```
