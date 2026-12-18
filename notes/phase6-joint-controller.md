# Phase 6: joint RAN and core controller (design note)

Status: 18 Dec 2026. The final batch with all modes and one code version is done (section 5.3); use it for the thesis. Two rules added on 16 and 17 Dec: C3 for UE1 and the fast SNR check "a2" (section 3.8). a2 is on by default in `joint-new` since 17 Dec 12:23 (git 3590b39), before the first run of the final batch (12:36). The batch of 16 and 17 Dec is done (section 5.2). The ML part is in `notes/phase7-ml-controller.md`.

Status of 15 Dec: the batch of 14 and 15 Dec is done (section 5.1): tests 6 to 10 with 5 valid runs in each mode, and runs of `joint-new` with one rule off. State of 13 Dec: the four pilots passed (section 7), the joint runner works in all five modes (section 8), the echo rule passed its first lab run (section 3.4), and the joint control loop passed tests 1 to 5 in the lab with the new rules (sections 3.5 to 3.7, results in section 4): test 5 three times, the others once. The joint code is in its own folder `Joint/ctrl`, and `Core/ctrl` is the version of git c714a6c. Tests 6 to 10 had no lab run yet. "(Ali)" = decided by Ali on 12 Dec or, with the date, on 13 Dec. "(proposal)" = needs a decision from Ali. "Hypothesis" = not verified; the check is named.

Abbreviations: AF = application function, AMF = access and mobility management function, BLER = block error rate, CU = central unit, DL = downlink, DN = data network, DU = distributed unit, GTP-U = GPRS tunnelling protocol, user plane, KPI = key performance indicator, MCS = modulation and coding scheme, ML = machine learning, N3 = link between the RAN and a UPF, N6 = link between a PSA and the DN, N9 = link between two UPFs, NEF = network exposure function, PCF = policy control function, PRB = physical resource block, PSA = PDU session anchor, RAN = radio access network, RIC = RAN intelligent controller, RL = reinforcement learning, RSRP = reference signal received power, rt = real-time factor of the RFsim hub, SMF = session management function, SNR = signal-to-noise ratio, TI = traffic influence, UDR = unified data repository, UE = user equipment, UL = uplink, ULCL = uplink classifier, UPF = user plane function, xApp = application on the RIC.

Names: UE1 = video-like upload (5QI 4, "cam" in the code). UE2 = one small packet every 10 ms, deadline 10 ms (5QI 82, "rob" in the code). PSA-A and PSA-B are the two session anchors of the core, each with its own way to the DN. "PSA change" = a UE flow moves from one PSA to the other.

## 1. Goal and decisions

1. Part 3 of the thesis: one rule-based (heuristic) controller that reacts correctly when the RAN fails alone, the core fails alone, or both fail in different orders (Ali).
2. The circumstances are mobility, uplink degradation, load and congestion (Ali).
3. No prediction model in this controller (Ali). ML is a possible later step. It is trained on the logs of this phase. The model is chosen after we know the data (Ali).
4. Logging has a high priority: record as much useful telemetry as the lab can carry, and document each value (Ali; section 6).
5. The tests are the 10 cases of section 4, in the 5 modes of section 5 (Ali).
6. The joint controller makes both decisions, the handover and the PSA change. The xApp and the core functions only carry them out (Ali; section 3.3).
7. Echo rule: UE2 changes the PSA because of delay only if the echo time of its PSA is also high (Ali, 13 Dec; section 3.1). The mode "both separately" keeps the old rule, because it is the baseline.

## 2. Why two separate controllers are not enough

1. Rule C1 (delay) uses the delay of UE2 over the whole path, radio included. It cannot see if the radio or the core is the cause. Offline replay of C1 on RAN runs in which the core path was constant, so each move is wrong:

   | Runs (6 Dec, 9 Dec) | Runs in which C1 moves UE2 |
   |---|---|
   | S4b, no handover | 4 of 4 (rt 0.975 to 0.979, below the limit 0.98: indicative only) |
   | S4b, RAN controller on | 1 of 5 valid runs (2 of 7 with the 2 runs below rt 0.98) |
   | S1, RAN controller or Set-1 | 3 of 10 |
   | `idle`, cross links 10 dB, UE1 8 Mbit/s | 1 of 1 |

   Method: minimum rule with 3 windows; the reference is the first 10 s (S4b, S1) or 20 s (`idle`). Script: `tools/analysis/c1_on_ran.py`. More results, also with a 2 s reaction: `notes/phase5-fast-reaction-2s.md`.
2. Hypothesis: the core controller then moves UE2 back and forth, because rule C4 (return) sees that PSA-A is good after 10 s. Check: the mode "both separately" in test 2. In pilot P1 (one run) no wrong PSA change happened, but C1 counted 3 bad seconds in a row at 9 to 11 s. It did not move UE2 only because of the calibration of the first 20 s.
   Result of 13 Dec (joint runner, mode "both separately", one run each, both valid): the wrong moves are real. The echo time was normal at both wrong moves, so only the radio was bad.

   | Run | Wrong move | Effect |
   |---|---|---|
   | `idle-both-20261213-153308`, no event | UE2 to PSA-B at 25.1 s (C1), back at 38.1 s (C4) | UE2 UL within 10 ms 65 % in the run. The move did not help |
   | `radio-then-core-both-20261213-162058` | UE2 to PSA-B at 32.1 s (C1), 12 s before the handover at 44.4 s. Back at 45.1 s (C4), 0.7 s after the handover | UE2 UL within 10 ms: 50 % before the move (28 to 32 s), 53 % after it (32 to 44 s), 97 % after the handover (60 to 80 s) |

   P1 had the same events and no wrong move. Thus the result of "both separately" changes from run to run, and one run per test is not sufficient.
3. The radio values alone do not give the cause. In the S4b runs with the UE2 flow, the UL SNR was below 12 dB in 792 of 796 bad seconds of UE2, but also in 611 of 1709 good seconds. Thus the controller also needs the delay of the core alone (section 3.2). (No script in the repo gives these counts; calculate them again before you use them in the thesis.)

## 3. Controller

### 3.1 Logic

| | Core OK | Core BAD (PSA slow, full or broken) |
|---|---|---|
| **Radio OK** | stay | change the PSA |
| **Radio BAD** | change the cell | change the cell first, then the PSA |

```text
every 1 s, for UE2 first, then UE1:
    if a move is running:             wait for its result
    else if radio BAD, better cell:   handover
    else if core BAD, better PSA:     change the PSA
    else:                             stay (UE2 late with radio and core OK: log it)
after each handover: clear the "UE2 is late" count and check again

PSA of UE2 slow = UE2 is late (as C1)  AND  the echo time of its PSA is high
```

- Radio before core: our choice. Reason: without a radio link no PSA helps. Tests 5 and 7 check it.
- UE2 before UE1, and one move at a time: as in the core controller (`Core/ctrl/decide/__init__.py`, `run`). Exception, as today: if UE1 fills the PSA of UE2, UE1 moves first.
- The count is cleared after a handover because the handover interrupts the traffic: longest ping gap (median run) 0.2 s for UE1 in S4 and 1.1 s for UE2 in S4b (`notes/RAN-Only-TS.md` section 6.2). Hypothesis: this gap can trigger C1. Result of the check: in S1, C1 triggers 1 to 3 s after the handover request, so it helps to clear the count.
- To clear the count is not sufficient. In the valid S4b runs C1 triggers 1 to 4 s before the handover request. In pilot P2 the UL of UE2 was late from 2 s before the first handover command until 1 s after it. Thus the echo rule (Ali, 13 Dec): UE2 leaves a PSA for delay only if the echo time of this PSA is high.
  - High = the last 2 echoes (one per second) are both more than 2 ms above the median of the first 20 s. The 2 ms are a start value. Without added delay the echo time was never above 0.4 ms (P3) and 0.3 ms (runs of 13 Dec). With 10 ms N9 delay it was 10.1 to 10.3 ms.
  - A lost echo counts as high. Without echo data C1 decides as before, so a stopped echo tool does not switch C1 off.
  - C3 (PSA broken) does not wait for the echo.
- "Better PSA" for UE2 includes "not full". Today C1 checks only the block of PSA-B (`Core/ctrl/decide/rules.py`, `robot`). In run `e-ue2-into-full-b-ctrl-min-20261209-213028` UE2 moved to a full PSA-B and was late for about 6 s instead of 3 s.

### 3.2 How the controller finds the state

| State | Rule | Input | Exists |
|---|---|---|---|
| Radio BAD, better cell | coverage rule and degradation rule of the xApp, copied into the joint controller | RSRP of both cells, UL SNR (`ran.csv` of the xApp) | yes: `Joint/ctrl/joint_rules/radio.py`, copy of `Controller/xapp/e2e_ctrl/decide/policy.c` (`coverage`, `degradation`) |
| PSA slow | the core delay of the PSA is clearly higher than its normal value and than the other PSA | GTP-U echo from the I-UPF to each PSA | yes: `Joint/exp/echo_log.py` writes it, `Joint/ctrl/echo.py` reads it, `Joint/ctrl/joint_rules/core_rules.py` (`ue2`) uses it. Switch `E2E_ECHO_RULE`, on by default |
| PSA full | C2: less than 95 % of the UE1 packets that enter the PSA arrive at the DN | packet counters | yes (`rules.py`, `_camera`) |
| PSA broken | packets enter the PSA, none arrive at the DN, 2 windows | packet counters | partly: the runner counts the UE2 packets at the PSA input (`rob_psa_a`, `rob_psa_b`), the controller does not read them yet. Today C3 counts the replies to UE2 |

Limits:

- The echo goes over N9 only. It does not see a queue on N6. In P3 with a full PSA-A the echo time stayed at 0.08 ms, while the median UL delay of UE2 rose from 4.6 to 76.6 ms. C2 covers that case if UE1 fills the PSA and sends more than 100 packets in 3 s. With less traffic of UE1 the echo rule is worse than C1 alone: in the replay of `e-low-rate` (PSA-A limited to 0.2 Mbit/s, UE1 0.25 Mbit/s) UE2 stays late on PSA-A in 2 of 3 runs in which C1 alone moved it. These 3 runs are not valid (V5), and the tests of section 4 do not contain this case.
- A good UL SNR does not prove a good radio. In P1 UE2 had 26 to 31 dB on DU2 in the first 20 s, but only 61 % of its UL packets were on time (94 % later on DU1). Cause: very probably the interference from the upload of UE1 in the other cell. P4 shows this effect for a UE1 near the cell of UE2 (section 7).
- The medians of the xApp react late. In P2 the UL BLER median rose about 2 s after UE2 became late. They cannot protect UE2 from a wrong PSA change in time.

### 3.3 Structure (Ali)

```text
                 JOINT CONTROLLER (decides)
                /                          \
     handover: "ho <UE> <DU>"        PSA change: TI request
               |                            |
     xApp -> RIC -> CU           NEF -> UDR -> PCF -> SMF -> UPFs
```

- The joint controller is its own program in `Joint/ctrl` (Python, section 3.5). It uses files of `Core/ctrl` without a change. The snapshot format already has fields for a RAN layer (`Core/ctrl/snapshot.py`).
- Handover: it writes the command to the pipe of the xApp (`act/cmd_fifo.h`). The xApp runs without its own decisions (no `E2E_DECIDE`) and still writes the radio values to `ran.csv` each second (`loop/tick.c`, `close_window`). P2 showed this: two commands, both confirmed after 1.0 s. The xApp needed one change: more decimals of the UL SNR in `ran.csv` (section 3.4).
- PSA change: TI request to the NEF, as today (`Core/ctrl/act.py`). The NEF writes it to the UDR (nef `ti.go:128`), the UDR notifies the PCF, the PCF notifies the SMF (pcf `notifier.go:47`, `:205`), and the SMF changes the UPFs (smf `notifier.go:121`, `:130`).
- The rules of the xApp are copied into the joint controller (`Joint/ctrl/joint_rules/radio.py`): coverage, degradation, the block of a degraded cell (`policy.c`), the 10 s hold and the block after a failed handover (`stability.c`, `stab_check`). The load rule is not copied: it only reports (S3). For a piped command the xApp itself checks only a pending handover and a 5 s pause (`act.c`, `check`). Check of the copy: section 3.4.
- Cost: the xApp reads the commands once per second (`loop/tick.c`, `act_run_commands`), so a handover can start up to about 1 s later than today.
- `E2E_HOLD_S` and `E2E_FAIL_BLOCK_S` exist in both controllers with the same name (xApp `config.h`, `Core/ctrl/config.py`). In the joint controller the radio values are `E2E_RAN_HOLD_S` and `E2E_RAN_FAIL_BLOCK_S` (`Joint/ctrl/jconfig.py`, `load_radio`).

### 3.4 Checks of the rules (13 Dec)

These checks were made before the move to `Joint/ctrl` (section 3.5). The tools are now in `Joint/ctrl/test`.

| Part | Check | Result |
|---|---|---|
| Radio rules | `radio_fuzz.py`: the same random input to the copy and to the original C code | 900 000 windows, 0 different decisions |
| Radio rules | `radio_replay.py`, level A: input from the decision logs of 100 runs (3 to 13 Dec) | 24 270 decisions, 0 different; all 89 handovers the same. In 20 rows the rounded UL SNR was exactly at the limit (10.0 dB). The log of the xApp gave the side |
| Radio rules with their input | the same, level B: input from `ran.csv` and `ran_state.csv`, as in the joint controller | 74 of 89 handovers at the same second. The other 15 would come later. The replay does not show how much later, because the UE moved in the recorded run |
| Echo rule | replay on the 2 runs of 13 Dec, with their echo data | both wrong moves (and their returns) are gone. The correct move at 83.1 s and the return at 131.1 s stay, at the same time |
| Echo rule | the same on 55 valid core runs and P1, with a model of the echo: 0.08 ms plus the N9 delay of the timeline (from P3) | the same moves at the same times in all runs |
| Echo rule off | `Core/ctrl/test/refactor_check.sh` against git c714a6c, 12 runs, 5 variants each | 60 of 60 identical |

Seven runs are not in the radio replay: in 6 the load rule could move a UE, and 1 has no decisions.

Cause of the 15 late handovers: `ran.csv` had the UL SNR with one decimal, so 9.96 dB looked like 10.0 dB, and the rule needs less than 10 dB. Correction (Ali, 13 Dec): the xApp writes three decimals (`output/csv_row.c`, `csv_row_write`). Check: run `radio-then-core-ran-20261213-170254` with the new xApp, level B: 328 decisions, 0 different, the handover at the same second. Runs before 17:00 on 13 Dec keep one decimal.

Lab run of the echo rule: `radio-then-core-both-20261213-164918` (mode `both` with the echo rule; since the move to `Joint/ctrl` only the joint controller has this rule, valid, rt 0.984 or more). C1 wanted to move UE2 at 30, 35, 42 and 46 s because of the bad radio, and the echo rule stopped it each time (echo time 0.06 to 0.15 ms). The moves were then correct: handover at 43.7 s, UE2 to PSA-B at 83.1 s (3.1 s after the N9 delay started), back at 131.1 s. One run.

### 3.5 Joint control loop (built 13 Dec)

Three controllers, three places (Ali, 13 Dec):

| Controller | Place | Modes |
|---|---|---|
| RAN only | `Controller/xapp/e2e_ctrl` (C, xApp) | `ran`, `both` |
| Core only | `Core/ctrl` (Python), not changed by phase 6 (git c714a6c) | `core`, `both` |
| Joint | `Joint/ctrl` (Python) | `joint`, `joint-new` |

Files of `Joint/ctrl`:

| File | Job |
|---|---|
| `joint_ctrl.py` | main loop, one window per second: read, radio rules, core rules, order, act, log |
| `jconfig.py` | switches and values of the joint controller, on top of `Core/ctrl/config.py` |
| `radio_inputs.py`, `echo.py` | radio values of the xApp (`ran.csv`, `ran_state.csv`) with their medians; echo of both PSAs |
| `joint_rules/radio.py` | radio rules: coverage, degradation, hold, block |
| `joint_rules/late.py` | early handover of UE2 (section 3.6) |
| `noise.py`, `joint_rules/left_du.py` | uplink noise of both DUs; block of the DU that a UE left because of its uplink (section 3.7) |
| `joint_rules/core_rules.py` | calls the rules of `Core/ctrl/decide` and adds the echo (C1, C4, order of C2 and C3) and the radio state (C3, section 3.7) |
| `joint_rules/order.py` | order of the moves: one move at a time, UE2 before UE1, handover before PSA change |
| `handover.py` | handover command to the xApp, its confirmation, log `ran_decide.csv` |
| `test/` | simulation, replay, unit tests, comparison with the C code |

It uses `act`, `config`, `decide`, `decision_log`, `inputs`, `snapshot` and `state` of `Core/ctrl` without a change. Until 13 Dec 18:40 the joint code was inside `Core/ctrl` (`E2E_POLICY=joint`); the lab runs of sections 3.4 to 3.6 used that version.

Check of the move: replay of 19 recorded runs, old version against `Joint/ctrl`, new rules off and on: 38 of 38 with the same decisions, the same values and the same handover commands. Only the text of some reasons changed. `git diff c714a6c -- Core/ctrl` is empty.

Details of the order (proposal, start values):

- While a handover or a PSA change runs, every new move waits. A handover is confirmed when `ran_state.csv` shows the new DU, and failed after 10 s.
- When the handover of UE2 ends, the counts of C1 and C3 start at 0.
- C1 waits while the radio rule of UE2 counts (at most one more second), because the radio can be the cause.
- If the radio is bad but no handover is possible (no better cell, hold, block, command pipe broken), a PSA change is allowed.
- The loop runs 0.3 s after each full second, because the xApp writes its files at the full second. The xApp runs a command at the next full second, 0.7 s later.

Offline checks:

| Check | Result |
|---|---|
| `test/sim_joint.py`: the real controller in a closed loop with a simple simulated network, the 10 tests and 6 fault cases, 5 repetitions each | all moves and their order as expected. It shows that the logic is correct, not that the lab reacts in this way |
| The same with the echo rule off, or with the order of the moves off | the simulation finds the error in all 6 cases |
| Replay on the recorded runs of 13 Dec (`idle`, `ran` 17:02, `both` 16:49) | `idle`: no move. Handover of UE2 at 44 s and PSA change at 83 s as expected. The run of 16:49 needs the limit 10.05 dB because of its one decimal |

Limit: rule C4 (return to PSA-A) uses a probe of UE2, and this probe uses the radio too. With a bad radio C4 can wait for a long time: in the run `radio-then-core-core-20261213-170622` UE2 stayed on PSA-B until the end, also before the N9 delay started (33 to 80 s).

First lab run: `radio-then-core-joint-20261213-171930` (13 Dec, valid, rt 0.982 or more). One run.

| Time | Move | Event before it |
|---|---|---|
| 45.1 s | UE2 to DU1 (degradation), confirmed after 1.0 s | UL SNR of UE2 below 10 dB from 43 s |
| 83.4 s | UE2 to PSA-B (C1), confirmed after 2.0 s | N9 delay of PSA-A +10 ms at 80 s |
| 133.4 s | UE2 to PSA-A (C4), confirmed after 2.0 s | N9 delay gone at 120 s |

- No other move. The command pipe to the xApp works: one command, one handover.
- The echo rule stopped C1 in 10 windows between 28 and 43 s (echo 0.06 to 0.17 ms). From 81 s the echo was 10.05 ms, and C1 was free.
- The handover comes about 1 s later than with the decision in the xApp: 0.3 s until the window, 0.7 s until the xApp runs the command.
- The return came 2.3 s later than in mode `both`. The reference of the probe was 0.99 ms UL (1.72 and 1.74 ms in the two runs of mode `both`), so the limit of C4 (reference + 3 ms) was lower and its count started 2 s later.
- Not tested: the order of the moves. The two faults came one after the other, and no move had to wait for another one. Tests 7 and 8 check this.
- Observation: UE2 was late from about 27 s, while the UL SNR was still 10.5 to 11 dB. Section 3.6 uses this.

Second lab run, with 1 Mbit/s from UE1 (new default, Ali 13 Dec; before 4 Mbit/s): `radio-then-core-joint-20261213-180200` (valid, rt 0.986 or more). One run.

| | 4 Mbit/s (17:19) | 1 Mbit/s (18:02) |
|---|---|---|
| UE2 UL within 10 ms, first 20 s, no event | 62 % | 92 % |
| Seconds of UE2 below its target, 20 to 43 s | 18 | 3 |
| Handover of UE2 | 45.1 s | 49.7 s |
| UE2 to PSA-B, back to PSA-A | 83.4 s, 133.4 s | 83.0 s, 132.0 s |
| UE2 UL, DL within 10 ms, whole run | 75.5 %, 96.7 % | 84.0 %, 97.2 % |
| Both UEs good | 79.6 % | 92.7 % |
| UE1 loss | 0.34 % | 0.92 % |

- The handover came later because the UL SNR stayed just above the limit (10.02 to 10.05 dB) until the next noise step at 45 s.
- From 20 to 50 s only about 66 % of the UL packets of UE2 were on time, after the handover 90 to 100 %. The 10 dB limit does not see this.
- Cause: the UL of UE2 is slower with the weak radio. Median UL delay: 4.2 ms before the noise and 8.7 ms with noise. Retransmissions are one part (on time: 77 % in seconds without them, 67 % with 10 % or more). Hypothesis for the rest: with the lower MCS (28 to 14.5) a small grant does not hold a full packet, and the second UL turn costs about 5 ms (TDD period 5 ms, `RAN/du/du2.conf`). The source and an estimate agree: the default grant of the OAI scheduler has only `min_grant_prb` = 5 PRB (`gNB_scheduler_ulsch_default_policies.c`, phase 2). 5 PRB carry about 460 to 500 bytes with MCS 28 and about 180 to 190 bytes with MCS 14 (TS 38.214 Table 5.1.3.1-1, 1 layer). A packet of UE2 has 255 bytes (227 bytes irtt, UDP and IP headers) plus the radio headers. Check: the grant sizes in the DU log.

### 3.6 New rules of the joint controller (Ali, built 13 Dec)

The rules of the two separate controllers see one side only. These three rules use both sides. Each has its own switch, `on` or `off` (default `off`), and they exist only in the joint controller. The runner mode `joint` has them off, `joint-new` has all three on (since 13 Dec 19:50 also the two rules of section 3.7). The modes `ran`, `core` and `both` keep the old rules as the baseline.

| Switch | Rule | Old rule |
|---|---|---|
| `E2E_EARLY_HO` | handover of UE2 if, in 2 windows: less than 80 % of its UL packets on time in 5 s, echo fast, UL SNR below 13 dB, other cell at most 6 dB weaker (`joint_rules/late.py`) | UL SNR below 10 dB. It stays as a backup |
| `E2E_FAST_PSA` | C1 after 2 bad windows; C2 with a 2 s window and 1 check (the three settings of `notes/phase5-fast-reaction-2s.md` together) | 3 windows; 3 s and 2 checks |
| `E2E_ECHO_RETURN` | C4: for 10 s the echo of PSA-A is fast, and the fastest probe packets on PSA-A are at most 3 ms (UL) and 1 ms (DL) slower than the fastest packets of UE2 on PSA-B (`joint_rules/core_rules.py`, `_c4`) | probe compared with the fixed reference of the first 20 s |

Reasons:

- `E2E_FAST_PSA`: with 2 s the core controller made more wrong moves with a weak radio. The echo rule now stops them. Without echo data C1 still needs 3 windows.
- `E2E_ECHO_RETURN`: the probe on PSA-A and the packets on PSA-B use the same radio, so the difference shows only the core. The echo alone is not enough, because it does not see a full PSA-A.

Two guards came from the simulation. They are active only with `E2E_FAST_PSA=on`:

- Test 7 (both at once): the faster C1 came before the handover. Now C1 needs 3 windows if the last UL SNR of UE2 is below 13 dB.
- PSA-A broken: UE1 left before UE2. Now C2 waits one window if UE2 also gets too few packets on this PSA.

Offline checks:

| Check | Result |
|---|---|
| Switches off: replay of 26 recorded runs, old code against new code | 26 identical |
| `sim_joint.py --new-rules`: 10 new cases, rule on and off, 5 repetitions | all as expected |
| The same, the 18 old cases with all three on | all as expected, in the first try 2 failed (the two guards above) |
| Unit tests (46 and 6; now `test_core_rules.py` and `test_radio.py`), comparison with the C code (200 000 windows) | passed, 0 different |

Replay of the 7 recorded runs of test 5 with all three on:

| Move | Old rules in the lab | New rules in the replay |
|---|---|---|
| Handover of UE2 | 44 to 50 s | 27 to 30 s |
| UE2 to PSA-B | 83.0 to 83.4 s | 81.7 to 83.0 s |

The replay shows when the rules act. It does not show how the lab reacts, because the recorded UE does not follow the new moves.

For C4, the condition was also calculated on the recorded rows: in the runs with a return it is met at most 2 s earlier or later than the old one, except one run of `c2-mixed` (10 s earlier, correct) and one of `c2-protect` (9 s of 10 before the old return). In `radio-then-core-core-20261213-170622`, in which UE2 did not return for 100 s, it is met at 45 s.

Limits:

- 80 %, 13 dB and 5 s come from the runs of test 5 only. They must stay fixed for the other tests.
- In the run with 1 Mbit/s the on-time share was 70 to 80 % when the early rule acted, so it is close to the limit. In another run the handover can come later.
- In the 7 runs a simple limit of 13 dB instead of 10 dB gives the same times. The additional value of the early rule, no handover while UE2 is on time, is shown only in the simulation.
- A full PSA behind the echo together with a weak radio can cause a handover that does not help.

First lab run with all three rules: `radio-then-core-joint-20261213-183235` (13 Dec, UE1 with 1 Mbit/s, valid, rt 0.989 or more). One run.

| | Rules off (18:02) | All three on (18:32) |
|---|---|---|
| Handover of UE2 | 49.7 s | 30.9 s |
| UE2 to PSA-B, back to PSA-A | 83.0 s, 132.0 s | 82.2 s, 133.2 s |
| Wrong moves | 0 | 0 |
| UE2 UL on time, 20 to 30 s (before the handover) | 61 % | 44 % |
| UE2 UL on time, 30 to 35 s (during and after the early handover) | 76 % | 41 % |
| UE2 UL on time, 35 to 50 s | 67 % | 94 % |
| UE2 UL, DL on time, whole run | 84.0 %, 97.2 % | 86.9 %, 97.9 % |
| Both UEs good | 92.7 % | 90.5 % |

- The rules act at the expected times. A benefit for the whole run is not shown: from 20 to 50 s UE2 had 68 % on time, against 67 % without the rules.
- UE2 was worse in this run before the first move (44 % against 61 %). The controller cannot cause this, so it is a difference between the runs.
- The handover costs about 4 s with a low on-time share, because the MCS starts low in the new cell.
- Thus more runs are necessary (section 9, batch).

More lab runs of test 5 (13 Dec, 19:14 to 19:39, code in `Joint/ctrl`), three valid runs per mode. The first `joint` run is the one of 18:02:

| Mode | UE2 UL on time | UE2 DL on time | Both UEs good | Handover of UE2 | UE2 to PSA-B |
|---|---|---|---|---|---|
| `joint` | 84.0, 79.8, 83.2 % | 97.2, 97.4, 97.0 % | 92.7, 86.9, 91.2 % | 49.7, 49.6, 50.1 s | 83.0, 82.9, 83.4 s |
| `joint-new` | 87.3, 86.8, 88.2 % | 97.5, 98.0, 97.6 % | 93.4, 93.4, 93.4 % | 30.4, 30.8, 30.3 s | 82.7, 82.1, 82.6 s |

- Each `joint-new` run is better than each `joint` run in UL and in "both good". No wrong move. Three runs per mode are still few.
- In the third `joint-new` run UE2 did not return to PSA-A: C4 was at 9 of 10 s when the run ended.
- 3 of 5 runs of mode `joint` were invalid: rt 0.930 in one 10 s interval (analysis commands ran on the host at about that time, not proven as the cause), V14, and no neighbour cell in the report at the start.

### 3.7 Noise rule and C3 with the radio state (Ali, built 13 Dec)

Two errors came from the first lab runs of tests 1 and 2 with `joint-new` (13 Dec, 18:54 to 19:03):

- Test 1 (`t1-walk-joint-new-20261213-185404`): the early rule moved UE2 to DU1 and blocked DU2 for 300 s. UE2 did not go back, although DU2 was 10 dB stronger.
- Test 2 (three runs, all invalid): the noise jumped to -48 dBFS. UE2 lost its link after 0.9 s ("max RETX reached on SRB 1" in `ue2.log`), so no handover was possible. C3 saw no replies and asked for 6 PSA changes, although the PSA was good.

A fixed block of 300 s is longer than a test, so the recovery is never seen (Ali). The xApp keeps it, because it does not see the uplink of a DU without its UE. The joint controller reads the noise that each DU measures.

| Switch | Rule | Old rule |
|---|---|---|
| `E2E_NOISE_BLOCK` | At the handover because of the uplink: (1) noise of the left DU at least 6 dB above its quiet value: blocked until the noise is 6 dB below its value at the handover for 5 s. (2) Else, the new DU is not weaker: no block. (3) Else: timer 60 s, doubled (at most 300 s) if the UE leaves the same DU again in less than 60 s after the block (`joint_rules/left_du.py`) | blocked for 300 s |
| `E2E_RADIO_C3` | C3 waits while the last UL SNR of UE2 is below 10 dB, or while the xApp has no row of UE2 for 1 s, or while the newest row of UE2 has 0 UL Mbit/s (`joint_rules/core_rules.py`; `handover.py` `ue2_bad`; the last two since 15 Dec, section 5.1; before: 2 s without a row) | C3 sees only the missing replies |

Noise value: `PRACH I0` in `nrL1_stats.log` of each DU. OAI writes the file about once per second (`nr-gnb.c`, `nrL1_stats_thread`). The value is the energy in the random access slots without a detected preamble, smoothed (`nr_prach_procedures.c`). The DU measures it also when it has no UE. Measured at DU2 in test 5: 7 dB quiet, 24 dB at -56 dBFS, 30.5 dB at -50 dBFS, 35 dB at -46 dBFS. The value `avg_I0` of the same file is not usable: the uplink of UE2 in the other cell raises it (34 dB at DU2 at the end of test 1, without noise).

Offline checks:

| Check | Result |
|---|---|
| Switches off: replay of 15 recorded runs, old code against new code, the rules of section 3.6 off and on | 29 of 29 with the same decisions. One pair is not possible (run with the echo rule off) |
| `sim_joint.py --new-rules`: 10 new cases, rule on and off; the 18 old cases with all five rules on | all as expected |
| Replay of the three failed runs of test 2 | 0 PSA changes in place of 6 in each run |
| Unit tests (`test_left_du.py` is new), comparison with the C code (200 000 windows) | passed, 0 different |

Two errors were found before the lab run: the timer doubled each second while a handover waited, and C3 used the last SNR with traffic, which stays high when the link breaks suddenly.

Lab runs with both rules on (13 Dec, one valid run each, rt 0.986):

| Test | Moves | UE2 UL, DL on time | Both UEs good |
|---|---|---|---|
| 1, `t1-walk-joint-new-20261213-195131` | UE2 to DU1 at 47.2 s, back to DU2 at 128.2 s, both by the coverage rule | 90.2 %, 98.0 % | 98.1 % |
| 2, `t2-uplink-breaks-joint-new-20261213-195526` | UE2 to DU1 at 36.5 s (early rule), back to DU2 at 96.5 s, 6.5 s after the end of the noise | 89.0 %, 99.4 % | 95.7 % |

- No PSA change in both tests. No link lost.
- Noise rule in test 2: 30.5 dB at the handover, 33 dB during the noise, 9.2 dB in the second in which the noise ended. The limit was 24.5 dB. UE2 stayed on DU1 for the whole time of the noise.
- Test 1 did not use case 2 of the noise rule: this time the uplink of UE2 stayed good (UL SNR above 29 dB), so the coverage rule made the handover. In the run of 18:54 the UL SNR fell to 13 dB at equal cell strength. The cause of this difference is not known. Case 2 is shown only in the simulation.
- C3 did not have to wait in test 2, because the link did not break. Its check is the replay of the failed runs.

Limits:

- 6 dB, 5 s and 60 s are start values. They must stay fixed for the other tests.
- A PSA fault while the radio is bad and no better cell exists is not repaired: C3 waits.
- A link that breaks in less than about 2 s cannot be saved by a handover command. The first version of test 2 shows this.
- The controller reads a log file of the DU. In a real network this value would come over an interface, for example as a performance measurement over E2 or O1 (hypothesis, to check for section 11).

### 3.8 Rules of 16 and 17 Dec: C3 for UE1 and the fast SNR check (a2)

| Switch | Rule | Reason |
|---|---|---|
| `E2E_UE1_C3` (Ali, 16 Dec) | UE1 leaves a PSA that gets none of its packets at the DN while all echoes of that PSA of the last 3 s are lost, in 2 windows in a row. Target: the other PSA, only if its echo is not lost too. The dead PSA is blocked for `fail_block_s` (`joint_rules/core_rules.py`) | The core rules have C3 only for UE2, and C2 of UE1 needs packets into the PSA. Thus a cut N9 was not seen: `ml-r19` in `joint-new`, UE1 on PSA-B with N9 cut, 100 % loss for 21 s |
| `E2E_LATE_SNR_FAST` with `E2E_LATE_DROP_DB=99` ("a2", Ali, 16 Dec) | Condition 3 of the late handover (`E2E_EARLY_HO`, section 3.6) uses the UL SNR of the last second, not the median of 5 s (`joint_rules/late.py`). With `LATE_DROP_DB=99` the second part of the condition (a fall of 6 dB in 3 s) is off | OAI already averages the SNR (`nr_mac_pc_snr`, factor 0.975 per reception), and the median of 5 s comes on top. In the 128 late handovers of the valid `joint-new` runs, the 1 s SNR fell by 6 dB a median of 5 s before the move (no script in the repo gives these two values) |

Results:

- `E2E_UE1_C3`: replay of the 220 valid `joint-new` runs before it: the rule acts only in the 2 `ml-r19` runs. Lab test of 16 Dec (9 valid runs): `ml-r19` 84.7 to 93.7 % "both good", UE1 back on PSA-A 4.6 to 6.2 s after the cut. On in `joint-new` since 16 Dec 13:00 (git f6c1398).
- a2: +0.9 points "both good" against `joint-new` over 14 timelines (section 5.2). On by default in `joint-new` and `joint-ml` since 17 Dec 12:23 (Ali, git 3590b39). Thus all runs of the final batch (from 12:36, section 5.3) have it. Since then the modes `joint-new-a2` and `joint-ml-a2` have the same switches as `joint-new` and `joint-ml`. They stay as names of the runs of 16 and 17 Dec. Each run writes its switches to `controller-settings.txt` (`late_snr_fast`), so older `joint-new` runs stay separable.

## 4. Tests (Ali)

| # | Event | Expected result | The pilot proves it wrong if |
|---|---|---|---|
| 1 | A UE walks to the other cell | handover only | a PSA change happens |
| 2 | The uplink of a cell breaks | handover only | a PSA change happens |
| 3 | PSA-A gets slow | UE2 changes the PSA only | a handover happens |
| 4 | PSA-A gets full | UE1 changes the PSA only | a handover happens, or UE2 moves |
| 5 | Radio first, core 30 s later | handover, then PSA change | the PSA change is missing or comes first |
| 6 | Core first, radio 30 s later | PSA change, then handover; UE2 keeps its PSA | UE2 loses its PSA at the handover |
| 7 | Both at the same time | handover first, then PSA change | more than one handover and one PSA change |
| 8 | The core fails during a handover | the handover ends, then one PSA change | the handover fails, or two PSA changes |
| 9 | UE1 walks into the cell of UE2 while the PSA of UE1 is full | both moves for UE1, UE2 not harmed | the on-time share of UE2 falls after UE1 arrives |
| 10 | The load of UE1 fills its cell and its PSA | PSA change only | a handover happens, or the PSA change does not help |

- Each test also has a recovery phase: one side gets good again, then the other. The controller must not move back and forth.
- Tests 1 to 4 use events that exist (`tools/scenarios/`, `Core/exp/scenarios/`). Tests 5 to 10 are new combinations; all expected results are hypotheses until the pilot.
- Test 10: a load handover lowers the UL total by 23 % to 68 % in this lab (S3, `notes/RAN-Only-TS.md` section 6.2). To fill a cell within the real-time limit, S3 lowered the capacity of DU1 with UL noise.
- Candidate for later: bad radio, no better cell, PSA-A 4 ms slower. A PSA change can then help UE2 although the radio is the main problem. Estimate from S4b data (fixed shift of 4 ms, UL SNR 10 to 11 dB): on time 65 % UL and 62 % DL on PSA-A, 87 % UL and 99 % DL on PSA-B.

State of the tests (13 Dec). All 10 pass in the simulation. Lab runs in mode `joint-new` (timelines in `Joint/exp/scenarios/`; each file gives the expected moves):

| # | Runs | Moves | Both UEs good | Result |
|---|---|---|---|---|
| 1 | 1 valid (19:51) | UE2 to DU1 at 47 s, back to DU2 at 128 s | 98.1 % | passed. The run of 18:54, before section 3.7: no way back |
| 2 | 1 valid (19:55) | UE2 to DU1 at 37 s, back to DU2 at 97 s | 95.7 % | passed with the noise rising by 1 dB per second from -56 to -48 dBFS. The first version (jump to -48) broke the link in 3 of 3 runs |
| 3 | 1 valid (19:07) | UE2 to PSA-B at 32 s, back at 92 s | 98.2 % | passed, with the rules of section 3.6 only |
| 4 | 1 valid (19:10) | UE1 to PSA-B at 32 s, back at 152 s | 99.4 % | passed, with the rules of section 3.6 only. UE2 was late from 30.2 to 31.9 s, the time from the full PSA-A to the move of UE1: 164 packets, 15 of them lost, UL delay up to 137 ms |
| 5 | 3 valid (19:29 to 19:36) | handover 30 to 31 s, PSA-B 82 to 83 s, back 132 s (2 of 3) | 93.4 % | passed, section 3.6 |

One run shows that the moves are correct. It does not give the KPIs of a mode.

| # | With the separate controllers |
|---|---|
| 1 | RAN controller alone, S1: 5 of 5 (`notes/ran-ts-comparison.md`) |
| 2 | RAN controller alone, S4b: 5 of 5, S4: 4 of 5. First part of `radio-then-core`, both controllers: failed on 13 Dec (a PSA change before the handover) |
| 3 | Core controller alone, `c1-delay` and `c1-mild`: passed |
| 4 | Core controller alone, `c2-central-full`: passed |
| 5 | Both controllers: passed in P1 (12 Dec: handover 44 s, PSA change 83 s, return 131 s), failed on 13 Dec 16:20 (the first PSA change comes before the handover), passed at 16:49 with the echo rule |
| 6 to 10 | batch of 14 and 15 Dec, all modes, 5 valid runs each: section 5.1 |

First comparison of the modes, `radio-then-core`, 13 Dec, one valid run each, UE1 with 4 Mbit/s:

| Mode | UE2 UL within 10 ms | UE2 DL within 10 ms | Both UEs good | Moves |
|---|---|---|---|---|
| none | 39.7 % | 70.1 % | 40.9 % | none |
| ran | 54.8 % | 71.0 % | 65.0 % | handover 44 s |
| core | 48.3 % | 98.4 % | 38.0 % | PSA-B at 33 s (wrong: only the radio was bad), no return |
| both | 78.4 % | 97.2 % | 86.9 % | 2 wrong PSA changes, handover 44 s, PSA-B 83 s, PSA-A 131 s |
| both, echo rule on | 77.1 % | 97.3 % | 83.2 % | handover 44 s, PSA-B 83 s, PSA-A 131 s |
| joint | 75.5 % | 96.7 % | 79.6 % | handover 45 s, PSA-B 83 s, PSA-A 133 s |

Each controller alone repairs only its own part. The differences between the last three lines are not a result. UE2 was already worse before the first event in the last two (63 % and 62 % against 74 % UL within 10 ms). In the run of mode `joint`, UE2 also had 18 seconds below its target between 20 and 43 s, before the first move (10 and 9 in the two runs of mode `both`). After 47 s UE2 had 3 to 4 such seconds in each of the three runs. No UE lost its link, also not in the mode `none` (UL SNR of UE2 down to 5 dB).

Start state: the UL of UE2 is weak before the first event. Within 10 ms in the first 20 s: 61 % (P1) and 74 % (13 Dec), with 5 dB on the cross link of UE2 and 4 Mbit/s of UE1. With 10 dB and 4 Mbit/s: 68 % (`idle`). With 10 dB and 1 Mbit/s: 93 % (P4). One run each, so this shows a direction only: the smaller upload helps, the larger distance does not. A better start state was necessary, because the limit of C1 is 50 %. Decision (Ali, 13 Dec): UE1 sends 1 Mbit/s (`CAM_RATE_MBIT=1`, default of the joint runner). The first run with it had 92 %. Runs with 4 Mbit/s must not be averaged with the new ones, and the other modes need new runs.

## 5. Comparison

Modes (Ali): no control; RAN controller only; core controller only; both separately; joint. "Both separately" is the most important baseline: the difference to "joint" is the value of the joint logic.

KPIs:

- UE2: share within 10 ms (UL, DL), longest outage.
- UE1: delivered rate and loss from UE1 to the DN. The KPI of phase 5 counts only the loss between the PSA and the DN and does not see a radio loss. The joint runner gives both (`ue1_loss_pct`, `ue1_core_loss_pct`).
- Both: share of the seconds in which both UEs meet their target; connection kept; handovers, PSA changes, wrong moves, moves back and forth; reaction time from the event to the confirmed move.

A3 setting in all modes: `A3_MODE=report` with `A3_MARGIN=60` (Ali, 13 Dec). With `A3_MODE=none` the UE reports no neighbour cell, so the logs would have no neighbour RSRP. With `report` and the default margin the CU makes a handover by itself if the other cell is 8 dB stronger. With 60 dB it does not (P4). Two other cases stay: the CU still makes a handover if the serving RSRP is below -120 dBm, or on an A3 report if no RIC subscription exists (`rrc_gNB_a3_report_only.c`). Check J2 of the runner finds each handover that the CU made by itself.

### 5.1 Batch of 14 and 15 Dec

`Joint/exp/batch.sh`, 14 Dec 17:08 to 15 Dec 07:32. One code version for all runs: git 9fbdb3a, `UE_FIX=1`, CU with the SRB1 limit of 100 ms. Rows of `results/joint/summary.csv` from 14 Dec 17:08.

- Part 1: tests 6 to 9 in all six modes, test 10 in the modes `ran`, `both`, `joint` and `joint-new` (in `none` and `core` UE2 stays on DU2, see the timeline). 5 rounds.
- Part 2: `joint-new` with one rule off (`E2E_<rule>=off`), timelines `radio-then-core` and `joint-story`. 5 rounds.

Validity: 235 runs, 210 valid. Part 1: 140 of 154 valid, and each test has 5 valid runs in each mode. Causes of the invalid runs: no neighbour cell in the report at the start 11, V14 10, rt below 0.98 3 (0.956 to 0.973), V12 1 (a delay of the run before was still on PSA-A). The batch repeated each invalid run. No valid run has the mark J6 or J7.

**Both UEs good** (%, median of 5 valid runs, lowest and highest run in brackets):

| Test | `none` | `ran` | `core` | `both` | `joint` | `joint-new` |
|---|---|---|---|---|---|---|
| 6 core, then radio | 49.0 | 56.1 | 80.3 | 94.3 (92.4–96.2) | 94.9 (93.6–96.2) | 95.5 (94.3–96.2) |
| 7 both at once | 45.7 | 45.7 | 82.7 | 96.9 (92.9–97.6) | 95.3 (92.1–96.1) | 96.1 (92.9–96.9) |
| 8 core during a handover | 63.0 | 61.4 | 97.6 (72.4–97.6) | 96.9 (94.5–97.6) | 95.3 (93.7–96.9) | 96.1 (95.3–98.4) |
| 9 UE1 walks, PSA-A full | 76.1 (20.5–76.1) | 75.0 (19.9–75.0) | 97.7 (63.1–97.7) | 95.5 (60.2–96.0) | 96.0 (83.0–97.2) | 95.5 (95.5–97.7) |
| 10 cell and PSA-A full | – | 68.5 (68.0–71.8) | – | 87.8 (84.0–91.7) | 89.5 (81.8–94.5) | 90.1 (83.4–95.6) |

**Runs with wrong moves** (of 5 valid runs):

| Test | `core` | `both` | `joint` | `joint-new` |
|---|---|---|---|---|
| 9: UE2 moves because of a problem of UE1 | 1 (6 PSA changes) | 2 (1 handover and 6 PSA changes in each) | 1 (1 handover, then the link of UE2 is lost) | 0 |
| 10: PSA changes of UE2, the problem is in the cell | – | 4 (4 to 6 PSA changes) | 0 | 0 |
| 8: 4 PSA changes in place of 2 | 1 | 1 | 0 | 0 |

Cause in test 9, mode `both` (`t9-walk-psa-full-both-20261214-202243`): UE1 came to DU2 at 44.8 s. At 45.8 s the RAN controller moved UE2 to DU1, which is 5 dB weaker for UE2 (degradation rule). Then each UE was near the cell of the other, and the UL SNR of both UEs stayed at 10 to 13 dB until 100 s. C1 saw the delay of the radio as a delay of the core: UE2 changed to PSA-B and back 3 times. In the joint modes UE2 stayed on DU2 with a UL SNR of about 33 dB. In mode `joint` the same wrong handover came in 1 of 5 runs (`t9-walk-psa-full-joint-20261215-020141`: handover at 47.1 s, link lost at 64.1 s, re-establishment at DU2). `joint-new` has the rule against it (`E2E_SHARE_DU`).

Checks that the timeline files ask for:

- Test 8: the N9 step (32.5 s) must lie between 1 s before the handover command and its confirmation. True in 18 of 20 runs of the modes with handovers. Not true in 2 runs of `joint` (handover at 33.7 and 33.8 s): these runs show two separate problems, not test 8. They stay in the table.
- Test 9: UE2 UL on time from 45 to 80 s against 20 to 30 s. `joint-new`: 88 to 97 % against 90 to 97 %, in all 5 runs. Lower in 1 run of `joint` (42 %), 2 runs of `both` (43 % and 3 %) and 1 run of `core` (41 %). `none` and `ran`: 0 % in all runs, because UE2 also uses the full PSA-A and no controller moves UE1.
- Test 10: PRB use in the UL of DU1 from 50 to 95 s, median per run: 74 to 80 %. One run of `ran` had 74 %, below the limit of 75 %. UE1 loss in the whole run: 23.4 % in `ran` (no PSA change), 0.7 to 2.0 % in the modes with a PSA change. No return of UE1 before 95 s and no handover after 30 s.

Lost links in the valid runs of part 1: test 9 `none` 1, `ran` 1, `joint` 1 (above). Test 10 `joint-new` 1 (`t10-cell-and-psa-full-joint-new-20261215-003200`): UE2 lost its link at 19.77 s, the time of the step at 20 s. No controller had sent a command. UE2 started a re-establishment at DU1. Thus the cause is the step of the timeline (DU1 5 dB stronger and DU2 5 dB weaker at once), not a rule.

Result:

1. The medians of `both`, `joint` and `joint-new` are within 2 points in tests 6 to 10. The value of the joint control is in the bad runs: `joint-new` with all rules on made no wrong move in 25 valid runs. With one rule off it made wrong moves (part 2 below). The separate controllers moved UE2 because of a problem of UE1 in tests 9 and 10.
2. Test 8: the core controller alone is as good as the joint modes. UE2 does not need the handover in this test.
3. Tests 6 and 7: only `joint-new` moved UE2 back to DU2 (5 of 5 runs each). The other modes block DU2 for 300 s.

**`joint-new` with one rule off** (part 2, 5 valid runs each, both UEs good, median and range):

| Rule off | `joint-story` | `radio-then-core` | Effect |
|---|---|---|---|
| none | 91.2 (90.1–94.7) | 93.4 (89.8–94.9) | reference |
| `E2E_SHARE_DU` | 69.6 (38.0–93.0) | 93.4 (89.8–94.9) | `joint-story`: UE2 makes 1 to 4 handovers (2 with the rule), 1 run with 2 lost links of UE2 |
| `E2E_EARLY_HO` | 91.2 (88.9–91.8) | 88.3 (86.9–90.5) | `radio-then-core`: 5 points lower |
| `E2E_FAST_PSA` | 91.2 (90.6–92.4) | 93.4 (92.7–95.6) | `joint-story`: longest outage of UE2 2190 ms (median) against 570 ms |
| `E2E_NOISE_BLOCK` | 93.0 (91.8–96.5) | 93.4 (89.1–95.6) | `joint-story`: UE2 stays on DU1 to the end (5 of 5). With the rule it goes back to DU2 at 141 s. The KPI does not change, because DU1 is also good for UE2. In `radio-then-core` the noise does not end, so no effect is possible |
| `E2E_ECHO_RETURN` | 93.6 (92.4–94.2) | 92.7 (90.5–95.6) | return of UE2 to PSA-A at 150 to 158 s against 152 to 154 s (`joint-story`), 131 to 136 s against 131 to 134 s (`radio-then-core`). No effect measured: the probe gives the same time |
| `E2E_RADIO_C3` | 93.0 (90.6–93.6) | 93.4 (89.8–96.4) | no effect on the KPI. But the rule came 1 s too late in 2 runs with `E2E_SHARE_DU` off (below) |

Error of `E2E_RADIO_C3` (found on 15 Dec, repaired): in `joint-story-joint-new-20261215-062704` and `-072435` (both with `E2E_SHARE_DU=off`) UE2 lost its link at about 75 s ("max RETX reached on SRB 1" in `ue2.log`). C3 asked for a PSA change of UE2 2.3 s later and a return 3 s after that. Both were not confirmed, and PSA-B was blocked for 30 s. Cause: C3 moves after 2 windows without replies (`c3_windows`, `Core/ctrl/config.py`), but `E2E_RADIO_C3` saw a lost link only after 2 s without a row of UE2 (`LOST_S`, `Joint/ctrl/handover.py`). The last row before the loss still had a UL SNR of 14.9 dB, above the limit of 10 dB. Thus C3 came 1 s before the hold. With all rules on, this case did not occur in the batch.

Repair, step 1: `LOST_S` = 1 s. In 106 `joint-new` runs of the batch no second of UE2 was missing in `ran.csv`, except at a lost link. Offline replay (`Joint/ctrl/test/replay_joint.py`) of all 210 `joint` and `joint-new` runs since 13 Dec 19:50, old code (git bc9fee9) against new code, with the same empty noise input for both: 208 runs identical, and in the 2 runs above the C3 move and its return are gone. The replay cannot use the noise of the DUs, because a run folder keeps only the last `nrL1_stats.log`. Thus the noise rule is checked here with "no noise value" only.

Lab test of step 1 (timeline `c3-link-lost`, 15 Dec 10:53 to 11:08, 5 runs, all invalid: rt 0.90 when UE2 connected again at 60 s): C3 moved UE2 1.5 to 2.3 s after the loss in each run, while rt was still 0.986 or more. Step 1 was not enough. Cause: the rows of UE2 stop only if UE2 finds another cell at once (the xApp then loses its UE number). Without a cell the DU keeps UE2 until its UL failure timer ends (about 35 s; `UL_FAILURE_TIMEOUT`, `UL_FAILURE_REQ_GRACE` in OAI `gNB_scheduler_primitives.c`). The rows go on with the last SNR (about 33 dB), because `pusch_pc.avg_snr` changes only with a received PUSCH (`nr_mac_signal_dtx` changes only `tpc_in_flight`), and with 0 UL Mbit/s. The DU still gave UE2 585 to 610 UL PRBs per second (grants without an answer).

Repair, step 2: `E2E_RADIO_C3` also holds C3 while the newest row of UE2 on its serving DU has 0 UL Mbit/s (`ul_mbps_raw` in `radio_inputs.py`). UE2 sends one packet each 10 ms, so a second without UL data means a lost uplink. A fault of a PSA does not stop the UL of UE2. Inside the timelines of 107 `joint-new` runs of the batch 5 of 15 883 rows of UE2 had 0 UL Mbit/s: the lost link of `-062704`, and 4 rows of the old DU in the second after a handover of UE2 (not the serving DU, so not used). Unit tests: `Joint/ctrl/test/test_ue2_bad.py` (6 cases). Replay of 215 runs (the 210 above and the 5 lab runs), git bc9fee9 against steps 1 and 2: inside the timelines only 7 runs differ, the 5 lab runs and the 2 runs above. In each of them the C3 move of UE2 is gone. 70 runs differ after the end of the timeline only, where the traffic has stopped and the old code asked for a C3 move in the replay. The lab runs never made such a move (0 of 151 `joint-new` runs), because the lab stops the controller earlier. Lab test of step 2 (timeline `c3-link-lost` without the return of the links, end at 70 s; 15 Dec 11:27 to 11:34): 3 of 3 runs valid (rt 0.987, 0.985, 0.981). UE2 lost its link at 40.6 s in each run. No PSA change of UE2: C3 was held from 41.6 to 42.3 s until the end (29 to 30 s, "C3 met, but no UL data of UE2"). Replay of the same runs with git bc9fee9: C3 moves UE2 at the same second and returns 4 s later, so each run created the case. Without the return of the links rt stayed at 0.98 or more: this supports the hypothesis that the new connection of UE2 caused the rt of 0.90 in the first version.

Repair of the runner: `n9_del` (`Core/exp/lib/n9delay.sh`) did not check the result of `tc qdisc del`. In `joint-story-joint-new-20261215-045725` the delay stayed on the PSA-A end after the run (V12 FAIL). Now `n9_del` checks each end, tries a second time, and returns 1 if a delay stays. The cause of the failed removal is not known. Checks: offline test with a stand-in for `tc` (removal, nothing to remove, one failure then success, two failures: all as expected), and one lab run `t3-psa-slow-joint-new-20261215-110832` (valid, V12 PASS, no message of `n9_del`).

Limits:

- 5 runs per mode. The difference between two runs of the same mode is often larger than the difference between the joint modes and `both`.
- Part 2 has two timelines only. A rule without effect there can have an effect in other cases.
- A sudden step of 5 dB can break the link before a rule can act (test 10, 1 run; test 2, first version).

### 5.2 Batch of 16 and 17 Dec: `joint-new`, `joint-new-a2`, `joint-ml-a2`

`Joint/exp/batch.sh`, 16 Dec 23:32 to 17 Dec 09:50 (rounds 1 to 3 of 4, stopped by `END_BY`), git f6c1398 with the uncommitted modes of git 52d600a. On 17 Dec: 6 runs of `ml-r05` in `joint-ml-a2` (test of the OMP fix, below) and 4 runs to fill the gaps (11:55 to 12:11). 14 timelines: tests 2 and 6 to 10, `joint-story`, `radio-then-core` and the random timelines `ml-r05`, `ml-r13`, `ml-r18`, `ml-r20`, `ml-r29`, `ml-r30` (the test timelines of the ML split; the lab model also learned on them, phase 7 note, section 11.3). `joint-ml-a2` = `joint-new-a2` with the advice of the ML model (phase 7 note, section 11).

Programs: this batch used the CU and the UE program of the lab (`SRB1_LIMIT_MS=0`, `UE_FIX=0`), in all modes. Sections 5.1 and 5.3 used the variant programs (CU with the SRB1 limit of 100 ms, `UE_FIX=1`). Thus compare the modes inside this section only, not its values with those of sections 5.1 and 5.3.

Validity: `joint-new` 41 of 47 runs valid, `joint-new-a2` 42 of 54, `joint-ml-a2` 46 of 75. Causes: rt below 0.98 (V6) 23 (20 in `joint-ml-a2`), V14 14, no neighbour cell in the report at the start 10.

rt of `joint-ml-a2`: 19 of its 20 V6 fails were in the first 10 s rt window, which holds the start of the ML advisor. Mean of the first window: 0.9805 against 0.9899 in `joint-new`. After it, the lowest rt was the same in both modes (0.985). Cause: the start of the advisor (`import lightgbm`, `numpy`) used 2.7 s CPU in 0.4 s, because libgomp starts one thread per CPU that spin-waits (GNU libgomp manual, `OMP_NUM_THREADS`, `OMP_WAIT_POLICY`, `GOMP_SPINCOUNT`). With `OMP_NUM_THREADS=1`: 0.36 s CPU, the same forecasts (`ML/live/shadow.py` predicts with `num_threads=1`). Fix in the runner (git 52d600a). Lab test of 17 Dec (`ml-r05`, 6 runs): no V6 fail (before: 6 of 8), first window 0.987 to 0.992.

**Both UEs good** (%, mean of the valid runs; 3 runs each, except `ml-r05`: 2 in `joint-new`, 7 in `joint-ml-a2`):

| Timeline | `joint-new` | `joint-new-a2` | `joint-ml-a2` |
|---|---|---|---|
| `joint-story` | 92.6 | 92.8 | 92.4 |
| `ml-r05` | 94.3 | 93.5 | 94.4 |
| `ml-r13` | 82.9 | 89.8 | 89.4 |
| `ml-r18` | 98.8 | 98.2 | 96.2 |
| `ml-r20` | 97.5 | 97.0 | 96.4 |
| `ml-r29` | 97.6 | 97.4 | 97.6 |
| `ml-r30` | 96.4 | 97.3 | 96.9 |
| `radio-then-core` | 94.7 | 94.9 | 93.7 |
| 10 cell and PSA-A full | 82.5 | 88.2 | 90.3 |
| 2 uplink breaks | 95.4 | 96.3 | 97.1 |
| 6 core, then radio | 94.0 | 95.1 | 96.6 |
| 7 both at once | 96.9 | 95.0 | 94.8 |
| 8 core during a handover | 96.6 | 96.3 | 96.1 |
| 9 UE1 walks, PSA-A full | 95.9 | 97.3 | 97.0 |
| **Mean of the 14 timelines** | **94.0** | **94.9** | **94.9** |

Other KPIs (mean of the 14 timelines): UE2 UL within 10 ms 88.2, 88.6 and 88.3 %; UE2 DL within 10 ms 98.5 % in each mode; longest outage of UE2 539, 514 and 499 ms; UE1 loss 0.55 to 0.56 %. No lost link in a valid run of `joint-new-a2` or `joint-ml-a2`.

Result:

1. a2 against `joint-new`: +0.9 points, better in 8 of 14 timelines. Most of the gain is in `ml-r13` (+6.9) and test 10 (+5.7), where the UL of the serving cell gets worse fast. Test 7 is 1.9 points lower. The other differences are inside the spread of the runs (median standard deviation 1.2 points in one timeline and mode).
2. ML on top of a2: -0.03 points, better in 5 of 14 timelines, all differences within 2 points. Details: phase 7 note, section 11.
3. Decision (Ali, 17 Dec): a2 on by default in `joint-new` and `joint-ml` (section 3.8).

### 5.3 Final batch of 17 and 18 Dec: all modes, one code version

`Joint/exp/batch.sh`, 17 Dec 12:36 to 18 Dec 09:21, git 9024600 for all runs. 14 timelines (as section 5.2), 7 modes, 3 rounds. `joint-new` and `joint-ml` have a2 (they have the same switches as `joint-new-a2` and `joint-ml-a2` in section 5.2). `joint` does not have the new rules and a2.

Programs: the CU with the SRB1 limit of 100 ms and the UE with `oai-ue-dl-type-order.patch`, as in section 5.1 and not as in section 5.2. The defaults of the runner are the lab programs, so the two settings must be in the command:

```bash
tools/build-cu-variant.sh oai-cu-srb1-sn-log.patch oai-cu-srb1-reorder-limit.patch srb1limit
TARGET=nr-uesoftmodem tools/build-cu-variant.sh oai-ue-dl-type-order.patch uefix
cp ML/timelines/ml-r*.txt Joint/exp/scenarios/      # the copies of the random timelines are not in git
sudo -v && sudo env END_BY="2026-12-18 11:30" UE_FIX=1 SRB1_LIMIT_MS=100 ROUNDS=3 MODES="none ran core both joint joint-new joint-ml" \
  TESTS="t6-core-then-radio t7-both-at-once ml-r20 joint-story radio-then-core t2-uplink-breaks ml-r05 ml-r13 ml-r18 ml-r29 ml-r30 t8-core-in-handover t9-walk-psa-full t10-cell-and-psa-full" \
  Joint/exp/batch.sh
```

Tables of this section: `python3 -I tools/analysis/joint_tables.py 5.3` (also `5.1`, `5.2`).

Validity: 338 runs, 293 valid. Each timeline has 3 valid runs in each mode, but `joint-story` in `both` has 2 (3 invalid tries in round 1). Causes of the 45 invalid runs: no neighbour cell in the report at the start 23, V14 18, rt below 0.98 (V6) 2, V6 and V14 1, xApp stopped 1. No run of `joint-ml` failed V6 (48 runs), so the fix `OMP_NUM_THREADS=1` works.

**Both UEs good** (%, mean of the valid runs):

| Timeline | `none` | `ran` | `core` | `both` | `joint` | `joint-new` | `joint-ml` |
|---|---|---|---|---|---|---|---|
| `joint-story` | 48.0 | 55.9 | 75.0 | 92.1 | 88.3 | 93.6 | 92.8 |
| `ml-r05` | 71.6 | 68.9 | 82.5 | 94.0 | 93.0 | 94.0 | 92.9 |
| `ml-r13` | 89.6 | 89.0 | 90.0 | 89.6 | 87.1 | 91.7 | 90.6 |
| `ml-r18` | 89.8 | 88.2 | 89.6 | 96.9 | 96.7 | 97.8 | 97.2 |
| `ml-r20` | 91.6 | 95.5 | 86.2 | 96.4 | 95.5 | 96.4 | 96.4 |
| `ml-r29` | 82.2 | 81.6 | 97.2 | 97.4 | 97.2 | 97.4 | 97.6 |
| `ml-r30` | 85.3 | 86.4 | 68.0 | 98.0 | 97.1 | 97.1 | 96.4 |
| `radio-then-core` | 47.9 | 62.1 | 55.0 | 89.0 | 85.9 | 91.9 | 67.4 |
| 10 cell and PSA-A full | 34.2 | 68.9 | 40.3 | 90.1 | 90.1 | 89.2 | 90.4 |
| 2 uplink breaks | 74.3 | 94.9 | 82.0 | 95.7 | 96.0 | 95.7 | 95.7 |
| 6 core, then radio | 45.5 | 56.0 | 71.7 | 93.8 | 94.9 | 94.1 | 96.2 |
| 7 both at once | 45.7 | 45.7 | 76.6 | 95.6 | 94.8 | 95.8 | 95.6 |
| 8 core during a handover | 50.4 | 61.9 | 69.3 | 95.8 | 94.0 | 95.6 | 76.9 |
| 9 UE1 walks, PSA-A full | 68.2 | 56.1 | 86.7 | 81.8 | 88.1 | 96.4 | 97.2 |
| **Mean of the 14 timelines** | **66.0** | **72.2** | **76.5** | **93.3** | **92.8** | **94.8** | **91.7** |
| Mean of the 14 medians | 65.0 | 72.9 | 78.4 | 93.8 | 93.5 | 95.0 | 94.8 |

**Other KPIs** (mean of the 14 timelines; last two rows: per valid run, number of valid runs):

| KPI | `none` | `ran` | `core` | `both` | `joint` | `joint-new` | `joint-ml` |
|---|---|---|---|---|---|---|---|
| UE2 UL within 10 ms, % | 64.2 | 67.5 | 76.3 | 86.5 | 86.3 | 88.4 | 85.6 |
| UE2 DL within 10 ms, % | 83.3 | 81.6 | 97.3 | 97.5 | 98.1 | 98.6 | 96.4 |
| Longest outage of UE2, ms | 6887 | 10702 | 1110 | 2427 | 679 | 480 | 5102 |
| UE1 loss, % | 6.16 | 4.46 | 6.10 | 0.64 | 0.66 | 0.55 | 0.57 |
| PSA changes per run | 0 | 0 | 3.4 | 2.9 | 1.9 | 1.9 | 1.8 |
| Runs with a lost link | 5 | 4 | 5 | 2 | 1 | 0 | 2 |

**The two bad runs of `joint-ml`.** They cause the low mean of `joint-ml`: without them it is 95.0 %. Both are faults of the OAI software and not decisions of the ML advice. The runs are valid, so they stay in the table.

1. `radio-then-core-joint-ml-20261218-043527` (15.3 %): the late handover of UE2 to DU1 at 27.1 s failed. UE2 applied the handover command in the MAC and then, about 0.15 ms later, processed a MIB of the old cell (PCI 1) that was still on its way. `handle_bcch_bch` (`NR_IF_Module.c:116`) writes the PCI of each MIB into the MAC, and `nr_rrc_mac_config_req_mib` (`config_ue.c:1270-1272`) starts the random access only if this PCI is the PCI of the target cell. Thus UE2 synchronized to DU1 but sent no preamble, and T304 ended after 2 s. UE2 then started more than 380 re-establishments at DU2, and DU2 detected no preamble. The cause of this second part is not known. In all kept runs (1519 handovers with a UE log; no script in the repo gives this count) this is the only handover without a random access. In 4 other handovers the late MIB came before the MAC had the handover command, and the random access started normally.
2. `t8-core-in-handover-joint-ml-20261218-080803` (34.6 %): UE2 lost its link at 30.6 s, 0.6 s after the step of the path loss ("max RETX reached on SRB 1"). The controller had not made a move yet. UE2 made a re-establishment at DU1. After it, the UL HARQ processes of DU1 and UE2 did not agree (32,242 lines "Unexpected ULSCH HARQ PID" in `du1.log`), and the UL was bad until the handover to DU2 at 112 s. 13 runs of the batch had a re-establishment that the CU accepted (no script in the repo gives this count), and 3 of them had many of these lines: this run, `ml-r30-core-20261217-173724` (26.0 %) and `ml-r30-none-20261218-071631` (90.0 %). The other two are without ML. The cause is not known.

Result:

1. The joint control is better than one controller alone: `joint-new` 94.8 % against 72.2 % (`ran`) and 76.5 % (`core`), and better than each of them in all 14 timelines.
2. `joint-new` is the best mode: +1.5 points against `both` (better in 9 of 14 timelines) and +2.0 points against `joint` (10 of 14). Most of the gain against `both` is in test 9 (+14.6 points). Without test 9 it is +0.5 points. In the bad run of `both` (`t9-walk-psa-full-both-20261218-082803`, 55.1 %) UE2 lost its link at 104.8 s, 0.8 s after UE1 went back to DU1; the cause is not checked. In the bad run of `joint` (`t9-walk-psa-full-joint-20261218-083215`, 74.4 %) the degradation rule moved UE2 to DU1 because UE1 loaded the cell, as in section 5.1. `joint-new` has the rule against it (`E2E_SHARE_DU`).
3. `joint-new` has no lost link in 42 valid runs, the shortest outage of UE2 and the lowest loss of UE1.
4. ML gives no measurable gain on top of `joint-new`: 94.8 against 95.0 % (medians), as in section 5.2. Offline replay with and without the advice: phase 7 note, section 11.3.

Limits: 3 runs per timeline and mode. One bad run changes the mean of the 14 timelines by almost 2 points. The median of the standard deviation in one timeline is 1.4 points in `joint-new`. The differences between `both`, `joint` and `joint-new` outside test 9 are thus small.

## 6. Logging, also for ML

### 6.1 Rules

1. Log each second, also when the controller stays. "No move" is also a training example.
2. Log the same values in all 5 modes. The xApp writes its telemetry also without decisions (`E2E_DECIDE` not set). The core controller has the policy `stay` (`Core/ctrl/config.py`).
3. One clock: all programs run on one host, so all times are host epoch times. Each row can be joined by run and time.
4. An unknown value stays empty. It is never 0.
5. Keep raw values (for example each packet delay). Averages can be made later, raw values cannot.
6. Keep the true cause apart. The timeline tells us which event is active. It is the label for ML and must never be an input of the controller or of the model.
7. Each value has one line in a data dictionary: name, unit, source, period, meaning of empty. The dictionary grows with the code.

### 6.2 What we log

| Group | Values | Period | State |
|---|---|---|---|
| Radio, per UE and cell | RSRP of both cells, UL SNR, MCS, BLER, retransmissions, PRB use, buffers, power headroom, rates, serving DU | 1 s | exists: `ctrl.csv`, `ctrl_state.csv`, `ctrl_decide.csv` |
| Radio, fine | the same MAC and RLC values as they arrive | 10 ms | received (`config.h`, `MAC_INTERVAL`), not saved. Optional: check the effect on rt first |
| UE2 traffic | UL and DL delay of each packet, lost packets | 10 ms | exists: `robot-irtt.json` |
| Probe through PSA-A | as UE2 | 20 ms | exists: `probe-irtt.json`, only in controller modes |
| UE1 traffic | sent, received, lost at the application | 1 s (iperf3) | exists: `ue1-iperf.json`, `ue1-extra-*.json` |
| PSAs, UE1 | packets into each PSA and at the DN | 1 s | exists: `counters.csv` |
| PSAs, UE2 | packets into each PSA | 1 s | exists: `counters.csv` (`rob_psa_a`, `rob_psa_b`) |
| PSA queue | drops and queue length of each PSA link | 1 s | exists: `queue.csv` |
| Core delay | GTP-U echo time for each PSA | 1 s | exists: `echo.csv` |
| Decisions | state of radio and core, rule, action, target, reason, all counts, blocks and timers | 1 s | exists for each controller; joint version new |
| Result of a move | sent, confirmed, failed, time to confirm | per move | exists: decision logs, TI log |
| True cause (label) | type, size, start and end of each event, with real times | per event | exists: `events.csv`, `labels.csv` |
| Lab health | hub rt, valid yes or no, git revision, all settings | 10 s, per run | exists: `rt.txt`, `valid.txt`, `settings.txt` |

The joint runner writes all these files in all modes. `Joint/exp/DATA.md` is the data dictionary. The controller settings are in `controller-settings.txt`.

Cost of the logs: no effect on the real time that we can see. Mean rt 0.989 in P1 (without the queue and echo logs) and 0.989 in the same timeline on 13 Dec (with them), one run each.

### 6.3 Training table

An offline script joins the files of one run to one table: one row per second and UE, with the telemetry, the state and action of the controller, the KPI in the next seconds, and the label in separate columns. It runs after the test, so it does not load the lab. The raw files stay.

Size: about 25 MB per core run and 15 MB per RAN run today, 26 MB for pilot P1 (140 s, both controllers, without the 10 ms radio values), and about 7 GB for 250 runs. The disk has about 750 GB free.

### 6.4 Limits for ML that we must plan for now

1. **Amount of data.** 10 tests x 5 modes x 5 runs x about 150 s is about 37 500 rows per UE. A published traffic steering xApp with deep RL used more than 40 million data points from a simulator (arXiv 2209.14171, value from a search summary, to be checked in the paper). Thus small models are realistic first candidates, for example a decision tree that names the cause (radio, core, both, none). Deep RL is not realistic with this amount.
2. **Fixed times.** Our timelines have fixed steps, often at 20 s. A model can learn the clock and not the network. Thus the training set needs extra timelines with random start times, sizes and orders.
3. **Few kinds of actions.** A rule-based controller makes the same move in the same situation. The logs then do not show what another action does. The 5 modes give some variety. Offline RL has this problem in general: actions that the data does not contain are not reliable (survey, arXiv 2608.14877, from a search summary). Similar work trains handover policies offline on logs of rule-based controllers (HONOR, IFIP Networking 2026; 2OffRAN, TU Dresden; to be read).
4. **Split by run.** Rows of one run are almost equal to each other. Training and test data must come from different runs, and better from different timelines. Keep some random timelines only for the final test.
5. **Only valid runs** go into the training set.

## 7. Pilots (12 and 13 Dec, all passed)

Scripts: `Joint/pilots/`. Runs: `results/joint-pilots/`.

| # | Question | Result |
|---|---|---|
| P1 | Does the lab keep real time with both controllers, ULCL, all flows, the probe and all logs? | Yes: rt 0.986 or more, both decision logs complete for 140 s. The extra 5 Mbit/s upload of UE2 in S4b was off; with that load 12 of 14 earlier runs were below 0.98 (`notes/ran-ts-comparison.md` section 8) |
| P2 | Does a handover keep the session and the PSA? | Yes: 2 handovers, same UE IP address, no packet of UE2 on PSA-A, no PFCP session change. Longest gap 180 ms and 114 ms. The PSA was fixed by configuration, not set by a TI request: test 6 checks that case |
| P3 | Does the GTP-U echo show the core delay? | Yes: with 10 ms N9 delay the echo time of PSA-A rose by 10.00 ms, PSA-B did not change, UE traffic had no effect (0.01 ms), 0 of 2000 echoes lost |
| P4 (13 Dec, 2 runs) | Does the CU stay passive with `A3_MARGIN=60`? | Yes: DU2 was 8 dB or more stronger for UE1 for 60 s (up to 21 dB), no handover. rt 0.989 or more |

P1 to P3: one run each.

P4 also shows the harm of a UE in the wrong cell. UE1 walks to the cell of UE2 and is not moved. With an upload of 1 Mbit/s of UE1, UE2 (it does not move) lost its link at 76 s. Without the upload it kept the link. Last 15 s, with / without upload: UL SNR of UE2 14 / 33 dB, UL within 10 ms 1 / 98 %. One run each. This is the case of test 9.

P3: the rise is 10 ms and not 20 ms because the delay filter matches destination port 2152 only (`Core/exp/lib/n9delay.sh`, `n9_set`) and the reply goes to the source port of the request (`upstream/gtp5g/src/gtpu/encap.c:164`).

## 8. Joint runner (13 Dec)

`Joint/exp/joint-run.sh <timeline>`, modes `none`, `ran`, `core`, `both`, `joint`, `joint-new`. Timelines: `Joint/exp/scenarios/`. Usage: header of the script.

- It plays radio and core events in one timeline. It uses the functions of the core runner and of the pilots without a change.
- Checks: V1 to V15 of the core runner, with the radio checks replaced: J1 xApp ran to the end, J2 handovers as commanded and none by the CU itself, J3 PSA changes only in the correct modes, J4 logs complete, J5 traffic results and events complete. A UE that loses its link is a result, not an invalid run.
- KPIs: `results/joint/summary.csv`, one row per run. "Both good" is stricter than in phase 5: it also needs the DL of UE2 and the loss of UE1 from the UE to the DN.
- `Joint/exp/batch.sh` runs several timelines and modes in rounds until an end time, for example over night, and stops the lab and the core at the end.
- Done (13 Dec, all valid): `idle` in mode `both`, `radio-then-core` in all five modes.

## 9. Order of work

1. Done: results of the core batch of 12 Dec. The reaction stays at 3 s (`notes/phase5-fast-reaction-2s.md`, proposal).
2. Done: pilots P1 to P4.
3. Done: joint runner and logging, with the data dictionary, one run in each of the five modes.
4. Done: copy of the radio rules, echo rule, joint control loop (sections 3.4, 3.5).
5. Done: joint controller, one pilot run of each test (tests 6 to 10: 14 Dec).
6. Comparison batch (`Joint/exp/batch.sh`). Done: tests 6 to 10 and the runs with one rule off (14 and 15 Dec, section 5.1). The batch of tests 1 to 5 (13 Dec 22:27 to 14 Dec 08:31, all 6 modes, 151 of 170 runs valid, git 7782475 with uncommitted changes, programs of the lab) is not evaluated in this note. Its rows are in `results/joint/summary.csv`. Do not average it with sections 5.1 to 5.3: the rules and the programs are older. Runs of mode `joint-new` before 13 Dec 19:50 have the rules of section 3.6 only and must not be averaged with the later ones. Random timelines for the ML data.
7. Done: study of the logs, choice of the ML model, mode `joint-ml` (phase 7 note).
8. Done: C3 for UE1 and a2 (section 3.8), batch of 16 and 17 Dec (section 5.2).
9. Done: final batch of 17 and 18 Dec, all modes (section 5.3).

## 10. Open decisions (Ali)

1. The order details of section 3.5 (proposal).
2. Save the 10 ms radio values or not, after the check of rt (section 6.2).
3. Number of random timelines for the ML data (section 6.4).
4. How to present the echo rate in the thesis (section 11).
5. The new rules of sections 3.6 and 3.7: on by default in mode `joint` after a good lab run, or not.
6. `E2E_ECHO_RETURN`: keep it or remove it. No benefit measured in section 5.1.
7. `E2E_RADIO_C3`: a lab test with a new timeline, or a safety rule with the replay of section 3.7 as its check.
8. Decided 17 Dec (Ali): a2 on by default in `joint-new` and `joint-ml` (section 3.8).

## 11. Relation to the standards

The two actions use standard procedures. The joint controller itself, its link to the xApp and the rate of the echo are our own design. Checked in the specification text: TS 23.501 V17.10.0, TS 29.281 V18.2.0, TS 38.401 V17.4.0 (ETSI copies), and on 13 Dec TS 28.535 and TS 28.567 V20.1.0. The earlier statement "no such function found in 3GPP" was wrong. Not checked in the specification text: the O-RAN documents.

| Part | Standard | Our lab |
|---|---|---|
| PSA change | TS 23.501 clause 5.6.7: an AF requests another route, through the NEF if it has no direct access | Same procedure. free5GC needed 5 patches (ADR-001 section 4) |
| Handover between two DUs | TS 38.401 clause 8.2.1.1: messages between the CU, the two DUs and the UE only, no core function in the procedure | Same procedure, OAI |
| Handover command from the xApp | O-RAN, not 3GPP: E2 service model RAN Control (E2SM-RC), connected mode mobility | Same service model, FlexRIC |
| Joint controller to xApp | O-RAN: the non-real-time RIC sends A1 policies (for example "prefer" or "forbid" a cell), and the xApp decides | **Own design**: direct command through a local pipe |
| One controller for RAN and core | TS 28.535 clause 4.2.6: a control loop over several domains must coordinate with the loops of the 5GC and of the NG-RAN. TS 28.567 V20.1.0 clause 5.4.1.3 recommends hierarchical coordination with distributed execution, and warns that coordination and execution in one loop give this loop too much responsibility | **Own design**: one controller decides both. The thesis must give the reason: one move at a time needs one decision point, and the lab has only 2 UEs. The xApp and the core functions still carry out the moves |
| Core delay by GTP-U echo | TS 23.501 clause 5.33.3.3: the UPF measures the echo round trip and reports to the SMF, and possibly to the AF | Same method, but our own program sends the echo, and the controller reads the result directly. free5GC has no QoS monitoring |
| Rate of the echo | TS 29.281 clause 7.2.1: not more often than every 60 s on each path | **Not conformant**: we need about 1 per second |

The echo rate is the only point found that breaks a rule of a specification. The standard way to get a fast value is the QoS monitoring per QoS flow with marked GTP-U packets (TS 23.501 clause 5.33.3.2), which free5GC does not have. Proposal: describe the echo in the thesis as a replacement for this function.
