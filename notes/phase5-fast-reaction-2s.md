# Core controller: the 2 s reaction as a variant

Status: 12 Dec 2026. The variant uses the same code as the normal controller (git 5abf378), only three settings change. The default stays 3 s (proposal, section 5).

Abbreviations: DL = downlink, N9 = link between two user plane functions, PSA = PDU session anchor (core exit), RAN = radio access network, rt = real-time factor of the RFsim hub, SNR = signal-to-noise ratio, UE = user equipment, UL = uplink.

Names: UE1 = video-like upload (5QI 4, "cam" in the code). UE2 = one small packet every 10 ms, deadline 10 ms (5QI 82, "rob" in the code). Rules: C1 = UE2 is late, C2 = the exit of UE1 is full, C3 = exit broken, C4 = return to PSA-A. "2 s" is a reaction time here. It is not the RAN scenario S2.

## 1. Result

1. With core problems only, the 2 s variant makes the same moves in the same order as the 3 s setting, 1 s earlier. There were no additional moves in 12 valid runs.
2. The gain is small: the share of time in which both UEs are good rises by 0 to 3 points, depending on the timeline.
3. With a weak radio uplink, the variant is worse: UE2 changes the exit without a core problem in 3 of 5 valid replay runs, with 3 s in 1 of 5.
4. Thus 3 s stays the default until the controller can tell a radio problem from a core problem.

## 2. Settings

| Setting (`Core/ctrl/config.py`, `_NUM`) | 3 s (default) | 2 s variant | Meaning |
|---|---|---|---|
| `E2E_C1_WINDOWS` | 3 | 2 | UE2 must be late in this number of 1 s checks in a row |
| `E2E_C2_WIN_S` | 3 | 2 | C2 counts the packets of the last 3 s or 2 s |
| `E2E_C2_WINDOWS` | 2 | 1 | number of checks in a row in which C2 must see a full exit |

C3, C4, the hold time and the blocks do not change.

```bash
sudo -v && (sudo setsid nohup env MODES=ctrl-min RUNS=3 CAM_RATE=4M RATE_B_MBIT=6 \
  E2E_C1_WINDOWS=2 E2E_C2_WIN_S=2 E2E_C2_WINDOWS=1 Core/exp/core-run.sh c2-mixed \
  > /tmp/core-run.log 2>&1 < /dev/null &)
```

**Change all three settings together.** When UE1 fills PSA-A, UE2 is late too, because both share the exit. UE1 must move first. With only `E2E_C1_WINDOWS=2`, C1 is faster than C2, and the wrong UE moves. Replay of 14 recorded runs: in all 10 runs with a full PSA-A, UE2 moved first, and returned 4 s later. With all three settings, the order was correct in all 14 runs.

**The variant has the same mode name.** The runs are labelled `ctrl-min` in `results/core-exp/summary.csv`. The only difference is the line `c1_windows` in the header of `decisions.csv` (3 or 2). Do not average the two groups.

## 3. Behaviour with core problems (lab runs)

Batch of 12 Dec, 4 timelines, 3 valid runs each with 2 s, rt 0.985 or more. The 3 s values are from 9 to 12 Dec.

Time from the event to the decision (12 Dec; `c1-mild` with 3 s: 10 Dec):

| Event | Rule | 3 s | 2 s |
|---|---|---|---|
| PSA-A gets full | C2, UE1 to PSA-B | 3.1 s | 2.1 s |
| PSA-A gets slow (N9 +5 or +10 ms) | C1, UE2 to PSA-B | 3.0 to 3.1 s | 2.0 to 2.1 s |
| UE1 sends more and fills PSA-B | C2, UE1 to PSA-A | 2.1 s | 1.1 s |
| PSA-A is good again (N9 delay off) | C4, UE2 to PSA-A | 10 to 12 s, once 21 s | 11 to 14 s |

C4 has no changed setting. Its differences are normal variation between runs.

Effect on the traffic (3 s / 2 s):

| Timeline | Both UEs good, % of time | UE1 loss in the core, % | UE2 DL within 10 ms, % |
|---|---|---|---|
| `c2-mixed` | 92.8 to 93.5 / 95.7 | 1.1 / 0.5 | 96.9 to 97.5 / 97.8 to 97.9 |
| `c2-protect` | 93.9 / 95.3 to 95.9 | 1.0 / 0.5 | 97.0 to 97.2 / 97.9 to 98.0 |
| `c2-central-full` | 97.6 / 98.2 | 0.6 / 0.4 | 99.2 to 99.3 / 99.3 to 99.4 |
| `c1-mild` | 98.3 to 99.2 / 98.3 to 99.2 | 0 / 0 | 99.3 to 99.4 / 99.3 to 99.5 |

The UL share of UE2 is not in the table. It changes by some points from run to run because of the radio (86 % to 94 %), more than the effect of 1 s.

False alarms with a good radio: an offline check of the runs without a controller (51 min for C1, 58 min for C2) gave no false trigger with the 2 s settings.

## 4. Behaviour with radio problems (offline replay)

Method: rule C1 was calculated on recorded RAN runs of 6 Dec. The core path was constant, so each exit move is wrong. These are not lab runs of the core controller. A wrong move is counted once per run (the first one).

| RAN runs, RAN controller on | Wrong moves with 3 s | Wrong moves with 2 s |
|---|---|---|
| S4b, UL of UE2 gets weak, valid runs | 1 of 5 | 3 of 5 |
| S4b, with the 2 runs that have rt 0.978 and 0.979 | 2 of 7 | 4 of 7 |
| S1, UEs walk to the other cell | 1 of 5 | 2 of 5 |
| S2, UE1 at the cell border | 0 of 6 | 0 of 6 |

Two different causes:

1. **S1: after the handover.** The handover stops the traffic for a moment. UE2 is late, and C1 triggers 1 to 3 s after the handover request. It helps to clear the count of C1 after each handover.
2. **S4b: before the handover.** The weak uplink also delays the DL packets of UE2. C1 triggers 1 to 4 s before the handover request in the valid runs. It does not help to clear the count after the handover, because the wrong move is already done. In both wrong moves with 3 s, the cause was the minimum DL delay (reference + 1 ms), not the 10 ms deadline.

A faster rule makes cause 2 worse: C1 then decides more often before the RAN controller, which needs 2 checks with a UL SNR below its limit.

Without a handover (S4b, modes `none`, `set1`, `set5`), both settings give a wrong move in all 14 runs. Only 2 of these 14 runs have rt 0.98 or more, so this result is indicative only. There the radio stays bad, so a longer reaction time does not help.

## 5. Proposal

1. Core controller alone: 3 s stays the default. Report 2 s as a variant in the thesis.
2. Joint controller: start with 3 s.
3. Try 2 s again when the controller measures the delay of the core without the radio (pilot P3 in `notes/phase6-joint-controller.md`). Hypothesis: if UE2 may leave an exit only when the core delay is high, the wrong moves of section 4 stop with both settings. Check: joint test 2 with 3 s and with 2 s.

## 6. Limits

- Four timelines in the lab. The edge cases (`e-long`, `e-both-full`, `e-bursty`, `e-trial-fail`) were only replayed with 2 s. `e-ue2-into-full-b` and the fault timelines were not checked with 2 s.
- A replay keeps the recorded traffic. It cannot show the effect of a different move on the traffic.
- The radio results are from few runs (5 valid S4b runs), so the numbers show a direction and not an exact rate.
- C2 needs at least 100 packets in its window (`E2E_C2_MIN_PKTS`). With 2 s, UE1 must send about 0.5 Mbit/s before C2 can act, with 3 s about 0.3 Mbit/s (calculated from about 1200 bytes per packet).
- The scripts for the replay on the RAN runs and for the false-alarm check are in `tools/analysis/` (`c1_on_ran.py`, `fast.py`, `c2fast.py`).
