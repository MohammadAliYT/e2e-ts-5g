# Phase 6: joint RAN and core controller (design note)

Status: 12 Dec 2026. The three pilots passed (section 7). No controller code yet. "(Ali)" = decided by Ali on 12 Dec. "(proposal)" = needs a decision from Ali. "Hypothesis" = not verified; the check is named.

Abbreviations: AF = application function, AMF = access and mobility management function, BLER = block error rate, CU = central unit, DL = downlink, DN = data network, DU = distributed unit, GTP-U = GPRS tunnelling protocol, user plane, KPI = key performance indicator, MCS = modulation and coding scheme, ML = machine learning, N3 = link between the RAN and a UPF, N6 = link between a PSA and the DN, N9 = link between two UPFs, NEF = network exposure function, PCF = policy control function, PRB = physical resource block, PSA = PDU session anchor, RAN = radio access network, RIC = RAN intelligent controller, RL = reinforcement learning, RSRP = reference signal received power, rt = real-time factor of the RFsim hub, SMF = session management function, SNR = signal-to-noise ratio, TI = traffic influence, UDR = unified data repository, UE = user equipment, UL = uplink, ULCL = uplink classifier, UPF = user plane function, xApp = application on the RIC.

Names: UE1 = video-like upload (5QI 4, "cam" in the code). UE2 = one small packet every 10 ms, deadline 10 ms (5QI 82, "rob" in the code). PSA-A and PSA-B are the two core exits.

## 1. Goal and decisions

1. Part 3 of the thesis: one rule-based (heuristic) controller that reacts correctly when the RAN fails alone, the core fails alone, or both fail in different orders (Ali).
2. The circumstances are mobility, uplink degradation, load and congestion (Ali).
3. No prediction model in this controller (Ali). ML is a possible later step. It is trained on the logs of this phase. The model is chosen after we know the data (Ali).
4. Logging has a high priority: record as much useful telemetry as the lab can carry, and document each value (Ali; section 6).
5. The tests are the 10 cases of section 4, in the 5 modes of section 5 (Ali).
6. The joint controller makes both decisions, the handover and the exit change. The xApp and the core functions only carry them out (Ali; section 3.3).

## 2. Why two separate controllers are not enough

1. Rule C1 (delay) uses the delay of UE2 over the whole path, radio included. It cannot see if the radio or the core is the cause. Offline replay of C1 on RAN runs in which the core path was constant, so each move is wrong:

   | Runs (6 Dec, 9 Dec) | Runs in which C1 moves UE2 |
   |---|---|
   | S4b, no handover | 4 of 4 (rt 0.975 to 0.979, below the limit 0.98: indicative only) |
   | S4b, RAN controller on | 1 of 5 valid runs (2 of 7 with the 2 runs below rt 0.98) |
   | S1, RAN controller or Set-1 | 3 of 10 |
   | `idle`, cross links 10 dB, UE1 8 Mbit/s | 1 of 1 |

   Method: minimum rule with 3 windows; the reference is the first 10 s (S4b, S1) or 20 s (`idle`). The replay scripts are not in the repo yet. More results, also with a 2 s reaction: `notes/phase5-fast-reaction-2s.md`.
2. Hypothesis: the core controller then moves UE2 back and forth, because rule C4 (return) sees that PSA-A is good after 10 s. Check: the mode "both separately" in test 2. In pilot P1 (one run) no wrong exit move happened, but C1 counted 3 bad seconds in a row at 9 to 11 s. It did not move UE2 only because of the calibration of the first 20 s.
3. The radio values alone do not give the cause. In the S4b runs with the UE2 flow, the UL SNR was below 12 dB in 792 of 796 bad seconds of UE2, but also in 611 of 1709 good seconds. Thus the controller also needs the delay of the core alone (section 3.2).

## 3. Controller

### 3.1 Logic

| | Core OK | Core BAD (exit slow, full or broken) |
|---|---|---|
| **Radio OK** | stay | change the exit |
| **Radio BAD** | change the cell | change the cell first, then the exit |

```text
every 1 s, for UE2 first, then UE1:
    if a move is running:             wait for its result
    else if radio BAD, better cell:   handover
    else if core BAD, better exit:    change the exit
    else:                             stay (UE2 late with radio and core OK: log it)
after each handover: clear the "UE2 is late" count and check again

exit of UE2 slow = UE2 is late (as C1)  AND  the echo time of its exit is high
```

- Radio before core: our choice. Reason: without a radio link no exit helps. Tests 5 and 7 check it.
- UE2 before UE1, and one move at a time: as in the core controller (`Core/ctrl/decide/__init__.py`, `run`). Exception, as today: if UE1 fills the exit of UE2, UE1 moves first.
- The count is cleared after a handover because the handover interrupts the traffic: longest ping gap (median run) 0.2 s for UE1 in S4 and 1.1 s for UE2 in S4b (`notes/RAN-Only-TS.md` section 6.2). Hypothesis: this gap can trigger C1. Result of the check: in S1, C1 triggers 1 to 3 s after the handover request, so it helps to clear the count.
- To clear the count is not sufficient. In the valid S4b runs C1 triggers 1 to 4 s before the handover request. In pilot P2 the UL of UE2 was late from 2 s before the first handover command until 1 s after it. Thus the echo condition (proposal): UE2 leaves an exit for delay only if the echo time of this exit is high. Start value: 2 ms above the reference of the first 20 s (in P3 the echo time without added delay was never above 0.4 ms). Hypothesis: the wrong moves stop. Check: test 2 with the echo active; the echo stays normal and UE2 keeps its exit.
- "Better exit" for UE2 includes "not full". Today C1 checks only the block of PSA-B (`Core/ctrl/decide/rules.py`, `robot`). In run `e-ue2-into-full-b-ctrl-min-20261209-213028` UE2 moved to a full PSA-B and was late for about 6 s instead of 3 s.

### 3.2 How the controller finds the state

| State | Rule | Input | Exists |
|---|---|---|---|
| Radio BAD, better cell | coverage rule and degradation rule of the xApp, copied into the joint controller | RSRP of both cells, UL SNR (`ran.csv` of the xApp) | rules yes (`Controller/xapp/e2e_ctrl/decide/policy.c`, `coverage`, `degradation`), copy no |
| Exit slow | the core delay of the exit is clearly higher than its normal value and than the other exit | GTP-U echo from the I-UPF to each PSA | tool yes (`Joint/pilots/gtpu_echo.py`, P3 passed), in the controller no |
| Exit full | C2: less than 95 % of the UE1 packets that enter the exit arrive at the DN | packet counters | yes (`rules.py`, `_camera`) |
| Exit broken | packets enter the exit, none arrive at the DN, 2 windows | packet counters | partly: UE2 has no counter at the PSA input |

Limits:

- The echo goes over N9 only. It does not see a queue on N6. In P3 with a full PSA-A the echo time stayed at 0.08 ms, while the median UL delay of UE2 rose from 4.6 to 76.6 ms. C2 covers that case if UE1 fills the exit.
- A good UL SNR does not prove a good radio. In P1 UE2 had 26 to 31 dB on DU2 in the first 20 s, but only 61 % of its UL packets were on time (94 % later on DU1). Hypothesis: interference from the upload of UE1 in the other cell. Check: test 2 without the upload of UE1.
- The medians of the xApp react late. In P2 the UL BLER median rose about 2 s after UE2 became late. They cannot protect UE2 from a wrong exit move in time.

### 3.3 Structure (Ali)

```text
                 JOINT CONTROLLER (decides)
                /                          \
     handover: "ho <UE> <DU>"        exit change: TI request
               |                            |
     xApp -> RIC -> CU           NEF -> UDR -> PCF -> SMF -> UPFs
```

- The joint controller is an extension of `Core/ctrl` (Python). The snapshot format already has fields for a RAN layer (`Core/ctrl/snapshot.py`).
- Handover: it writes the command to the pipe of the xApp (`act/cmd_fifo.h`). The xApp runs without its own decisions (no `E2E_DECIDE`) and still writes the radio values to `ran.csv` each second (`loop/tick.c`, `close_window`). P2 showed this: two commands, both confirmed after 1.0 s. Hypothesis: the xApp needs no code change. Check: the first joint run.
- Exit change: TI request to the NEF, as today (`Core/ctrl/act.py`). The NEF writes it to the UDR (nef `ti.go:128`), the UDR notifies the PCF, the PCF notifies the SMF (pcf `notifier.go:47`, `:205`), and the SMF changes the UPFs (smf `notifier.go:121`, `:130`).
- The rules of the xApp move into the joint controller: coverage, degradation, the block of a degraded cell (`policy.c`), the 10 s hold and the block after a failed handover (`stability.c`, `stab_check`). For a piped command the xApp itself checks only a pending handover and a 5 s pause (`act.c`, `check`). Check of the copy: replay of the old RAN runs; each decision must be the same as in `ctrl_decide.csv`.
- Cost: the xApp reads the commands once per second (`loop/tick.c`, `act_run_commands`), so a handover can start up to about 1 s later than today.
- `E2E_HOLD_S` and `E2E_FAIL_BLOCK_S` exist in both controllers with the same name (xApp `config.h`, `Core/ctrl/config.py`). The joint controller needs separate names for the radio values and the core values.

## 4. Tests (Ali)

| # | Event | Expected result | The pilot proves it wrong if |
|---|---|---|---|
| 1 | A UE walks to the other cell | handover only | an exit move happens |
| 2 | The uplink of a cell breaks | handover only | an exit move happens |
| 3 | PSA-A gets slow | UE2 changes the exit only | a handover happens |
| 4 | PSA-A gets full | UE1 changes the exit only | a handover happens, or UE2 moves |
| 5 | Radio first, core 30 s later | handover, then exit move | the exit move is missing or comes first |
| 6 | Core first, radio 30 s later | exit move, then handover; UE2 keeps its exit | UE2 loses its exit at the handover |
| 7 | Both at the same time | handover first, then exit move | more than one handover and one exit move |
| 8 | The core fails during a handover | the handover ends, then one exit move | the handover fails, or two exit moves |
| 9 | UE1 walks into the cell of UE2 while the exit of UE1 is full | both moves for UE1, UE2 not harmed | the on-time share of UE2 falls after UE1 arrives |
| 10 | The load of UE1 fills its cell and its exit | exit move only | a handover happens, or the exit move does not help |

- Each test also has a recovery phase: one side gets good again, then the other. The controller must not move back and forth.
- Tests 1 to 4 use events that exist (`tools/scenarios/`, `Core/exp/scenarios/`). Tests 5 to 10 are new combinations; all expected results are hypotheses until the pilot.
- Test 10: a load handover lowers the UL total by 23 % to 68 % in this lab (S3, `notes/RAN-Only-TS.md` section 6.2). To fill a cell within the real-time limit, S3 lowered the capacity of DU1 with UL noise.
- Candidate for later: bad radio, no better cell, PSA-A 4 ms slower. An exit move can then help UE2 although the radio is the main problem. Estimate from S4b data (fixed shift of 4 ms, UL SNR 10 to 11 dB): on time 65 % UL and 62 % DL on PSA-A, 87 % UL and 99 % DL on PSA-B.

First result for the order of test 5 (pilot P1, mode "both separately", one run): UL degradation from 20 s, handover of UE2 at 44 s; PSA-A slow from 80 s, exit move at 83 s; return at 131 s. Two separate controllers were sufficient in this run. The joint logic must show its value in the harder cases.

## 5. Comparison

Modes (Ali): no control; RAN controller only; core controller only; both separately; joint. "Both separately" is the most important baseline: the difference to "joint" is the value of the joint logic.

KPIs:

- UE2: share within 10 ms (UL, DL), longest outage.
- UE1: delivered rate and loss from UE1 to the DN. The present KPI counts only the loss between the PSA and the DN (`notes/phase5-stage5-two-flow.md` section 7). It does not see a radio loss, so it is not sufficient here.
- Both: share of the seconds in which both UEs meet their target; connection kept; handovers, exit moves, wrong moves, moves back and forth; reaction time from the event to the confirmed move.

Open point (decision needed): the A3 setting of the modes without the RAN controller. With `A3_MODE=none` the UE reports no neighbour cell (`tools/scenario.sh`, comment in `run_one`), so the logs of these modes have no neighbour RSRP. With `A3_MODE=report` the values exist, but the CU makes a handover by itself if the other cell is 8 dB stronger, or on each A3 report if no RIC subscription exists (`notes/ran-ts-test-plan.md` section 7.4 item 10).

## 6. Logging, also for ML

### 6.1 Rules

1. Log each second, also when the controller stays. "No move" is also a training example.
2. Log the same values in all 5 modes. The xApp writes its telemetry also without decisions (`E2E_DECIDE` not set). The core controller has the policy `stay` (`Core/ctrl/config.py`).
3. One clock: all programs run on one host, so all times are host epoch times. Each row can be joined by run and time.
4. An unknown value stays empty. It is never 0.
5. Keep raw values (for example each packet delay). Averages can be made later, raw values cannot.
6. Keep the true cause apart. The timeline tells us which event is active. It is the label for ML and must never be an input of the controller or of the model.
7. Each value has one line in a data dictionary: name, unit, source, period, meaning of empty. The dictionary grows with the code.

### 6.2 What we log and what is missing

| Group | Values | Period | State |
|---|---|---|---|
| Radio, per UE and cell | RSRP of both cells, UL SNR, MCS, BLER, retransmissions, PRB use, buffers, power headroom, rates, serving DU | 1 s | exists: `ctrl.csv`, `ctrl_state.csv`, `ctrl_decide.csv` |
| Radio, fine | the same MAC and RLC values as they arrive | 10 ms | received (`config.h`, `MAC_INTERVAL`), not saved. Optional: check the effect on rt first |
| UE2 traffic | UL and DL delay of each packet, lost packets | 10 ms | exists: `robot-irtt.json` |
| Probe through PSA-A | as UE2 | 20 ms | exists: `probe-irtt.json`, only in controller modes |
| UE1 traffic | sent, received, lost at the application | 1 s (iperf3) | main stream is saved in `results/traffic/`, not in the run folder: copy it |
| Exits, UE1 | packets into each PSA and at the DN | 1 s | exists: `counters.csv` |
| Exits, UE2 | packets into each PSA | 1 s | **missing** (only at the DN) |
| Exit queue | drops and queue length of each exit link | 1 s | **missing** (only at timeline steps, `rate-steps.txt`) |
| Core delay | GTP-U echo time for each exit | 1 s or less | tool exists (`gtpu_echo.py`), **not in the runner** |
| Decisions | state of radio and core, rule, action, target, reason, all counts, blocks and timers | 1 s | exists for each controller; joint version new |
| Result of a move | sent, confirmed, failed, time to confirm | per move | exists: decision logs, TI log |
| True cause (label) | type, size, start and end of each event, with real times | per event | exists as text: `timeline.log`; needs a table |
| Lab health | hub rt, valid yes or no, git revision, all settings | 10 s, per run | exists: `rt.txt`, `valid.txt`, `settings.txt` |

Controller settings (`E2E_...`) are in the header of the decision logs, not in `settings.txt`. The joint runner must write them to both.

### 6.3 Training table

An offline script joins the files of one run to one table: one row per second and UE, with the telemetry, the state and action of the controller, the KPI in the next seconds, and the label in separate columns. It runs after the test, so it does not load the lab. The raw files stay.

Size: about 25 MB per core run and 15 MB per RAN run today, 26 MB for pilot P1 (140 s, both controllers, without the 10 ms radio values), and about 7 GB for 250 runs. The disk has about 750 GB free.

### 6.4 Limits for ML that we must plan for now

1. **Amount of data.** 10 tests x 5 modes x 5 runs x about 150 s is about 37 500 rows per UE. A published traffic steering xApp with deep RL used more than 40 million data points from a simulator (arXiv 2209.14171, value from a search summary, to be checked in the paper). Thus small models are realistic first candidates, for example a decision tree that names the cause (radio, core, both, none). Deep RL is not realistic with this amount.
2. **Fixed times.** Our timelines have fixed steps, often at 20 s. A model can learn the clock and not the network. Thus the training set needs extra timelines with random start times, sizes and orders.
3. **Few kinds of actions.** A rule-based controller makes the same move in the same situation. The logs then do not show what another action does. The 5 modes give some variety. Offline RL has this problem in general: actions that the data does not contain are not reliable (survey, arXiv 2608.14877, from a search summary). Similar work trains handover policies offline on logs of rule-based controllers (HONOR, IFIP Networking 2026; 2OffRAN, TU Dresden; to be read).
4. **Split by run.** Rows of one run are almost equal to each other. Training and test data must come from different runs, and better from different timelines. Keep some random timelines only for the final test.
5. **Only valid runs** go into the training set.

## 7. Pilots (12 Dec, all passed, one run each)

Scripts: `Joint/pilots/`. Runs: `results/joint-pilots/`.

| # | Question | Result |
|---|---|---|
| P1 | Does the lab keep real time with both controllers, ULCL, all flows, the probe and all logs? | Yes: rt 0.986 or more, both decision logs complete for 140 s. The extra 5 Mbit/s upload of UE2 in S4b was off; with that load 12 of 14 earlier runs were below 0.98 (`notes/ran-ts-comparison.md` section 8) |
| P2 | Does a handover keep the session and the exit? | Yes: 2 handovers, same UE IP address, no packet of UE2 on PSA-A, no PFCP session change. Longest gap 180 ms and 114 ms. The exit was fixed by configuration, not set by a TI request: test 6 checks that case |
| P3 | Does the GTP-U echo show the core delay? | Yes: with 10 ms N9 delay the echo time of PSA-A rose by 10.00 ms, PSA-B did not change, UE traffic had no effect (0.01 ms), 0 of 2000 echoes lost |

P3: the rise is 10 ms and not 20 ms because the delay filter matches destination port 2152 only (`Core/exp/lib/n9delay.sh`, `n9_set`) and the reply goes to the source port of the request (`upstream/gtp5g/src/gtpu/encap.c:164`).

## 8. Runner changes (proposal)

The RAN events are in `tools/scenario.sh` and the core events in `Core/exp/core-run.sh`. One joint runner is necessary:

- Base: `core-run.sh`, with the hub steps (`loss`, `noise`), the xApp start and the checks "3 E2 setups" and "neighbour reported" of `scenario.sh`.
- Radio start state: the cross links of the RAN scenarios (10 dB, or 5 dB for a usable target), not the 40 dB of the core runs. The radio interference between the cells then returns (`notes/phase5-stage5-two-flow.md` section 10 item 4).
- Check V10 (no handover allowed) becomes "the handovers are as logged, no re-establishment" for this phase. The other checks stay.
- `A3_MODE=report` and not `none` (`core-run.sh`, `lab_up`), so that the UEs report the neighbour cell.
- The missing logs of section 6.2, and the echo once per second.

## 9. Order of work

1. Done: results of the core batch of 12 Dec. The reaction stays at 3 s (`notes/phase5-fast-reaction-2s.md`, proposal).
2. Done: pilots P1 to P3.
3. Joint runner and logging, with the data dictionary. Test with the mode "both separately".
4. Copy of the radio rules, with the replay check.
5. Joint controller: tests 1 to 4, then 5 to 10, one pilot run each.
6. Comparison batch: 5 modes, 5 valid runs each. Random timelines for the ML data.
7. Study of the logs, then the choice of the ML model.

## 10. Open decisions (Ali)

1. A3 setting of the modes without the RAN controller (section 5).
2. Save the 10 ms radio values or not, after the check of rt (section 6.2).
3. Number of random timelines for the ML data (section 6.4).
4. How to present the echo rate in the thesis (section 11).

## 11. Relation to the standards

The two actions use standard procedures. The joint controller itself, its link to the xApp and the rate of the echo are our own design. Checked in the specification text: TS 23.501 V17.10.0, TS 29.281 V18.2.0, TS 38.401 V17.4.0 (ETSI copies). Not checked in the specification text: the O-RAN documents.

| Part | Standard | Our lab |
|---|---|---|
| Exit change | TS 23.501 clause 5.6.7: an AF requests another route, through the NEF if it has no direct access | Same procedure. free5GC needed 5 patches (ADR-001 section 4) |
| Handover between two DUs | TS 38.401 clause 8.2.1.1: messages between the CU, the two DUs and the UE only, no core function in the procedure | Same procedure, OAI |
| Handover command from the xApp | O-RAN, not 3GPP: E2 service model RAN Control (E2SM-RC), connected mode mobility | Same service model, FlexRIC |
| Joint controller to xApp | O-RAN: the non-real-time RIC sends A1 policies (for example "prefer" or "forbid" a cell), and the xApp decides | **Own design**: direct command through a local pipe |
| One controller for RAN and core | No such function found in 3GPP or O-RAN | **Own design**: the contribution of the thesis. For the core it is an AF |
| Core delay by GTP-U echo | TS 23.501 clause 5.33.3.3: the UPF measures the echo round trip and reports to the SMF, and possibly to the AF | Same method, but our own program sends the echo, and the controller reads the result directly. free5GC has no QoS monitoring |
| Rate of the echo | TS 29.281 clause 7.2.1: not more often than every 60 s on each path | **Not conformant**: we need about 1 per second |

The echo rate is the only point found that breaks a rule of a specification. The standard way to get a fast value is the QoS monitoring per QoS flow with marked GTP-U packets (TS 23.501 clause 5.33.3.2), which free5GC does not have. Proposal: describe the echo in the thesis as a replacement for this function.
