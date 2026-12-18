# Index of the results

Status: 18 Dec 2026. This file tells you, for each result in `notes/`: the note section, the run folders, the evaluation command, the controller mode and the commit. It also gives the validity of the runs, the checked numbers, the changes of defaults, and the limits. The findings of the audit (F1, F2, ...) are in `notes/audit-2026-12-18.md`.

Abbreviations: CU = central unit, DU = distributed unit, HARQ = hybrid automatic repeat request, KPI = key performance indicator, ML = machine learning, NEF = network exposure function, PSA = PDU session anchor, RLC = radio link control, rt = real-time factor of the RFsim hub, SNR = signal-to-noise ratio, SRB1 = signalling radio bearer 1, UE = user equipment, UL / DL = uplink / downlink.

How to read it:

- "Runs" is *valid / all*. A run counts only if `valid` is `yes` in the `summary.csv` of its folder.
- A star after a commit (`c03a064*`) means "+ uncommitted changes" in `settings.txt` of the run. Git does not prove the exact code of these runs.
- Run folders end with the start time (`-YYYYMMDD-HHMMSS`). A time range in a table selects the folders.
- Start all commands from the root of the repo. They read only `results/`.
- `results/` (48 GB) is not in git.

## 1. Use these results for the thesis

| Part | Result | Note | Section here |
|---|---|---|---|
| RAN | S1 to S6, controller against the baselines | `ran-ts-comparison.md`, sections 2, 3 and 8 | 2 |
| Core | `c1-*`, `c3-fault`, `c-alt`, then the `c2-*` timelines | `phase5-stage5-core-ctrl.md`, sections 8 and 9; `phase5-stage5-two-flow.md`, section 11 | 3 |
| Joint | Final batch: 7 modes, 14 timelines | `phase6-joint-controller.md`, section 5.3 | 4 |
| Joint, effect of each rule | Rule switches | `phase6-joint-controller.md`, section 5.1, part 2 | 4 |
| ML | Scores, live test and replay | `phase7-ml-controller.md`, sections 11.1 to 11.4 | 5 |

Do not put sections 5.2 and 5.3 of the phase 6 note in one comparison. They used different CU and UE programs (section 7 below).

## 2. Phase 4: RAN

Modes: `decide` = our controller. `decide-base` = the same with the load rule off (`E2E_LOAD=0`). `mlb` = the load rule moves UEs (`E2E_LOAD_MOVES=1`). `set1`, `set5` = handover by the CU with A3 parameter sets. `none` = no handover. The runner is `tools/scenario.sh`; the timelines are in `tools/scenarios/`; the batches are in `tools/batches/`.

### 2.1 Comparison (use this for the thesis)

| Result | Note | Run folders `results/scenario/` | Runs | Commit | Command |
|---|---|---|---|---|---|
| S1, S2, S4, S4b, S5, S6, all modes | `ran-ts-comparison.md` 2 and 3; `RAN-Only-TS.md` 6 | 20261205-1324 to 20261206-0128 | 123 / 162 | c03a064* | `python3 -I tools/batch-summary.py 20261205-1324` (see the remark) |
| S3 load | the same, part S3 | `s3-*` from 20261205-1213 | 5 / 10 in `summary.csv`; 7 with the new rt rule | c2bc6c2* | `python3 -I tools/batch-summary.py 20261205-1213 s3` |
| Change of the rt rule | `ran-ts-comparison.md` 4; `ran-ts-test-plan.md` item 27 | all runs until 6 Dec | – | – | `python3 -I tools/analysis/rt_recompute.py`; `tools/analysis/rt_replay.sh` |
| How often the RLC failure occurs | `ran-ts-comparison.md` 6 | all UE logs before 20261206-1207 (265 folders, 530 logs) | – | – | `python3 -I tools/analysis/rlc_class2.py 20261206-120700` |
| UE2 flow with irtt | `ran-ts-comparison.md` 8 | 20261206-1215 to -1526 | 36 / 52 | fdb230f: 45, fdb230f*: 5, c03a064*: 2 | `python3 -I tools/analysis/irtt_pool.py` |

Remark: `batch-summary.py` has a start time but no end time. Today the first command also counts the irtt runs of 6 Dec in S1, S2 and S4b. To get the tables of the note, use only the runs before 20261206-1207.

### 2.2 Earlier tests of the controller and the lab

| Result | `ran-ts-test-plan.md` | Data in `results/` | Script | Commit |
|---|---|---|---|---|
| Delay of the UE2 flow, download collisions | items 2, 7, 8 | `urllc/20261202-*`, `urllc/20261203-*` | `tools/urllc.sh`, `tools/irtt-timeline.py` | not recorded |
| Capacity | items 9, 16 | `cap/run-20261203-125754` (rt not proven), `cap/run-20261203-184515` | `tools/cap-test.sh` | not recorded |
| CU patch "A3 report only" | item 10 | `hub-ho/run-20261203-*` | `tools/hub-ho-test.sh` | not recorded |
| Load pre-test | item 12 | `load/run-20261203-171136` | `tools/load-pretest.sh`, `tools/load-summary.py` | not recorded |
| Rare UE failures, repeat series | item 15 | `rep/run-20261203-180741` | in the folder | not recorded |
| S1, first rule | item 19 | `scenario/s1-*`, 20261204-1037 to -1115: 11 / 12 | `tools/scenario.sh` | 12bf00b* |
| S2, first rule | item 20 | `scenario/s2-*`, 3 Dec 23:20 to 23:44: 8 / 9 | `tools/scenario.sh` | 12bf00b* |
| UL noise, start values of the SNR rule | item 21 | `ul-noise/run-20261204-114932` | `tools/ul-noise-test.sh` | 6af53a4 |
| S4, S4b, first results | item 23 and later | `scenario/`, 20261204-1213 to -1419: 23 / 28 | `tools/scenario.sh` | 71097e1*, 15a9d30* |

### 2.3 UE patch for the second cell

| Result | `ue-ssb-cancel-design.md` | Data | Remark |
|---|---|---|---|
| Offline test | 5.1 | no log in `results/` | `nr_pbchsim`, command in the note |
| Handover, 20 of 20 | 5.2 | `hub-ho/table-20261123-152422` | below real time, the note says so |
| Connected mode | 8.4 | `hub-ho/run-20261202-*`, `ho-debug/conn-off-1530`, `ho-debug/conn-fail-1532` | rt 1.000 |

## 3. Phase 5: core

Modes: `b0` = no steering, all traffic on PSA-A. `static` = UE2 always on PSA-B. `edge` = both flows on PSA-B. `ctrl` = the core controller. `ctrl-share` and `ctrl-min` name the delay rule: the share of good packets or the minimum delay. Since 8 Dec 21:00, `ctrl-min` is the rule that we use. The runner is `Core/exp/core-run.sh`. All run folders are in `results/core-exp/`. The switches of each run are in `controller-settings.txt`. The summary is in `summary.csv` and in `summary-old-*.csv`.

| Result | Note | Run folders | Runs | Commit | Evaluation |
|---|---|---|---|---|---|
| Path switch with traffic influence, delay with 0 ms | ADR-001; runner note 4.1 | `results/h3/20261207-*`, `results/core-precheck/20261207-*` | all used | not recorded | `tools/h3-ti-test.sh`, `tools/core-precheck.sh` |
| N9 delay, checks of the runner | runner note 4.1 and 10 | `libtest-20261208-113008`; 20261208-1138 to -1219 | 7 / 9 | 2136223* | `kpi.txt` of each run |
| First runs of the controller | core controller note 5 | 20261208-1236 to -1323 | 7 / 7 | f8f7b3d*, ec0f867*, 9aa2563* | `summary-old-20261208-135311.csv` |
| Batch 1: `c1-mild`, `c1-delay`, `c3-fault` | core controller note 7 and 8 | 20261208-1353 to -1515 | 27 / 27 | 07585e4, 07585e4* | `summary-old-20261209-131103.csv`; `python3 -I tools/analysis/minrule.py`; `Core/exp/replay_rules.py` |
| Batch 2: minimum rule against share rule | core controller note 9 | 20261208-2111 to -2243 | 28 / 29 | c0006c9 | the same summary |
| Tests before the two-flow rules | two-flow note 2, 10, 12 | 20261209-1152 to -1328 | 12 / 16 | 145916e*, 4e346d0* | `summary-old-20261209-131103.csv`, `summary-old-20261209-140111.csv` |
| C2 batch: `c2-mixed`, `c2-protect`, `c2-central-full` | two-flow note 11 | 20261209-1401 to -1628 | 39 / 42 | a65ceac | `summary.csv` |
| Reaction of 2 s against 3 s, lab | fast reaction note 3 | 20261212-1539 to -1618 (2 s) | 12 / 12 | 5abf378 | `summary.csv` |
| Reaction of 2 s, offline | fast reaction note 3 and 4 | all runs before 20261212-1322 | – | – | `python3 tools/analysis/fast.py 20261212-132200`; `c2fast.py`; `c1_on_ran.py` |

Runs that no note reported before 18 Dec. They are now in the two-flow note, sections 11 to 13 (F25):

| Runs | Folders | Valid | Commit |
|---|---|---|---|
| `c2-mixed` without blind search | 20261209-2108 to -2141 | 9 / 10, with the first edge cases | fbb58a2* |
| Edge cases (`e-*`) | 20261210-1336 to -1500 | 13 / 16 | 6473f0c*, 5abf378 |
| Batch of 12 Dec: 2 more runs per mode of the `c2-*` timelines, and the edge cases | 20261212-1338 to -1728 | 50 / 52, with the 12 runs of 2 s. Only the `ctrl-min` runs are in a note (fast reaction) | 5abf378 |

## 4. Phase 6: joint controller

The runner is `Joint/exp/joint-run.sh`, the batch is `Joint/exp/batch.sh`. The run folders are in `results/joint/`. Timelines: `Joint/exp/scenarios/` and `ML/timelines/`. File formats: `Joint/exp/DATA.md`.

### 4.1 Modes and switches

`none` = no controller. `ran` = only the RAN controller. `core` = only the core controller. `both` = the two controllers side by side. The other modes are one joint controller:

| Switch in `controller-settings.txt` | `joint` | `joint-new` 5.1 | `joint-new` 5.2 | `joint-new-a2` 5.2, `joint-new` 5.3 | `joint-ml-a2` 5.2, `joint-ml` 5.3 |
|---|---|---|---|---|---|
| `early_ho`, `fast_psa`, `echo_return`, `noise_block`, `radio_c3`, `share_du`, `target_check` | off | on | on | on | on |
| `ue1_c3` | off | not in the code | on | on | on |
| `late_snr_fast` (a2) | off | not in the code | off | on | on |
| `ml_advice` | off | not in the code | off | off | on |
| C1: bad windows of 1 s before a move | 3 | 2 (3 without echo data) | the same | the same | the same |
| C2: windows before a move | 2 of 3 s | 1 of 2 s | the same | the same | the same |

`core` and `both` have the C1 and C2 values of `joint`. All joint modes have the echo rule (`echo_rule=on`).

### 4.2 Batches

| Result | Phase 6 note | Run folders | Runs | Commit | CU and UE program | Command |
|---|---|---|---|---|---|---|
| Two controllers are not enough | 2 | RAN runs of 5 and 6 Dec (S4b), core runs (section 3) | – | – | lab | `C1_WINDOWS=2 python3 -I tools/analysis/c1_on_ran.py <reference> <runs>` |
| Pilots P1 to P7 | 7, 3.6, 3.7 | `results/joint-pilots/p1-*` to `p7-*` | – | 4f1a774, c714a6c*, 97c11c5*, a03938d* | see each `settings.txt` | `Joint/pilots/p*.sh` |
| First runs | 4 | 20261213-1533 to -1955 | 19 / 25 | c714a6c* | lab | `summary.csv` |
| Batch of tests 1 to 5 | 9, item 6 (not evaluated) | 20261213-2227 to 20261214-0831 | 151 / 170 | 7782475* | lab | `summary.csv` |
| Batch of 14 and 15 Dec, and the rule switches | 5.1 | 20261214-1708 to 20261215-0732 | 210 / 235 | 9fbdb3a | variants | `python3 -I tools/analysis/joint_tables.py 5.1` |
| Repairs of 15 Dec | 5.1 | 20261215-1053 to -1201 | 10 / 15 | bc9fee9*, ed79998* | variants | `summary.csv` |
| C3 for UE1 | 3.8 | 20261216-1158 to -1230 | 9 / 10 | 1868959* | lab | `summary.csv` |
| a2, pilot | 3.8 | 20261216-2120 to -2227 | 16 / 19 | f6c1398* | lab | `summary.csv` |
| a2 and ML, live | 5.2 | 20261216-2332 to 20261217-1207 | 129 / 176 | f6c1398*: 172, 52d600a: 4 | lab | `python3 -I tools/analysis/joint_tables.py 5.2` |
| **Final batch** | 5.3 | 20261217-1236 to 20261218-0921 | 293 / 338 | 9024600 | variants | `python3 -I tools/analysis/joint_tables.py 5.3` |

"Lab" = `SRB1_LIMIT_MS=0`, `UE_FIX=0`. "Variants" = `SRB1_LIMIT_MS=100`, `UE_FIX=1`. The build and batch commands are in section 5.3 of the note.

## 5. Phase 7: ML

| Result | Phase 7 note | Data | Command |
|---|---|---|---|
| Causes of the bad seconds | 4 | the 25 `joint-new` runs of phase 6 section 5.1 | `python3 -B tools/analysis/badsec.py joint-new` |
| Random timelines | 5, 11.1 | 20261215-1843 to 20261216-0410: 119 / 150 runs, d8abaff*, d4d286f, d4d286f*, lab programs | `ML/timelines/batch.sh` |
| Training table | 11.1 | the 550 runs of `ML/dataset/table-0216-runs.txt` | `ML/dataset/build.py` with `--runs=ML/dataset/table-0216-runs.txt` (`ML/README.md`) |
| Model and scores | 11.1 | `ML/data/model-0216`, `ML/data/scores-0216b` | `ML/train/train.py` (`ML/README.md`) |
| Shadow mode | 11.2 | `joint-story-joint-new-20261215-142911`, `-143315`, `-143721` | `ML/live/parity.py` |
| Runs of `joint-ml` without a2 | not in a table | 20261216-1336 to -1913: 64 / 90 runs, f6c1398* | `summary.csv` |
| Live test | 11.3 | phase 6 section 5.2 | `joint_tables.py 5.2` |
| Replay with and without the advice | 11.3 | 92 `joint-new` runs with a2 and 88 `joint-ml` runs, of both batches | `ML/replay/advice.py --until 2026-12-18T10:00`, then `run.py`, then `compare.py` |
| Lab cost of the advisor | 11.4 | phase 6 section 5.2, `settings.txt` (`xapp_cpu_s`) | no script (F26) |

## 6. Validity of the runs

Method: for each run, `valid.txt` was compared with `summary.csv`, and the rt values and lost links were read again.

- `summary.csv` and `valid.txt` agree for all runs. Core: 192 valid of 208. Joint: 1052 valid of 1268.
- No valid core or joint run has rt below 0.98 during its timeline.
- A lost link of a UE is a result and not a reason to reject a run. Without a controller, a lost link is the correct outcome.

**Runs in a note that fail a rule.** The notes say so, except where the table says "not in the note".

| Runs | Rule | Where used |
|---|---|---|
| S4b with irtt, baselines: 12 of 14 runs; `decide`: 2 of 7 | rt below 0.98 | `ran-ts-comparison.md` 8, marked as indicative; phase 6 section 2 |
| S3 `decide` `-121618` and `-123026` | rt by the old rule. Valid by the new rule, but `summary.csv` still says `no` | `ran-ts-comparison.md` 3 |
| `c3-link-lost`, first version, 5 runs | rt 0.90 | phase 6 section 5.1 |
| Test 2, first version, 3 runs | timeline error | phase 6 section 4 |
| `cap/run-20261203-125754` | rt not proven | test plan item 9 |
| `hub-ho/table-20261123-152422` | below real time | `ue-ssb-cancel-design.md` 5.2 |

**Valid runs with a special event.** Keep them in the results.

| Event | Runs |
|---|---|
| Lost link, section 5.1 | 5: `t9-ran-20261214-182322`, `t9-none-20261214-235354`, `t10-joint-new-20261215-003200`, `t9-joint-20261215-020141`, `joint-story-joint-new-20261215-062704` (here `share_du` was off) |
| Lost link, section 5.2 | 0 |
| Lost link, section 5.3 | 19: `none` 5, `ran` 4, `core` 5, `both` 2, `joint` 1, `joint-new` 0, `joint-ml` 2. The 2 of `joint-ml` are `radio-then-core-joint-ml-20261218-043527` (both good 15.3 %) and `t8-joint-ml-20261218-080803` (34.6 %) |
| Fault of the CU (line "J6 NOTE") | 14 runs, only with the CU of the lab. 6 of them are in section 5.2: `joint-story-joint-new-a2-20261217-002328`, `ml-r18-joint-ml-a2-20261217-015741`, `ml-r20-joint-new-a2-20261217-034129`, `ml-r18-joint-ml-a2-20261217-051014`, `t6-joint-new-20261217-064257`, `t9-joint-new-a2-20261217-092902`. None in 5.1 and 5.3 |
| Low rt only after the end of the timeline | `c3-fault-ctrl-20261208-143733` (0.936), `c3-link-lost-joint-new-20261215-113156` (0.968) |
| Lost link in the ML training table | 23 of 550 runs |

(Timeline names are short here: `t9` = `t9-walk-psa-full`, `t10` = `t10-cell-and-psa-full`, `t8` = `t8-core-in-handover`, `t6` = `t6-core-then-radio`.)

**Does the rejection of runs favour a mode?** Section 5.3, valid of all: `none` 42 / 51, `ran` 42 / 50, `core` 42 / 52, `both` 41 / 48, `joint` 42 / 43, `joint-new` 42 / 46, `joint-ml` 42 / 48. Nearly all causes (no neighbour cell at the start, V14) occur before the first event of the timeline. Thus the controller does not cause them, and the risk is low. In section 5.2, `joint-ml-a2` has 46 / 75, because the start of the ML advisor lowered rt in 20 runs. This is repaired.

## 7. Changes of defaults: do not mix runs across these dates

| Date | Change | Effect on the notes |
|---|---|---|
| 6 Dec | New rt rule of the RAN runner | Changes only 2 S3 runs. The note tells about it |
| 7 Dec | gtp5g 0.9.5 to 0.9.13 | Between phase 4 and phase 5. ADR-001 tells about it |
| 8 Dec, 12:20 | Filter of the UE1 flow from DL to UL | Between the ti tests and the controller runs |
| 8 Dec, 21:00 | Delay rule: share to minimum | The note names both modes. The comparison with 8 Dec in two-flow section 11 mixes them; the note says so now (F22) |
| 9 Dec, about 12:20 | Path loss between the cells in core runs 10 to 40 dB; probe 100 to 20 ms | The same (F22) |
| 10 Dec (5abf378) | C2 block time doubles; waits in C1 | The 3 s values of the fast reaction note mix three commits (F23) |
| 13 Dec, 17:30 | Upload of UE1 4 to 1 Mbit/s | The note separates these runs |
| 13 Dec 19:50 to 14 Dec 15:00 | Rules of sections 3.6 and 3.7 added one after the other | Runs before 5.1 are only examples. The note tells you not to average them |
| 14 Dec | CU and UE variants | 5.1 and 5.3: variants. 5.2, the random timelines and the runs of 16 Dec: lab programs (F2) |
| 16 Dec, 13:00 | C3 for UE1 is on | Between 5.1 and 5.2 |
| 17 Dec, 12:23 (3590b39) | a2 is on in `joint-new` and `joint-ml` | Before the first run of the final batch (12:36). 5.3 is all a2. |

Result of the check: in each of the sections 5.1, 5.2 and 5.3 every mode has one set of switches and one pair of programs. The final batch does not mix old and new defaults.

## 8. Key numbers, calculated again on 18 Dec

| Result | Value | Agrees with the note |
|---|---|---|
| Phase 4: tables of S1 to S6, p values (0.048, 0.001, 0.008, below 0.001), irtt table, rt rule | – | yes |
| Phase 5: KPI tables of core controller note 5, 8, 9, two-flow 11, fast reaction 3 | – | yes |
| Phase 6, 5.1: all tables | – | yes |
| Phase 6, 5.2: "both good" of `joint-new`, `joint-new-a2`, `joint-ml-a2` | 94.0, 94.9, 94.9 % | yes |
| Phase 6, 5.3: "both good", mean of the timelines (`none`, `ran`, `core`, `both`, `joint`, `joint-new`, `joint-ml`) | 66.0, 72.2, 76.5, 93.3, 92.8, 94.8, 91.7 % | yes |
| Phase 6, 5.3: median of the runs, `joint-new` and `joint-ml` | 95.0, 94.8 % | yes |
| Phase 6, 5.3: KPIs and lost links | – | yes |
| Phase 7, 4, 11.1, 11.2: classes, scores, shadow test | – | yes |
| Phase 7, 11.3: 341 moves, 37 / 38 / 35 earlier, maximum gain | 0.09 points | yes |
| Phase 7, 11.4: CPU time of the xApp | 11.8 against 11.7 s | yes, after the correction of 18 Dec (F26) |
| Number of UE logs, `ran-ts-comparison.md` 6 | 265 folders | yes, after the correction of 18 Dec (F20) |

These counts have no script in the repo and were not all checked: phase 6 section 2 item 3 (792 of 796 and 611 of 1709), section 3.8 (128 late handovers), section 5.3 (1519 handovers; 13 runs with a re-establishment that the CU accepted), and the counts of UL stops in the phase 5 notes (F26).

## 9. Limits and threats to validity

For the thesis. The notes have more details: runner note section 9 (22 lab limits), two-flow section 10, `ran-ts-comparison.md` section 7, `RAN-Only-TS.md` section 7, phase 6 sections 3.6, 3.7, 5.1 and 5.3, phase 7 sections 8 and 11.

**Lab**

1. The two cells use the same channel. A UE in the weaker cell disturbs the other cell. Thus a move for load does not help here (S3), and load balancing cannot be evaluated.
2. The radio is simulated (RFsim): path loss in steps, no fading, no real movement. 2 DUs, 2 UEs, one PC.
3. The load is small. Real time holds up to about 10 + 10 Mbit/s DL with 2 UEs, 25 Mbit/s DL with 1 UE and 21 Mbit/s UL.
4. rt can be down to 0.98 in a valid run, so time values can be wrong by up to 2 %.
5. The UL radio of OAI alone gives 2 to 13 % deadline misses for UE2 on a good core path. The target of 5QI 82 is not met in the UL. The UL also stops for a short time every 2.585 s. The cause is the blind search of the UE for new neighbour cells: without it the stops are gone (two-flow note, section 12, item 2). The RAN controller needs this search.
6. The QoS values are signalled, but the user plane does not enforce them.
7. The N9 delay is constant (netem, no jitter). The limit of PSA-B is a rate filter on the N6 link. There is one data network server and no relocation of the application.
8. free5GC has patches. OAuth is off, and the application function is trusted.

**Faults of the open-source software**

9. Faults of OAI change single runs: wrong RLC status, failed random access, late MIB of the old cell, HARQ out of step, late message of the CU. The repairs (CU and UE variants) are only in sections 5.1 and 5.3.
10. Rare UE drops occur without a controller cause (test plan, item 15).
11. A lost UE leaves an old context in the AMF. The next lab start can fail (test plan, items 13 and 24). The runner finds this before the timeline starts.

**Controller**

12. The joint controller decides once per second. A link that breaks in less than about 2 s cannot be saved.
13. After a failed SNR move the rule waits for 300 s.
14. C1 and C2 need a good start: the first 20 s give the reference delay.
15. The controller reads the noise of the DU from a log file. A standard interface does not give this value here.
16. C3 waits when the radio is bad.

**Method**

17. Few runs: 3 to 5 per mode and timeline. In 5.3 one very bad run changes the mean of a mode by about 2 points. Give the median too.
18. We set the limits of the rules by hand on a few timelines. Six of the 14 timelines of 5.3 are random, the others are made by us.
19. "Both good", and the limits of 50 %, 5 % and 100 ms for an outage, are our definitions.
20. Invalid runs are rejected (section 6).
21. Many runs before 17 Dec have uncommitted code. The final batch does not.
22. The A3 baselines use parameter sets of LTE studies (TR 36.839).
23. The effect of a2 (+0.9 points) was measured only with the lab programs. The final batch has no mode that differs from `joint-new` only in a2.

**ML**

24. The model of the lab also learned on the six random timelines of the live test. Thus the live test is not a held-out test. The scores of section 11.1 use a held-out split.
25. The data is small: 550 runs, few types of events, events at fixed times, one lab. The labels come from problems that we made.
26. In the replay the network does not react to an earlier move. The gain of 0.09 points is an upper limit of the replay, not a measurement.
27. Most training runs used other CU and UE programs than the final batch (F2).
