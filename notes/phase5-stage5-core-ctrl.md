# Phase 5, Stage 5: core traffic steering controller

Status (8 Dec 2026): steps 1 (skeleton), 2 (rules C1 and C4) and 3 (rule C3) are done and tested in the lab. Step 4 (rule C2) is not designed yet. Design decisions: `notes/adr/ADR-001-core-only-controller.md` (accepted on 8 Dec). Runner and checks: `notes/phase5-stage3-core-runner.md`.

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

Files in `Core/ctrl/` (one job for each file):

| File | Job |
|---|---|
| `core_ctrl.py` | Loop, once per window (1 s): read the inputs, run the policy, send the TI requests, write the decision log. Stops at the end of the timeline (exit code 0) or at SIGTERM or SIGINT (exit code 2). At the stop it deletes each open TI subscription. |
| `inputs.py` | `IrttTail`: reads the new irtt lines (`seq=<n> rtt=<d> rd=<DL> sd=<UL> ipdv=<d>`), gives the share within the deadline for each direction; a missing sequence number is a lost packet. `Counters`: per-flow DN counters (`counters.csv` of the runner), scaled to one window. |
| `policy.py` | Rules C1, C3 and C4 for the robot flow, stability state of each flow. The camera flow: STAY (C2 is not designed yet). |
| `act.py` | Nnef_TrafficInfluence POST and DELETE to the NEF (TS 29.522), same body as the runner (GPSI, UDR path, DNAI `edge`). TI log in the form of check V9. |
| `dlog.py` | Decision log `decisions.csv`: the values as `# name=value` lines, then one row for each flow and window. |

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
- KPIs: `react n9 <ms> at <s>: <request> after <s>` (mode `ctrl`), `rob_outage_max_ms` (longest run of robot packets that are lost or later than 100 ms; the 100 ms limit is a proposal, 10 × the PDB of 5QI 82).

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
4. The outage limit of 100 ms is a proposal.
