# Phase 7: ML for the joint controller (plan)

Status: 17 Dec 2026. Steps 1 to 4 are done. Results in section 11: the forecast is good offline, but the ML advice gives no measurable gain in the lab. Branch `ml-controller` (from `joint-controller`, commit `ce278ed`). Code: `ML/` (`ML/README.md`), mode `joint-ml` of `Joint/exp/joint-run.sh`.

Status of 15 Dec: plan only (sections 1 to 10).

Abbreviations: BSR = buffer status report, CPU = central processing unit, DU = distributed unit, F1 score = harmonic mean of precision and recall, HARQ = hybrid automatic repeat request, KPI = key performance indicator, LSTM = long short-term memory (a recurrent neural network), MAC = medium access control, ML = machine learning, PSA = PDU session anchor, RL = reinforcement learning, RLC = radio link control, rt = real-time factor of the RFsim hub, SNR = signal-to-noise ratio, UE = user equipment, UL = uplink.

Names: as in the phase 6 note. UE1 = upload, UE2 = small packets with a deadline of 10 ms. "PSA change" = a UE flow moves to the other PSA.

## 1. Goal

1. The rule-based controller `joint-new` (phase 6) stays the base. It keeps all safety checks (for example `E2E_TARGET_CHECK`).
2. An ML model gives advice to the controller. The advice can make a move earlier. It does not replace the rules. (Proposal, decision 1 in section 9.)
3. We measure if the advice is better than `joint-new` alone. A result "no gain" is also a valid result for the thesis.

### 1.1 How the model is used (plain example)

The model is a short forecast. Each second it answers two questions for each UE:

1. Is this UE bad in the next 1 to 3 s?
2. If yes, is the cause the radio or the core?

The rules still make the moves. The forecast only lets a rule move earlier, or tells the rules which side to repair first. The rules still select the target (the DU or the PSA).

**Why a forecast helps.** The rules wait until they are sure. For example, a handover because of degradation needs the condition in 2 windows in a row (`DEG_WINDOWS_DEFAULT 2`, `Controller/xapp/e2e_ctrl/config.h`, copied in `Joint/ctrl/joint_rules/radio.py`). This wait causes most of the bad seconds of `joint-new` (105 of 220, section 4).

Example: a worker with a phone (UE2) walks away from the cell of DU1.

| Second | What happens | Rules now | Rules with the forecast |
|---|---|---|---|
| 10 | In the 10 ms values, the SNR starts to fall and the radio repeats more blocks. The mean of the second is still good | no action | forecast: UE2 is bad in about 2 s, cause radio |
| 11 | The values of the second are bad. UE2 misses deadlines | count 1 of 2, wait | the rule sees the bad value, the forecast agrees: handover now |
| 12 | still bad | count 2 of 2: handover | UE2 is already on DU2 |
| 13 | good again | good again | good |

Thus the forecast can save about one bad second per event.

**The cause.** Late packets of UE2 can come from the radio or from the core. If the forecast says "radio", the controller makes the handover and does not change the PSA (that PSA change would be a wrong move). If the forecast says "core", the controller changes the PSA at once and does not wait for the radio rule.

**How the model learns.**

1. Collect: many random timelines in the lab. Each second we save what the controller sees: 10 ms radio values, echo times, queues.
2. Make a table: one row per UE and second. Inputs = what the controller saw at second t. Answers, known after the run: was the UE bad at second t+1 to t+3 (packet logs of UE2, counters of UE1), and which event was active (`labels.csv`).
3. Train: the model finds the patterns that come before a bad second. Example of such a pattern: "the SNR falls by 3 dB in 0.3 s and the retransmissions increase; 2 s later the UE is bad".
4. Use: in the lab, the controller asks the model each second, then the rules continue as before.

**How we check it.**

1. Offline: we run the model on recorded runs that it did not see in training. Does it warn before the rules move? How many warnings are wrong?
2. Shadow mode in the lab: the model runs and writes its forecast to the log, but it changes no decision.
3. Live: mode `joint-ml` against `joint-new` on the same timelines. We count the bad seconds after an event, the time to the move, and the wrong moves.

If the forecast is not earlier than the rules, ML gives no gain.

## 2. Work in four steps (Ali, 15 Dec)

| Step | Work | Result |
|---|---|---|
| 1 | List the data that we collect now, and the gaps (section 3) | data list, `Joint/exp/DATA.md` complete |
| 2 | Make more runs to get more data (section 5) | runs with random timelines, all with the 10 ms radio values |
| 3 | Train the model on these runs (section 6) | model, scores on held-out runs |
| 4 | Test the output of the model: first offline, then in the lab (section 7) | comparison with `joint-new` |

## 3. Step 1: the data that we collect now

Each run of `Joint/exp/joint-run.sh` writes one folder. `Joint/exp/DATA.md` gives each column, its unit and its source.

| Group | File | Period | Use for ML |
|---|---|---|---|
| Radio, fine | `mac_raw.csv`, `rlc_raw.csv` | 10 ms (one report per DU) | input: trends inside one second (SNR, MCS, BLER, HARQ rounds, BSR, buffers, waiting time) |
| Radio, per second | `ran.csv`, `ran_state.csv` | 1 s | input: the same values as the controller sees; RSRP of both cells, serving DU |
| Noise of each DU | `ran_decide.csv` (`noise_du1`, `noise_du2`), only in the joint modes | 1 s, value of the last 5 s | possible input, not used by model-0216 |
| Core delay | `echo.csv` | 1 s | input: GTP-U echo time of each PSA |
| PSA queue | `queue.csv` | 1 s | input: drops and queue length of each PSA link |
| PSA counters | `counters.csv` | 1 s | input: packets into each PSA and at the DN. Also the source of the UE1 KPI |
| UE2 packets | `robot-irtt.json` | 10 ms, each packet | target: deadline met or not (UL and DL). Not an input (the controller does not see it) |
| Probe through PSA-A | `probe-irtt.json` | 20 ms | input (the controller reads the probe) |
| Decisions | `ran_decide.csv`, `decisions.csv`, `moves.csv` | 1 s, per move | input: the state of the rules. Also the baseline: when did the rules move |
| True cause | `events.csv`, `labels.csv` | per event | target for the cause (section 6). Never an input |
| Lab health | `rt.txt`, `valid.txt`, `settings.txt` | 10 s, per run | filter: only valid runs |

What we have today (`results/joint/summary.csv`, 15 Dec): 416 valid runs in 16 timelines. Modes: `joint-new` 155, `joint` 59, `both` 54, `ran` 53, `core` 48, `none` 47. A run has about 150 s of timeline.

Gaps:

1. **No 10 ms radio values** in these 416 runs. Only the 3 runs of the A/B test of 15 Dec have them. The 10 ms values are saved only with `RAW_LOG=1`. Default is 0.
2. **Fixed timelines.** The events start at the same times and in the same order in each run of a timeline. A model can learn the clock and not the network (phase 6 note, section 6.4 item 2).
3. **Different code versions.** The rules of `joint-new` changed on 13 to 15 Dec, and `UE_FIX` changed on 14 Dec. `settings.txt` has the git revision. The training set must use one version of the rules, or keep the version as a column.
4. **Core values only each 1 s.** A queue on a PSA link can grow faster. Logging each 100 ms is possible but has an unknown cost (hypothesis; the check is an A/B lab test like the one of 15 Dec).

## 4. Where `joint-new` loses its seconds (the room for ML)

KPI "both good" = the share of seconds in which UE2 has at least 50 % of its packets within 10 ms in UL and DL, and UE1 loses less than 5 % (`Joint/exp/joint_eval.py`). The 25 valid runs of `joint-new` in tests 6 to 10 (batch of 14 and 15 Dec) have 3838 seconds. 220 seconds (5.7 %) are not good. The table puts each bad second into one class (offline script, 15 Dec, same rule as `joint_eval.kpis`):

| Class of the bad second | Seconds | % of all seconds | Can ML reduce it? |
|---|---|---|---|
| after an event, before the controller moved | 105 | 2.7 | yes: an earlier warning gives an earlier move |
| up to 3 s after a move (the move itself) | 54 | 1.4 | little: only if the move comes before the link is bad |
| no event and no move in the last 10 s | 49 | 1.3 | no: limit of the UL radio of the lab (48 of them in test 10) |
| after an event and a move, more than 3 s later | 12 | 0.3 | maybe |

Part that fails: UE2 UL in 152 of the 220 seconds, UE2 UL and DL in 33, UE1 loss in 17, UE2 UL and UE1 loss in 18.

Meaning:

1. On these tests, ML can add at most about 2.7 points to "both good". A realistic gain is about 1 point. The first class is an upper limit: some events need no move, and the window of 10 s is a free choice.
2. The difference between runs of one test is up to 2 points (for example test 9: 95.5 to 97.7 %). With 5 runs per test, a gain of 1 point in the mean is not significant.
3. Thus the mean of "both good" on the known tests is not the main measure. The main measures are in section 7.

## 5. Step 2: more runs

1. **Random timelines.** A generator makes timelines with random event types, sizes, start times and orders. It uses only the event types of the runner (`loss`, `noise`, `n9`, `rate`, `fault`, `cam-load`). It keeps the lab limits: no restore of a lost link inside the timeline (this gave rt 0.90, header of `Joint/exp/scenarios/c3-link-lost.txt`). The generator is new code (decision 3 in section 9).
2. **Modes.** `none`: shows what happens without a move, thus cause and effect. `joint-new`: shows the moves of the rules and the result. The same timeline runs in both modes, with the same seed.
3. **Switch.** `RAW_LOG=1` in all runs for ML.
4. **Only valid runs** go into the data (`valid=yes` in `summary.csv`).
5. **Hold-out set.** Some random timelines are only for the final test. The model never sees them in training.
6. **Time and size.** One run takes about 4.2 min (A/B test of 15 Dec). 100 runs take about 7 h, one night. One run needs about 15 MB for the 10 ms values plus 2 to 32 MB for the other files. The disk has about 730 GB free.

## 6. Step 3: training

### 6.1 Training table

An offline script joins the files of one run into one table. One row per UE and second (the controller decides each 1 s). It runs after the test, so it does not load the lab.

- **Inputs:** the values of section 3 that the controller can see at this second. From the 10 ms values: mean, minimum, maximum and slope in the last 0.1 s, 1 s and 3 s. From the 1 s values: the last value and the change from the last second.
- **Target A (early warning):** the second is bad (KPI rule of section 4) in the next 1 to 3 s. Yes or no.
- **Target B (cause):** the type of the active event from `labels.csv`: radio, core, both or none.
- **Not an input:** `events.csv`, `labels.csv`, the timeline time, the run name.

### 6.2 Model

| Model | Fit for our data | Reason |
|---|---|---|
| Gradient-boosted trees (LightGBM or XGBoost) | first choice | Good with some ten thousand rows. Gave the best result for link failure prediction from KPIs in [ITU Journal 2022](https://itu.int/pub/S-JNL-VOL3.ISSUE2-2022-A15) (from a search summary, to be checked in the paper). Shows the importance of each input. Fast at each second |
| Decision tree, random forest | baseline | Easy to explain. A random forest was best in a comparison of handover prediction models ([NSF PAR](https://par.nsf.gov/servlets/purl/10470111), to be read) |
| LSTM or newer sequence models | later, only with much more data | Better in a large 5G data set from trains ([arXiv 2511.08851](https://arxiv.org/abs/2511.08851v1)), with much more data than we have |
| Deep RL, offline RL | no | Not enough data. The logs show only the moves of the rules (phase 6 note, section 6.4) |

The model is chosen after we know the data (phase 6 note, decision 3).

### 6.3 Split and scores

1. Split by run and by timeline, never by row. Rows of one run are almost the same.
2. Target A: precision, recall, F1 score, false alarms per minute, and lead time (seconds between the warning and the first bad second).
3. Target B: F1 score per cause, confusion table.
4. Compare with the rules: when did the rules of `joint-new` move, and when would the model warn?

## 7. Step 4: test of the model output

1. **Offline.** Run the model on the held-out runs. Count: warnings before the rules moved, false warnings, lead time. No lab needed.
2. **In the lab.** New mode `joint-ml` = `joint-new` plus the advice of the model. The same held-out random timelines run in `joint-new` and `joint-ml`, 5 valid runs each.
3. **Measures.**
   - lost seconds after an event and before the move (class 1 of section 4),
   - time from the event to the move,
   - wrong moves (moves that the rules or the next seconds show as not needed),
   - "both good" and the longest outage of UE2,
   - the same on the known tests 1 to 10, to show that the model does not make them worse.
4. **Expected result (hypothesis).** On the known tests: about the same "both good" as `joint-new` (section 4). On the held-out random timelines: earlier moves and fewer lost seconds after an event, if the 10 ms values show the trend before the 1 s values. The offline test of step 4.1 decides if the lab test is worth the time.

### 7.1 How the model runs in the controller

The joint controller (`Joint/ctrl/`) uses only the Python standard library. `radio_inputs.py` reads the growing CSV files of the xApp with `CsvTail`. The same class can read `mac_raw.csv`. The xApp flushes this file each 1 s (`raw_flush()` in `loop/tick.c`), so the model gets the 10 ms values of the last second at each decision. A tree model can be exported to plain Python code, or the controller can use a library in a virtual environment (decision 4 in section 9).

## 8. Limits

1. Little data compared with published work (phase 6 note, section 6.4 item 1).
2. The model learns this lab: RFsim hub, 2 DUs, 2 UEs, one CU, 2 PSAs. It does not show that the model works in a real network.
3. The UL radio of the lab misses 2 to 13 % of the deadlines also on a good path. ML cannot remove this part (class 3 of section 4).
4. The labels come from the timeline. They give the injected cause, not always the true effect (for example, a loss step that has no effect on the KPI).

## 9. Open decisions (Ali)

1. ML task: early warning (target A) and cause (target B), with the rules keeping control. Or another task.
2. Number of random timelines, and the share for the hold-out set.
3. Design of the timeline generator: event types, ranges of the sizes, minimum time between events.
4. How the model runs in the controller: exported code (standard library only) or a library.
5. Core values each 100 ms (gap 4 of section 3): an A/B lab test first, or not.
6. Shadow mode (section 1.1) as a necessary step before the live test of `joint-ml`, or not.

State of 17 Dec: 1: used as proposed (warning and cause, the rules keep control, mode `joint-ml`). 2 and 3: 30 random timelines (section 11.1). 4: a library in a virtual environment (`ML/.venv`, LightGBM). 6: shadow mode done on 15 Dec (section 11.2). 5: open.

## 10. Sources

- [ITU Journal 2022, radio link failure prediction](https://itu.int/pub/S-JNL-VOL3.ISSUE2-2022-A15)
- [arXiv 2511.08851, early radio link failure prediction in 5G on trains](https://arxiv.org/abs/2511.08851v1)
- [EURECOM, radio link failure prediction in 5G networks](https://www.eurecom.fr/en/node/4901419)
- [arXiv 2404.19671, ML handover prediction in a real O-RAN setup](https://ar5iv.labs.arxiv.org/html/2404.19671)
- [arXiv 2404.08113, deep and transfer learning for handover in O-RAN](https://arxiv.org/html/2404.08113v2)
- [NSF PAR, classifiers for handover prediction](https://par.nsf.gov/servlets/purl/10470111)
- [arXiv 2508.09152, fault detection in the 5G core](https://arxiv.org/pdf/2508.09152)

## 11. Results (15 to 17 Dec)

### 11.1 Data and model

- Random timelines: `ML/timelines/gen.py`, 30 timelines (`ml-r01` to `ml-r30`, seed 1215) plus `ml-r11b` (16 Dec: `ml-r11` with less noise, because `ml-r11` lost the link of UE2 and gave rt 0.90). Split (`ML/timelines/split.json`): 6 test timelines `ml-r05`, `ml-r13`, `ml-r18`, `ml-r20`, `ml-r29`, `ml-r30`, the others for training. Generator rule `NOISE_LOSS_MAX`: noise in dBFS plus path loss at most -48 on each link that can serve a UE.
- Training table `ML/data/table-0216.csv`: 167,748 rows (one per UE and second) from the valid joint runs, 47 timelines, 93 inputs. Only values that the controller has at that second.
- Programs of the 550 runs in the table: the 122 runs with random timelines used the CU and the UE program of the lab. Of the 428 runs with fixed timelines, 227 used the variant programs (CU with the SRB1 limit, `UE_FIX=1`), 13 only the CU with the limit, and 188 the lab programs. The batch of section 11.3 used the lab programs, the final batch (phase 6 note, section 5.3) the variant programs.
- Model `ML/data/model-0216`: LightGBM, 300 trees. Target A (UE bad in the next 3 s) per UE, threshold for at most 1 false alarm per minute on the training timelines. Target B (cause none, radio, core, both).
- Scores with one timeline left out (`ML/data/scores-0216b/scores.json`):

| Target | Rows | Average precision, model | Simple rule (baseline) | Random |
|---|---|---|---|---|
| A, UE2 | 67,472 | 0.622 | 0.464 | 0.077 |
| A, UE1 | 75,762 | 0.118 | 0.033 | 0.022 |
| B, cause | 22,607 | macro F1 0.887 | | |

  UE2: recall 0.597 at precision 0.609, 1.77 false alarms per minute. Most important inputs for UE2: UL delay percentiles of UE2, UL SNR, UL BLER and the change of the UL SNR in 3 s.
- Against the moves of the rules (first model, 15 Dec, git d4d286f): 260 of 274 UE2 problems had a warning before the move, against 208 with the simple rule.
- Training time: one fit of target A for UE2 (84,000 rows, 93 inputs, 300 trees) takes 0.7 s on the CPU (17 Dec). A GPU gives no gain here. A deep sequence model (LSTM) needs much more data (section 6.2).

### 11.2 Shadow mode (15 Dec)

3 runs (`joint-story`, `joint-new`), all valid, rt 0.985 or more. The live forecast was the same as the offline forecast in 99.2 to 100 % of the seconds. One forecast takes about 10 ms.

### 11.3 Live test: `joint-ml-a2` against `joint-new-a2` (16 and 17 Dec)

Mode `joint-ml` (Ali, 16 Dec): `joint-new` with `E2E_ML_ADVICE=on` (`Joint/ctrl/joint_rules/ml_advice.py`). The advisor (`ML/live/shadow.py --advice`) writes `ml_advice.csv` each second at T + 0.2 s. A warning for UE2 with cause radio or both replaces the UL share condition of the late handover, and 1 window is enough. A warning with cause core or both makes 1 window enough for C1. A late row or no file: the rules of `joint-new`. Batch and table: phase 6 note, section 5.2.

| | `joint-new-a2` | `joint-ml-a2` |
|---|---|---|
| Valid runs (14 timelines) | 42 | 46 |
| Both good (mean of the 14 timelines) | 94.9 % | 94.9 % |
| UE2 UL within 10 ms | 88.6 % | 88.3 % |
| Longest outage of UE2 | 514 ms | 499 ms |
| UE1 loss | 0.56 % | 0.56 % |

1. The difference is -0.03 points. `joint-ml-a2` is better in 5 of 14 timelines. All differences are within 2 points, and 10 of 14 are within the spread of the runs (1.2 points).
2. The warning is used: it is in the reason of 41 of 179 moves, in 29 of 46 runs. But the number of moves per run is the same in 12 of 14 timelines. The model mostly warns about problems that the rules also find.
3. Section 4 gave an upper limit of about 2.7 points and a realistic gain of about 1 point, not significant with 3 to 5 runs. The result agrees with this.
4. Not a held-out test: model-0216 learned on all 47 timelines, also on the 6 test timelines (1,200 to 1,448 rows each, from their runs in other modes), because `train.py --save` fits the final model on all rows. The test timelines thus help the model. Even so, it gives no gain.
5. The forecast is not the limit (checked on 18 Dec with the offline replay, below). The limit is how the rules use the warning: the advice saves 1 window in most cases. Not checked: how much the UL radio of the lab (class 3 of section 4) and the time of the handover (about 1 s) limit the KPI.

**Offline replay with and without the advice (18 Dec)**

Method: `ML/replay/` (`advice.py`, `run.py`, `compare.py`) and `Joint/ctrl/test/replay_joint.py`. The replay gives the recorded inputs of a run to the controller again, with other advice. Runs: the valid runs with a2 up to 18 Dec 10:00, 14 timelines: 92 `joint-new` runs (`joint-new-a2` and `joint-new`) and 88 `joint-ml` runs (`joint-ml-a2` and `joint-ml`). No run is in the training table. The runs come from two batches with different CU and UE programs (phase 6 note, sections 5.2 and 5.3). The replay compares each run only with itself, so this does not change the result.

Advice added to the 92 `joint-new` runs (341 moves), against the replay without advice:

| Advice | Earlier moves | Lead | Later, missing or extra moves | Maximum gain, "both good" |
|---|---|---|---|---|
| model-0216 (the model of the lab) | 37 | 1 s in 35 moves, 2 s and 5 s in one move each | 0 | 0.09 points |
| Held-out models (for each timeline, models that did not learn on it) | 38 | 1 s in 36 moves, 2 s and 5 s in one move each | 0 | 0.09 points |
| Perfect forecast (UE bad now or in the next 3 s, injected cause) | 35 | 1 s in all moves | 0 | 0.09 points |

Maximum gain: the seconds between the earlier move and the old move in which a UE was bad, in % of all seconds (mean of the timeline means). The highest value of one timeline is 0.28 points.

1. With the present rules, a better model does not help: the perfect forecast has the same maximum gain. 0.09 points is much less than the spread of the runs (1.2 points), so the lab test cannot show it.
2. The held-out models give the same result as the model of the lab. Thus the result does not depend on item 4 above.
3. Late handover (44 moves): model-0216 warned before 39 of them, median 3 s before the move. But the warning replaces only the UL share condition. The other conditions stay, for example UL SNR below 13 dB (`Joint/ctrl/joint_rules/late.py`).
4. C1 (48 moves): model-0216 warned before 46 of them, but the median is only 1 s. The other 249 moves (coverage, C2, C3, C4) do not use the advice.
5. Upper limit of a rule that moves at the first warning: UE2 was bad in 77 s (late handover) and 61 s (C1) between the warning and the move, of 14,500 s. This is about 1 point, before the cost of false moves. It needs new rules and a lab test.
6. Check with the 88 `joint-ml` runs, advice removed: 60 runs have the same moves. In 26 runs the first different move comes 1 s later. In 2 runs it is not made; the probable cause is that the recording already holds the move.

Validity: the replay makes all recorded moves, none is missing or extra. All late handovers and C1 moves are in the recorded second. Only moves of C4 (return to PSA-A, 35 of 341) come 1 s early; the advice does not change C4. Limit: the recorded network does not react to the replay, so the gain is an upper limit and not a measured KPI. The perfect forecast uses the bad seconds of the recording, also those of the recorded moves.

`REPLAY_NOISE=recorded` (new, default off) gives the recorded noise of the DUs to the replay. Without it, `noise.py` reads the files of the last lab start, the block of the left DU is wrong, and the replay adds handovers back to that DU.

### 11.4 Lab cost of the advisor

The first version of the advisor gave rt below 0.98 in the first 10 s window in 19 of 62 runs. Cause and fix (`OMP_NUM_THREADS=1`): phase 6 note, section 5.2. With the fix: 0 of 10 runs (17 Dec). The CPU time of the xApp does not change: mean of the valid runs of phase 6 section 5.2, `xapp_cpu_s` in `settings.txt`, 11.8 s with the advisor (`joint-ml-a2`, 46 runs) against 11.7 s without it (`joint-new-a2`, 42 runs). (Corrected on 18 Dec; the text had 12.1 s, and the valid runs do not give this value.)

### 11.5 Meaning for the thesis

1. In this lab, the rules of `joint-new` (with a2) are already close to the limit. The ML advice does not make them better.
2. "No gain" is a valid result (section 1, item 3). The test: one timeline left out offline, shadow mode, and a live comparison with valid runs only. Limit: the live model also learned on the test timelines (section 11.3, item 4).
3. The work on the data gave the a2 rule (phase 6 note, section 3.8). It is not a direct output of the model.
4. The model learns this lab only (section 8). In a network with fading, more cells and more UEs a forecast can have more room. This is not shown here.
