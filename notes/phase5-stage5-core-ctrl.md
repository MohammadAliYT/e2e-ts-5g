# Phase 5, Stage 5: core traffic steering controller

Status (9 Dec 2026): steps 1 (skeleton), 2 (rules C1 and C4) and 3 (rule C3) are done and tested in the lab. The minimum rules for C1 and C4 (section 8) are in the code (mode `ctrl-min`) and are tested in batch 2 (section 9). Step 4 (rule C2) is not designed yet. Design decisions: `notes/adr/ADR-001-core-only-controller.md` (accepted on 8 Dec). Runner and checks: `notes/phase5-stage3-core-runner.md`.

Abbreviations: AF = application function, CN = core network, DN = data network, GPSI = generic public subscription identifier, KPI = key performance indicator, N6 = interface between a UPF and the DN, N9 = interface between two UPFs, NEF = network exposure function, PCF = policy control function, PDB = packet delay budget, PSA = PDU session anchor, PDU = protocol data unit, rt = real-time factor of the RFsim hub, TI = traffic influence, UE = user equipment, UL = uplink, DL = downlink, UPF = user plane function, 5QI = 5G QoS identifier, QoS = quality of service.

## 1. Decisions (Ali, 8 Dec)

1. ADR-001 proposals accepted: N9 delay 10 ms; deadline 10 ms (PDB of 5QI 82) and 9 ms as a second column; the controller measures its inputs itself; Python 3 standard library in `Core/ctrl/`.
2. Robot input: the runner starts irtt itself, without `-q` (one line per reply). The controller input and the KPIs come from the same packets.
3. Rule C4 input: a probe flow on PSA-A (UE2 to DN port 2113, one packet each 100 ms). Not selected: a timed trial return.
4. Order: skeleton, then C1 and C4, then C3, then the design of C2.
5. Camera flow in the uplink direction (`CAM_DIR=ul`, default of `Core/exp/core-run.sh`). A downlink-only flow does not move with TI (Stage 3 note, section 8, item 5).
6. Rule values of section 3: approved as start values. Planned later: a repeat batch (more runs for each mode) and a "mild slowdown" test.
7. KPI "longest outage" is a column in `results/core-exp/summary.csv` (`rob_outage_ms`).

## 2. Controller

Files in `Core/ctrl/` (one job for each file; the same split as the RAN controller `Controller/xapp/e2e_ctrl`, refactor of 9 Dec):

| File | Job | RAN equivalent |
|---|---|---|
| `core_ctrl.py` | Loop, once per window (1 s): read the inputs, update the state, check the pending moves, make the snapshot, decide, send the TI requests, write the decision log. Stops at the end of the timeline (exit code 0) or at SIGTERM or SIGINT (exit code 2). At the stop it deletes each open TI subscription. | `loop/tick.c` |
| `config.py` | Configuration from the environment variables (list in `core_ctrl.py`). | `decide/decide_cfg.c` |
| `inputs.py` | Reading only. `IrttTail`: reads the new irtt lines (`seq=<n> rtt=<d> rd=<DL> sd=<UL> ipdv=<d>`), gives the statistics of the window and one record per packet; a missing sequence number is a lost packet. `Counters`: per-flow DN counters (`counters.csv` of the runner), scaled to one window. | `collect/` |
| `state.py` | Packet history of the last 60 s (sliding windows of C1 and C4), reference (calibration, line for V14), exit of each flow. | `state/` |
| `snapshot.py` | What the policy sees in one window, in a common format for a later joint controller: entities (id, kind flow or UE, owner UE, serving point, targets, metrics, stability) and points (core exits or RAN cells). Time in s; None = unknown. | `decide/snapshot.h` |
| `decide/` | `rules.py`: rules C1, C3, C4 for the robot flow and their memory (streaks, dwell). `stability.py`: hold, block. `__init__.py`: order (pending move first, then the rules). The camera flow: STAY (C2 is not designed yet). | `decide/` |
| `act.py` | Nnef_TrafficInfluence POST and DELETE to the NEF (TS 29.522), same body as the runner (GPSI, UDR path, DNAI `edge`), and the confirmation of each move (counters: 80 % of the flow on the new exit within 3 s). TI log in the form of check V9. | `act/` |
| `decision_log.py` | Decision log `decisions.csv`: the values as `# name=value` lines, then one row for each flow and window. | `decide/decision_log.c` |
| `test/replay_ctrl.py`, `test/refactor_check.sh` | Offline replay of the controller on a recorded run (simulated clock, input lines at their arrival time, NEF stub) and the check that a change of the code structure gives identical decision logs (git revision against the working copy, 5 variants per run). Result of the refactor of 9 Dec: 130 of 130 identical (26 runs × 5 variants). | – |

Input facts that the design uses:

- irtt 0.9.0 writes one line for each reply and no line for a lost packet (format string `seq=%d rtt=%s%s%s ipdv=%s%s` in the binary; loopback test on 8 Dec). Confirmed in run `c3-fault-ctrl-20261208-132023`: the sum of the lost packets that the controller found from the sequence gaps (204) is equal to the lost count of the irtt JSON (204).
- When a path is cut, irtt writes no line at all. Thus C3 uses the number of replies, not the lost count.
- The counter sampler period (about 1.006 s) is not the controller window (1.000 s). A read can find the same row again (run `idle-ctrl-20261208-123622`, t = 1796729815.616). The controller gives "unknown" for a repeated row and scales each difference to one window.

## 3. Rules and values (approved as start values on 8 Dec)

The metric is the worst share within 10 ms of the robot flow in one window: min(UL share, DL share). A lost packet counts as a miss. Below 50 % means that the median one-way delay in one direction is above the deadline.

| Rule | Condition | Action | Value (environment variable) |
|---|---|---|---|
| C1 delay | Robot on PSA-A: worst share below 50 % in 3 windows in a row | MOVE to PSA-B, if PSA-B is not blocked and the hold time is over | `E2E_C1_LOW_PCT=50`, `E2E_C1_WINDOWS=3` |
| C3 fault | Fewer than 50 of the expected 100 robot replies in 2 windows in a row | On PSA-B: RETURN and block PSA-B. On PSA-A: MOVE to PSA-B if not blocked. Priority over C1 and C4, no hold time. | `E2E_C3_MIN_PCT=50`, `E2E_C3_WINDOWS=2` |
| C4 return | Robot on PSA-B: probe (PSA-A) worst share 70 % or more over the last 5 s, for 10 s | RETURN to PSA-A | `E2E_C4_HIGH_PCT=70`, `E2E_C4_PROBE_S=5`, `E2E_C4_DWELL_S=10` |
| Hold | No new move of a flow for 10 s after its last move | | `E2E_HOLD_S=10` |
| Confirmation | The counters show 80 % of the flow on the new exit within 3 s, else the move failed (RETURN, PSA-B blocked) | | `E2E_CONFIRM_S=3` |
| Block | PSA-B is not a target for 30 s after a failed move or a C3 return | | `E2E_FAIL_BLOCK_S=30` |

Evidence for the values (1 s windows of 100 robot packets, runs of 8 Dec):

| Path | Windows | Worst share within 10 ms |
|---|---|---|
| PSA-A with 10 ms N9 delay (`idle-b0-20261208-120139`) | 58 | 0 % in each window |
| PSA-A with 0 ms and PSA-B (`ti-rob-b0-20261208-121343`, `idle-static-20261208-114101`) | 110 | lowest 58 %; 15 windows below 80 % (radio) |
| Every 10th robot packet, 5 s windows (probe-like), PSA-A 0 ms | 27 | lowest 44 %, most 96 % to 100 % |
| Probe, PSA-A 10 ms (`idle-ctrl-20261208-123622`) | 54 | 0 % in each window |
| Robot replies per window without a fault (`idle-ctrl`, `c1-delay-ctrl`) | 300 | 97 to 103 |

## 4. Runner additions (`Core/exp/`)

- Mode `ctrl`: starts the probe and the controller at t0 (`core-run.sh`, `ctrl_start`, `ctrl_wait`). Check V9: the controller ran to the end, the decision log has at least (timeline length − 2) × 2 rows, each TI subscription has a DELETE with 204. V8 also checks the probe result.
- Timeline step `n9 <ms>`: changes the N9 delay with `tc qdisc change` (tc(8): "Some entities can be modified 'in place'"). Confirmed: the netem qdisc dropped 0 packets at the steps (runs `c1-delay-ctrl` and `c1-delay-b0`).
- Timeline step `fault <a|b> <on|off>`: 100 % packet loss on the N6 link of a PSA, both directions (`lib/fault.sh`). Not `ip link set down`: the kernel deletes the routes through a device that goes down, and `up` does not add them again (test in a user network namespace on 8 Dec: one route in table 102 before, none after down, none after up). That would delete the DN tables 101 and 102 (`RAN/interfaces/netns.sh:66-68`). Check V13: no fault stays after the run.
- KPIs: `react n9 <ms> at <s>: <request> after <s>` (mode `ctrl`), `rob_outage_max_ms` (definition below).

Definition of "longest outage" (`rob_outage_max_ms`, `Core/exp/lib/measure.sh` `m_outage`, column `rob_outage_ms` of `summary.csv`):

- Input: the irtt JSON of the robot flow (`robot-irtt.json`), all round trips of the run in sequence order (one packet each 10 ms).
- A packet is "out" if irtt marks it as lost (`lost` is `true`, `true_up` or `true_down`; irtt waits 3 s for a late reply, `--wait=3s`), or if its UL one-way delay or its DL one-way delay is more than 100 ms.
- Longest outage = the largest number of "out" packets in a row × the send interval (`config.params.interval` of the JSON, 10 ms). Unit: ms. One packet that is not "out" ends a run.
- The 100 ms limit is our choice (8 Dec), not a 3GPP value: 10 × the PDB of 5QI 82 (10 ms). A packet later than 10 ms but not later than 100 ms is a deadline miss (KPI "share within 10 ms"), not an outage.
- 3GPP reference: TS 22.104 V18.4.0, clause 3.1, defines survival time "as defined in TS 22.261": the time that an application that uses a communication service can continue without an anticipated message. TS 22.104 Table 5.2-1 and Table A.2.2.3-1 (mobile robots, use case 1, "precise cooperative robotic motion control ... co-operative driving"): transfer interval 1 ms to 50 ms, end-to-end latency below the transfer interval, survival time = the transfer interval value, availability > 99.999 9 %. For the robot flow of this lab (one message each 10 ms), the 3GPP survival time is 10 ms: two anticipated messages in a row that are lost or later than the deadline make the service unavailable. Our "longest outage" (100 ms) is much less strict. It shows a stop of the robot flow, not the 3GPP availability. Possible second KPI (not made): the number of survival time violations (two or more robot packets in a row that are lost or later than 10 ms). Expected in this lab: many violations also on a good path, because of the UL radio tail (section 7).
- The value is not a gap between received packets (that is the KPI "longest gap" at a move, `m_gap`). Example, run `c3-fault-ctrl-20261208-132023`: 204 lost packets in a row from 50.00 s to 52.05 s = 2040 ms.

## 5. Results (8 Dec, one run for each mode)

Skeleton (`idle-ctrl-20261208-123622`, N9 10 ms, policy STAY): valid, 120 decision rows, 0 TI requests. Probe UL p50 16.3 ms, DL p50 13.5 ms (the probe goes through PSA-A).

Rules C1 and C4, timeline `c1-delay` (N9 0 ms, 10 ms from 20 s to 70 s), robot share within 10 ms UL / DL in %:

| Mode | 0–20 s | 20–70 s (PSA-A + 10 ms) | 70–120 s | Whole run | Lost |
|---|---|---|---|---|---|
| b0 | 95.6 / 99.6 | 0.0 / 0.0 | 91.7 / 99.7 | 54.1 / 58.1 | 0 |
| ctrl | 94.1 / 99.6 | 86.1 / 93.4 | 93.3 / 99.5 | 90.4 / 97.0 | 0 |
| static | 98.2 / 99.5 | 94.3 / 99.8 | 92.4 / 99.7 | 94.1 / 99.7 | 0 |

Controller: MOVE 3.0 s after the step, RETURN 14.0 s after the step back; longest gap 44 ms (MOVE) and 36 ms (RETURN), 0 lost packets; 2 TI requests in the run (no ping-pong).

Rule C3, timeline `c3-fault` (N9 10 ms from 20 s to 110 s, PSA-B N6 fault from 50 s to 70 s):

| Mode | 20–50 s | 50–70 s (PSA-B fault) | 70–110 s | Whole run | Longest outage | Lost |
|---|---|---|---|---|---|---|
| b0 | 0.1 / 0.1 | 0.0 / 0.0 | 0.0 / 0.0 | 32.0 / 35.6 | 0 s | 0 |
| ctrl | 84.5 / 89.2 | 0.0 / 0.0 | 63.0 / 67.1 | 69.8 / 73.8 | 2.04 s | 204 |
| static | 95.3 / 99.7 | 0.1 / 7.3 | 90.6 / 99.8 | 78.3 / 86.5 | 20.47 s | 1851 |

Controller: C1 MOVE at 23.0 s; C3 RETURN at 52.0 s (0 of 100 replies at 51 s and 52 s), PSA-B blocked 30 s; C1 MOVE again at 83.0 s; C4 RETURN at 124.1 s. All 204 lost packets were sent from 50.00 s to 52.05 s.

Why the share of `ctrl` is lower in `c3-fault` (69.8 %) than in `c1-delay` (90.4 %): the timeline is different, not the C1 rule. In `c3-fault` the robot was on the slow PSA-A for about 36 s of 140 s: 3 s for the C1 detection, 2 s of fault detection, and 31 s of the block (52 s to 83 s). The block alone is 22 % of the run. PSA-B was good again from 70 s, so 13 s of the block were not necessary.

Hypothesis (not checked, no effect on the results): in mode `static`, some UL packets sent at about 68.6 s arrived about 2 s late, after the end of the fault. Possible cause: they waited in the neighbour (ARP) queue at PSA-B while the link lost all packets. Check: `ip neigh` in `e2e-psa-b` during a fault.

## 6. Open points

1. PSA-B probe ("target check" of the Stage 1 stability rules) to replace the fixed 30 s block. Needs a second TI subscription for UE2 (port 2114, DNAI `edge`). Hypothesis: the PCF attach patch handles two TI subscriptions for one UE. Check: one TI test before the code.
2. Rule C2 (load): design not made. Step 4.
3. Repeat batch and mild slowdown (timeline `c1-mild`, 5 ms from 20 s to 70 s). Prediction from run `ti-rob-b0-20261208-121343`: with 5 ms more on PSA-A, the worst share per window is 0 to 99 %, median 52 %, below 50 % in 16 of 35 windows: near the C1 limit.
4. The outage limit of 100 ms is our choice (section 4, 3GPP survival time for comparison).
5. A rule "DL share below 90 %" (proposal of 8 Dec) assumes that the CN delay is the same in UL and DL. The netem delay of this lab is symmetric by design. A real CN problem can be in one direction only (for example UL congestion at PSA-A), and a DL load (for example a camera DL flow) can make the DL tail longer. A DL-only rule does not see a UL-only CN delay, and DL load can cause false moves. Limit of the DL-only rule.
6. Comparison of C1 and C4 rules on the minimum one-way delay (8 Dec, from the existing irtt data, no code change): section 7.

## 7. Radio limit and minimum-delay rules (analysis of 8 Dec, no code change)

UL and DL (batch runs `c1-delay-ctrl-20261208-135311`, `-135612`, `-135914`, and `c1-delay-static-20261208-125516`, first 20 s, PSA-A or PSA-B with 0 ms on N9): UL one-way delay p50 3.1 ms to 5.8 ms, p99 15.4 ms to 20.3 ms; DL p50 3.6 ms to 3.7 ms, p99 5.3 ms to 5.6 ms. The UL misses of the 10 ms deadline (2 % to 13 % in each phase on a good path) occur also before the slowdown and on PSA-B. The cause is the radio, not the CN. The DUs use a 5 ms TDD period with 7 DL slots and 2 UL slots (`RAN/du/du1.conf:143-147`). The OAI gNB schedules a UE in the UL only if it has buffered bytes, sent a scheduling request, or was inactive for a long time (`upstream/oai/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_ulsch.c:2841-2846`). Hypothesis: a UL packet waits for a UL slot and for a grant, one or more TDD periods.

Lab limit: 5QI 82 (PER 1e-4, PDB 10 ms; TS 23.501 clause 5.7.3.4: for a delay-critical GBR flow, a packet delayed more than the PDB counts as lost) cannot be met in the UL in this lab, also on a good CN path, because of the UL radio tail. The CN steering can only remove the CN part of the delay. Thus C1 detects a CN delay; it cannot enforce the PER. (Also in `notes/phase5-stage3-core-runner.md`, section 9.)

Minimum one-way delay per window (the reference is the minimum of the first 20 s of the same run; 643 windows of 1 s on good paths, 147 windows on PSA-A with +10 ms from 3 b0 runs; +5 ms, +2 ms, +3 ms and one-direction cases are made by a fixed shift of the good PSA-A windows, which is correct for a fixed netem delay without jitter):

- DL minimum on good paths: at most 0.84 ms above the reference (p95 0.70 ms). It rises by the N9 delay: +9.97 ms median at +10 ms, +5.48 ms at +5 ms.
- UL minimum on good paths: up to 4.48 ms above the reference in 1 s windows (p95 3.37 ms), because of the radio. In 3 s windows (300 packets) it is below 3 ms.

| C1 rule (3 flagged windows in a row = move) | Good paths: flagged windows / false moves | +5 ms both directions | +3 ms UL only | +3 ms DL only |
|---|---|---|---|---|
| Worst share below 50 % (now) | 0 / 0 | 69 of 140 windows flagged | – | – |
| DL share below 90 % | 0 / 0 | 1 of 140 | not seen | – |
| min (UL or DL, 1 s) > reference + 1 ms | 304 / 36 | 140 of 140 | – | – |
| DL min (1 s) > reference + 1 ms, or UL min (3 s) > reference + 3 ms | 0 of 607 / 0 | 100 % | 89 % | 100 % |

The DL threshold of 1 ms is the static CN PDB of 1 ms in TS 23.501 Table 5.7.4-1, NOTE 4 (5QI 82). The UL threshold of 3 ms is our choice from the data (UL radio variance).

C4 replay on the probe (sliding 5 s window, 50 probe packets, 10 s dwell), 4 ctrl runs of `c1-delay`: the present rule (worst share 70 % or more) gives RETURN at 84, 84, 84 and 95 s (the real runs: 84.0, 84.1, 84.1, 96.1 s, so the replay is correct). A rule "probe DL min ≤ reference + 1 ms and UL min ≤ reference + 3 ms" gives 82, 81, 81, 81 s and no false RETURN before 70 s. It does not have the late RETURN of run `-135914` (UL radio dips of the probe at 80 s to 82 s).

Limits of a minimum-delay rule:

- It sees a constant added delay (propagation, fixed path). A variable queue delay can leave the minimum low while most packets are late. Thus a minimum rule replaces the share rule only for the constant part; a combination (minimum rule or share below 50 %) keeps the detection of a queue.
- It needs a reference (the base delay of the path). In this analysis the reference is the minimum of the first 20 s of the run, on a good path. In operation the controller must learn it (for example the lowest minimum of a long history, as the "base delay" of LEDBAT, RFC 6817). If the path is slow from the start, the reference is wrong.
- A DL or UL load (camera) can raise the minimum by queueing in the RAN. Not tested.

## 8. Decisions of 8 Dec (afternoon) and validation plan

Decisions (Ali, 8 Dec; item 1 corrected the same day from a 3 s to a 5 s UL window):

1. C1 = minimum rule OR the present rule: MOVE if 3 windows in a row are flagged. A window is flagged if the DL minimum one-way delay over the last 1 s is more than reference + 1 ms, or the UL minimum over the last 5 s is more than reference + 3 ms, or the worst share within 10 ms over the last 1 s is below 50 %.
2. C4 = minimum rule (replaces the probe share rule): RETURN if, for 10 s, the probe DL minimum over the last 5 s is not more than reference + 1 ms and the probe UL minimum over the last 5 s is not more than reference + 3 ms.
3. Reference: calibration in each run from the first 20 s of the timeline (robot and probe separately). Check V14 makes sure that the calibration window is clean (below). The controller makes no C1 or C4 decision during the calibration.
4. The DL threshold of 1 ms is tied to the CN PDB (TS 23.501 Table 5.7.4-1, NOTE 4: static CN PDB of 1 ms for 5QI 82). The UL threshold of 3 ms is our choice from the data (UL radio variance, section 7).
5. UL window 5 s, not 3 s. Reason: on the tuning data the highest UL minimum of a good 3 s window was 2.99 ms above the reference (margin about 0 ms); with 5 s windows it was 2.51 ms. The replay below shows good windows that the 3 s window flags.
6. Future work: a learned reference as the "base delay" of LEDBAT (RFC 6817; the LEDBAT++ draft uses the minimum of the delays over 10 minutes and names the problem of a route change). Not in this thesis step.

Windows: all windows slide in steps of 1 s. At each decision (every 1 s) the controller uses the packets of the last 1 s (share, DL minimum) and of the last 5 s (UL minimum, probe). Thus the UL windows of two decisions in a row overlap by 4 s. Detection time for a delay in the UL only: the 5 s window is fully on the slow path 5 s after the change, and 2 more flagged windows are necessary, thus 7 s. Replay with a synthetic UL-only delay (+3.5 ms and +4 ms on PSA-B in 20 s to 70 s, 3 static runs of `c1-delay`): 5 s window 7 s in all 6 cases; 3 s window 4 s to 5 s; present share rule: no detection or 13 s to 20 s. At +5 ms UL only or more, the share rule also flags (3 s to 18 s). A DL delay is detected after 3 s (1 s window).

Conditions (Ali, 8 Dec):

- The thresholds come from the same windows that gave "0 false moves". Validate them on runs that were not used for tuning. Report the results on this clean set only, the 3 s and the 5 s UL window side by side.
- Check the +5 ms prediction against the real `c1-mild` runs.
- Code the change after the batch, in its own commit. Then a new batch on the same timelines: ctrl with the old rule, ctrl with the new rule, b0, static.

Tuning set (the 643 good windows of section 7 and the C4 replay; script `tools/analysis/minrule.py`): `c1-delay-ctrl-20261208-124912`, `c1-delay-b0-20261208-125213` (before the batch), and batch runs 1 to 5: `c1-delay-ctrl-20261208-135311`, `-135612`, `-135914`, `c1-delay-b0-20261208-140216`, `-140517`. The UL and DL tail values of section 7 also used `c1-delay-static-20261208-125516` (before the batch). Clean set: batch runs 6 to 27 (run 6, `c1-delay-b0-20261208-140818`, was not used for tuning either). The replay tool marks a tuning run with "T".

Replay rules: a window is judged if it ends between 6 s (the 5 s window is full) and the timeline end (120 s or 140 s; later seconds are the teardown). Windows from 1 s before to 7 s after a phase change or a move, and in a fault phase up to 7 s after its end, are not judged.

Calibration check V14 (approved 8 Dec; numbers from 24 runs of 8 Dec):

| Item | Criterion | Data of 8 Dec |
|---|---|---|
| a | The timeline has no step before 20 s, and the start value of the N9 delay is 0 ms | runs with 10 ms at the start give a reference of 11.3 ms to 11.8 ms |
| b | Robot: at least 99 % of the sent packets have a reply in 0 s to 20 s; probe: at least 95 % | 100 % in all runs |
| c | Robot uplink on PSA-A for at least 99 % of its packets in 0 s to 20 s (counters) | V5 passes in all runs |
| d | Reference UL and DL (robot and probe) not more than 3.0 ms | robot 0 ms: UL 1.23 ms to 2.03 ms, DL 1.53 ms to 1.97 ms; probe: UL 1.71 ms to 1.90 ms, DL 2.06 ms to 2.34 ms |
| e | Stable: the minimum of 0 s to 10 s and of 10 s to 20 s differ by not more than 0.5 ms (DL) and 1.0 ms (UL), robot | at 0 ms: DL 0.40 ms, UL 0.76 ms at most |
| f | The reference of the controller (decision log) is equal to the reference from the irtt JSON within 0.1 ms | (new) |

If one item fails, the run is not valid.

Limit (reference): a run that starts on a slow path cannot be tested with this rule. The reference then includes the slow path, and V14 (items a and d) marks the run as not valid. In operation this needs a learned reference (future work, item 6).

Replay tool (offline): `/tmp/.../scratchpad/replay.py` during the analysis; it goes into the repo with the code change. Check of the tool: on the tuning runs the present rule gives detection after 3 s and C4 RETURN after 14, 14 and 25 s (the real runs: 3 s; 14.0, 14.0, 26.0 s).

Results on the clean set (batch runs 6 to 27, all 27 batch runs valid, batch end 8 Dec 15:18), C1 on the robot, flagged good windows / false moves / detection time:

| Runs | Present rule | Minimum rule, UL 3 s | Minimum rule, UL 5 s |
|---|---|---|---|
| `c1-delay` b0, run 6 | 0 / 0 / 3 s | 0 / 0 / 3 s | 0 / 0 / 3 s |
| `c1-delay` static, runs 7 to 9 | 0 / 0 / – | 0 / 0 / – | 0 / 0 / – |
| `c3-fault` static, runs 10 to 12 | 0 / 0 / – | 2 (2 in a row, run 12 at 85 s to 86 s) / 0 / – | 0 / 0 / – |
| `c3-fault` ctrl, runs 13 to 15 | 0 / 0 / 3 s | 3 (2 in a row, run 13 at 13 s to 14 s) / 0 / 3 s | 0 / 0 / 3 s |
| `c3-fault` b0, runs 16 to 18 | 0 / 0 / 3 s | 0 / 0 / 3 s | 0 / 0 / 3 s |
| `c1-mild` b0, runs 19 to 21 | 0 / 0 / 10 s, 20 s, 3 s | 0 / 0 / 3 s | 0 / 0 / 3 s |
| `c1-mild` ctrl, runs 22 to 24 | 0 / 0 / 9 s, 5 s, 10 s (real MOVE: 8.9 s, 4.4 s, 9.8 s) | 0 / 0 / 3 s, 4 s, 4 s | 0 / 0 / 3 s, 4 s, 4 s |
| `c1-mild` static, runs 25 to 27 | 0 / 0 / – | 1 / 0 / – | 0 / 0 / – |
| Sum, 22 runs | 0 / 0 | 6 (2 in a row two times) / 0 | 0 / 0 |

Check of the +5 ms prediction (`c1-mild` b0 and ctrl, robot on PSA-A, windows that end in 26 s to 70 s or before the MOVE, 144 windows): the worst share is below 50 % in 70 windows (49 %; prediction 69 of 140, 49 %). The minimum rule flags all 144 windows (100 %; prediction 100 %). The DL minimum rises by 4.33 ms to 5.42 ms (median 4.92 ms), the UL minimum (5 s) by 4.92 ms to 6.67 ms (median 5.44 ms). Thus the prediction is correct.

C4 on the probe, RETURN after the end of the slow phase, no false RETURN in the replay:

| Runs | Present rule | Minimum rule |
|---|---|---|
| `c3-fault` ctrl, runs 13 to 15 (end 110 s) | 14 s, 23 s, 24 s | 16 s, 23 s, 11 s |
| `c1-mild` ctrl, runs 22 to 24 (end 70 s) | 15 s, 14 s, 2 s (real RETURN: 15.9 s, 12.4 s, 1.8 s) | 14 s, 11 s, 11 s |

The RETURN after 1.8 s in run 24 (`c1-mild-ctrl-20261208-150610`) is not correct: the 10 s dwell started at 62 s, when PSA-A was still +5 ms (decision log: probe worst share 78 % to 96 % from 62 s). With +5 ms on PSA-A the probe worst share over 5 s is 70 % or more in 30 of 111 windows (runs 22 to 24). Thus the present C4 rule can return the robot to a slow PSA-A. The minimum rule does not have this problem.

Robot KPI per timeline and mode (mean, range of 3 runs; within 10 ms UL / DL; longest outage):

| Timeline | b0 | ctrl (present rules) | static |
|---|---|---|---|
| `c1-delay` | 54.1 % (53.2 to 54.8) / 58.2 %; 0 ms | 91.0 % (90.8 to 91.3) / 97.0 %; 0 ms | 91.7 % (90.8 to 92.6) / 99.7 %; 0 ms |
| `c1-mild` | 75.0 % (71.8 to 77.5) / 98.0 %; 0 ms | 90.6 % (88.9 to 92.3) / 99.3 %; 0 ms to 10 ms | 92.5 % (91.6 to 93.6) / 99.7 %; 0 ms |
| `c3-fault` | 33.1 % (32.3 to 33.9) / 35.6 %; 0 ms | 69.0 % (67.6 to 70.3) / 74.1 %; 2040 ms to 2050 ms | 78.9 % (78.7 to 79.2) / 85.8 %; 20010 ms to 20260 ms |

## 9. Batch 2 (8 Dec evening): minimum rule against share rule, timeline `c-alt`

Timeline `c-alt` (`Core/exp/scenarios/c-alt.txt`, "each path fails once"): N9 delay 10 ms from 20 s to 60 s (PSA-A slow), N6 fault on PSA-B from 65 s to 85 s, end 120 s. At each time at least one exit is good, but no fixed exit is good all the time.

Runs: pilot, one run for each mode (8 Dec 21:11 to 21:23, `/tmp/core-alt-1.log`); batch 2, `c1-mild` and `c-alt`, 3 valid runs for each of the modes `ctrl-share`, `ctrl-min`, `b0`, `static` (8 Dec 21:30 to 22:47, `/tmp/core-batch-2.log`). All runs valid except `c-alt-ctrl-min-20261208-221935`: V14 item d, probe UL reference 3.80 ms (limit 3.0 ms). The runner made a fourth run. rt minimum of all runs: 0.982 to 0.989.

Real moves (decision logs, time after the timeline start):

| Timeline | Mode | C1 MOVE | RETURN |
|---|---|---|---|
| `c1-mild` | `ctrl-share` | 27.0, 27.1, 23.0 s | C4: 83.0, 80.1, 82.0 s |
| `c1-mild` | `ctrl-min` | 23.0, 23.0, 23.1 s | C4: 82.0, 82.0, 81.1 s |
| `c-alt` | `ctrl-share` (pilot and batch, 4 runs) | 23.0 s to 23.1 s | C3: 67.0 s to 67.1 s |
| `c-alt` | `ctrl-min` (pilot and batch, 4 valid runs) | 23.0 s to 23.1 s | C3: 67.0 s to 67.1 s |

In `c-alt` the C3 RETURN comes before the C4 dwell ends (PSA-A good at 60 s, dwell 10 s, fault at 65 s). Thus the real runs of `c-alt` do not test C4. The C4 values of `c-alt` below come from the replay only.

Replay (`Core/exp/replay_rules.py`, all valid batch 2 and pilot runs), flagged good windows / false moves:

| Rule | Sum of all runs |
|---|---|
| C1 present (share) | 0 / 0 |
| C1 minimum, UL 3 s | 2 (single windows, `c-alt-b0-20261208-223142` and `c-alt-ctrl-share-20261208-221332`) / 0 |
| C1 minimum, UL 5 s | 0 / 0 |

C1 detection in the replay: 3 s in all cases of the minimum rule (UL 3 s and 5 s). Present rule: 3 s, except `c1-mild-b0-20261208-214902` and `c1-mild-ctrl-share-20261208-213046` (7 s). One difference from the real run: in `c1-mild-ctrl-share-20261208-213355` the replay gives 3 s, the controller moved after 7.1 s. Hypothesis: the windows of the replay start at other times than the 1 s ticks of the controller, and with +5 ms the share is near 50 % (section 8). Check: replay with the tick times of the decision log.

C4 RETURN after the end of the slow phase (replay, probe; no false RETURN):

| Runs | Present rule | Minimum rule |
|---|---|---|
| `c1-mild` ctrl, 6 runs | 10, 14, 13, 13, 10, 11 s | 11, 11, 11, 11, 21, 12 s |
| `c-alt` ctrl, 8 valid runs | 14, 14, 17, 25, 14, 15, 14, 15 s | 11, 11, 11, 11, 12, 17, 11, 11 s |

Robot KPI (mean and range of 3 valid batch runs; within 10 ms UL / DL; longest outage):

| Timeline | `ctrl-share` | `ctrl-min` | `b0` | `static` |
|---|---|---|---|---|
| `c1-mild` | 90.4 % (89.6 to 91.4) / 99.3 %; 0 ms | 91.6 % (90.4 to 93.4) / 99.5 %; 0 ms | 69.8 % (67.4 to 71.3) / 97.9 %; 0 ms | 94.3 % (92.2 to 95.8) / 99.7 %; 0 ms |
| `c-alt` | 88.0 % (87.1 to 89.0) / 95.3 %; 2040 ms to 2060 ms | 89.0 % (87.3 to 91.6) / 95.3 %; 2050 ms to 2070 ms | 61.6 % (60.1 to 62.7) / 66.4 %; 0 ms | 77.1 % (76.6 to 77.8) / 82.8 %; 19990 ms to 20980 ms |

Result: the minimum rule detects the mild slowdown in 3 s in each run; the share rule needs 7 s in 2 of 6 cases. No rule gives a false move. The C4 minimum rule returns after 11 s to 12 s in 12 of 14 cases (present rule: 10 s to 25 s). The UL share difference between `ctrl-min` and `ctrl-share` (1.0 to 1.2 points) is smaller than the spread between runs. It is not a basis for the decision.

The `b0` mean of `c1-mild` is 69.8 % in batch 2 and 75.0 % in batch 1 (section 8). Same timeline and mode: this is the run-to-run spread.
