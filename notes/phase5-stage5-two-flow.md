# Phase 5, Stage 5 step 4: two-flow steering with rule C2 (load)

Status (9 Dec 2026): design approved by Ali on 9 Dec (with his changes a to d, built into sections 3 to 5); code done (commits `bfecc56`, `dbd4953`, `a65ceac`). Prerequisite tests T1 to T3 passed (section 2). C2 "sent" count in the PSA (section 4.1). Core runs with 40 dB cross links (section 10 item 4). Batch of 9 Dec: section 11; problems and their causes: section 12; open edge cases and tests: section 13. Items marked "hypothesis" have a check that decides them.

Abbreviations: AF = application function, DN = data network, N6 = link between a PSA and the DN, N9 = link between two UPFs, NEF = network exposure function, PCF = policy control function, PDB = packet delay budget, PER = packet error rate, PL = 5QI default priority level, PSA = PDU session anchor, tbf = token bucket filter (Linux qdisc), TI = traffic influence, UE = user equipment, UL = uplink, DL = downlink, 5QI = 5G QoS identifier.

## 1. Goal

The controller steers two flows, each on its own: the robot (UE2, 5QI 82) and the camera (UE1, 5QI 4). Each flow can use PSA-A or PSA-B, so there are 4 assignments (robot/camera): A/A, A/B, B/A, B/B. A move keeps the PDU session (same UE IP address, check V7) and loses few packets (robot moves of 8 Dec: longest gap 26 ms to 44 ms, 0 lost).

## 2. Prerequisite tests (before the controller code)

| Test | Timeline, mode | Pass condition | Status |
|---|---|---|---|
| T1: the PCF attach patch matches the camera filter `5201-5202`, and a TI request moves only the camera (`CAM_DIR=ul`) | `ti-cam`, b0 | camera on PSA-B, robot not | Done, 1 run: `ti-cam-b0-20261208-121917`: TI 201/204, camera share on PSA-B 0.341 (20 s of 60 s), robot share 0.000, camera loss 0.00 %. Match code: `normFlowDesc`, `attachTrafficInfluData` in `Core/patches/free5gc-pcf-ti-attach.patch` (each flow description of the PCC rule must be in the TI filters). Repeat in the batch of the step-4 tests. |
| T2: B/B, both TI subscriptions open at the same time | `ti-both` (`Core/exp/scenarios/ti-both.txt`), b0 | robot share on PSA-B about 0.375 and camera about 0.375; V7 (same UE IP); each TI request 201, each DELETE 204 | Done 9 Dec: `ti-both-b0-20261209-115201`: robot share on PSA-B 0.377, camera 0.381, TI 2/2 (201, 204), V7 pass. The two subscriptions are independent. |
| T3: the tbf gives the configured rate | `t3-rate` (`Core/exp/scenarios/t3-rate.txt`), b0, `CAM_RATE=8M` and `CAM_RATE=4M` | Limit 6 Mbit/s on PSA-B. 8M: camera delivered on PSA-B 6.0 Mbit/s ± 5 % (counters × 1200 bytes); robot UL delay on PSA-B rises when both are on B. 4M: 4.0 Mbit/s delivered, robot UL delay as on a good path. V15 passes. | Done 9 Dec: 8M `t3-rate-b0-20261209-115429`: camera on PSA-B 5.80 Mbit/s payload (expected 5.86), tbf dropped 8365 of 30654 (27 %); robot on PSA-B behind the camera p50 67.1 ms, 0 % within 10 ms. 4M `t3-rate-b0-20261209-115641`: camera 4.00 Mbit/s, 0 dropped, robot on PSA-B p50 7.6 ms. V15 pass. |

## 3. Ranking and order of moves (in `Core/ctrl/decide/`)

The order of the flows is the 5QI default priority level (TS 23.501 Table 5.7.4-1): 5QI 82 PL 19 before 5QI 4 PL 50 (a lower value is a higher priority). The order comes from the configuration (5QI per flow), not from the code.

Principle: the robot gets the best path first. The camera gets the best remaining path that does not break the robot's requirement. The edge (PSA-B) is kept for the higher-priority flow (item d).

Order in each window (`decide/__init__.py`, Ali's item b):

1. Pending move of any flow: no other move in this window (one move at a time; the counters confirm one flow at a time).
2. C3 (fault) of the robot: as today, first.
3. Conflict: C1 (robot) and C2 (camera) fire on the same exit (the robot's exit is full and the camera is on it): the lower-priority flow moves first. The camera moves; the robot waits.
4. After the confirmation of that camera move, the robot rule starts again: the C1 streak is set to 0, and C1 can move the robot only after `E2E_C1_WINDOWS` (3) new flagged windows, all after the confirmation. If the camera move removed the load, the robot stays.
5. Otherwise: C1 or C4 of the robot (as today), then C2 or the camera return (section 4).

Cost of item 4: if the robot's exit is slow and also full (for example the N9 delay and the camera load at the same time), the robot moves about 3 s to 6 s later (camera move, confirmation up to 3 s, then 3 windows).

Reason for the reset of the C1 streak in item 4:

1. The windows flagged before the camera move measured the exit with the camera's queue on it (up to the tbf latency, 50 ms, section 5). The camera move removes that cause, so these windows no longer describe the exit. If they still counted, the robot could move at the first window after the confirmation although its exit is good again: two moves for one cause, and the robot leaves a good exit. A false move is what the 3 windows of C1 prevent (false moves of the share rule: `notes/phase5-stage5-core-ctrl.md` section 9).
2. The reset waits for the confirmation, not for the TI request: until 80 % of the camera packets arrive on the new exit (up to 3 s), part of the load is still on the old exit, and windows in this time still contain it.
3. The new windows need no extra settling time: the C1 parts are a share and a DL minimum per 1 s window and a UL minimum over 5 s; a minimum falls with the first fast packet, so samples from before the move cannot keep the condition true. The queue drains within its latency bound (50 ms).
4. 3 new windows, the same `E2E_C1_WINDOWS` as for every C1 move: the robot moves on the same evidence as always, and the conflict case adds no second parameter that we would have to test.
5. Alternative not taken: move the robot and the camera in the same window. It breaks item 1 (the counters confirm one flow at a time), and in the case "load only" (the common one in the timelines `c2-protect`, `c2-mixed`) it moves the robot without need. The cost of the reset (3 s to 6 s) falls only on the case "slow and full", where the robot then moves on fresh evidence.

## 4. Rule C2 (load) and the camera return

### 4.1 Input: sent and delivered packets of the camera (Ali's item c)

- Delivered: the DN counters per flow and exit (already in `counters.csv`: rules `cam_ul_a`, `cam_ul_b` in the DN namespace, PREROUTING on `v-dn-a` and `v-dn-b`, `Core/exp/lib/measure.sh`). The tbf is on the PSA end (lib/rate.sh), so these counters count the packets after the limit.
- Sent (new, decided 9 Dec): a counter in each PSA namespace, after the gtp5g decapsulation and before the qdisc of N6: chain `E2E_CORE_PSA` in the mangle table, jump at the top of FORWARD, rule `-i upfgtp -p udp --dport 5201:5202`, columns `cam_psa_a`, `cam_psa_b` of `counters.csv` (`Core/exp/lib/measure.sh` m_chain_add, m_counters). Reason: gtp5g hands the decapsulated packet to the stack of the PSA namespace with `netif_rx()` on its device `upfgtp` (`upstream/gtp5g/src/gtpu/encap.c:936,963`; device name `upstream/free5gc/NFs/upf/internal/forwarder/gtp5glink.go:92`), so it passes FORWARD before the egress qdisc (the tbf of `lib/rate.sh`). C2 thus measures only the loss between the PSA and the DN, not the radio.
- Per exit: delivered share of exit x = (`cam_ul_x` at the DN) / (`cam_psa_x`), each over the same window. The two counts are per exit, so a camera move does not mix the exits.
- Check (9 Dec, 2 runs):
  - `idle-b0-20261209-122018` (camera 8 Mbit/s on PSA-A, no limit): `cam_psa_a` 50001 = `cam_ul_a` 50001 at the end; per second, PSA ahead of the DN by 0 to 11 packets (packets in flight between the two reads, about 13 ms at 833 packets/s).
  - `t3-rate-b0-20261209-124708` (camera 8 Mbit/s, tbf 6 Mbit/s on PSA-B 10 s to 60 s): `cam_psa_b` − `cam_ul_b` = 29169 − 20864 = 8305 camera packets; tbf on `v-psab-dn`: dropped 8369 = 8305 camera + 64 robot (robot on PSA-B 35 s to 50 s: 1430 at the DN of about 1500 sent); tbf sent 22296 = 20864 camera + 1430 robot + 2 other. PSA-A: 29165 = 29165.
- Not seen by C2: loss before the PSA (N3, I-UPF, N9). In this lab these links have no limit and no loss (the N9 netem adds delay only); a fault on N6 (lib/fault.sh) is after the counter and is seen.

### 4.2 C2: an exit is full for the camera

- Metric: delivered share = (camera packets at the DN through the camera's exit) / (camera packets sent), over a sliding window of 3 s (`E2E_C2_WIN_S=3`), at each decision (1 s).
- Full: delivered share below 95 % (`E2E_C2_MIN_PCT=95`) in 2 decisions in a row (`E2E_C2_WINDOWS=2`).
- Reason for 95 % (Ali's item c):
  1. Error of the window edge: a packet that is counted as sent but is still in the path when the window ends counts as not delivered in this window (and as delivered in the next). The time in the path is at most the tbf latency (50 ms) plus the path delay (about 10 ms to 20 ms). Over a 3 s window this error is at most about 70 ms / 3 s = 2.3 %. A 1 s window would give up to 7 %: thus 3 s.
  2. Loss on a good exit: 0.00 % camera loss at 1 Mbit/s in the runs of 8 Dec. At 4 Mbit/s: hypothesis, the T3 run 4M decides (delivered share per 3 s window on PSA-A).
  3. Loss on a full exit: camera 8 Mbit/s through 6 Mbit/s: about 25 % (expected from T3). Thus 95 % is between the noise (below 2.3 % + radio) and the overload (about 25 %).
  4. 5QI 4 has a PER of 1e-6 (TS 23.501 Table 5.7.4-1): any measurable loss is a violation. The 95 % does not mean that 5 % loss is acceptable; it is the smallest loss that the counters show reliably in 3 s.
- Action: the camera moves to the other exit if that exit is not blocked for the camera and section 3 allows it. The full exit is blocked for the camera for `E2E_C2_BLOCK_S` (60 s, item 4.3).
- No value with fewer than 100 camera packets into the PSA in the window (`E2E_C2_MIN_PKTS=100`, about 0.32 Mbit/s at 1200 bytes over 3 s; `Core/ctrl/snapshot.py` share_w_x): too few packets give no reliable share. A camera below this rate does not fill an exit at the rates of section 5.
- C2 does not wait for the hold time (10 s): a full exit loses camera packets now (`Core/ctrl/decide/rules.py` camera()). The hold applies to the camera trial return (section 4.3).
- If the camera is blocked on both exits, it stays (no move).
- Exception, robot first (added 9 Dec, `Core/ctrl/decide/rules.py` camera()): if the robot is on the full exit, the camera leaves it also when the other exit is blocked for the camera. Reason: the block of the other exit comes from an old full mark (up to 60 s, or more after a failed trial), and the controller cannot see whether that exit is still full while the camera is not on it (section 4.3). A full exit with the robot on it is known now: the robot misses its deadline behind the camera queue (run `t3-rate-b0-20261209-115429`: robot p50 67.1 ms, 0 % within 10 ms). The edge and the robot's exit are kept for the higher-priority flow (section 3), so the camera takes the risk of loss on the blocked exit (its PDB is 300 ms; C2 still protects it there). Without the robot on the full exit, the block stays in force: it prevents a camera ping-pong between two full exits.
  - Not taken: "move whenever the current exit is full and the blocked exit is not known to be full now". The controller never knows the state of the exit that the camera has left, so this rule would always move, and the block would never act.
  - Seen in run `c2-mixed-ctrl-min-20261209-132817`: at 82.1 s PSA-B was full (camera delivered 79.7 %) with the robot on PSA-B; PSA-A was blocked for 1 s more (full mark at 23.1 s); the camera moved to PSA-A. Camera core loss 80 s to 110 s: 1.46 % (mode edge, camera stays on B: 29.18 %).

### 4.3 Camera return to PSA-A (Ali's item d)

The edge is kept for the higher-priority flow. Thus the camera returns to PSA-A by itself when PSA-A has capacity again.

The controller cannot measure the capacity of PSA-A while the camera is not on it: the robot and the probe are small flows (about 0.2 Mbit/s and 0.1 Mbit/s); they see a full exit only when a large flow fills it. Thus the return is a trial with hysteresis:

- Trial: the camera returns to PSA-A when PSA-A has had no full mark for `E2E_C2_BLOCK_S` (60 s) and PSA-A is not blocked for the camera.
- If C2 marks PSA-A full again within `E2E_C2_TRIAL_S` (10 s) after the return: back to PSA-B, and the block of PSA-A doubles (60 s, 120 s, 240 s, at most 480 s). A trial that stays good for 10 s sets the block time back to 60 s.
- Cost of a failed trial: about 2 s to 3 s of camera loss (2 decisions of a 3 s window) and two moves. With the doubling, at most one failed trial in 60 s, then one in 120 s, and so on.
- Difference from the robot: for C4 the decision of 8 Dec was "a probe flow on PSA-A, not a timed trial return" (`notes/phase5-stage5-core-ctrl.md` section 1, item 3). A probe shows the delay of a path, but not its free capacity. Thus the camera return needs a trial.
- Protection of the robot: when the robot is on PSA-A, a failed trial also loads the robot's exit for about 2 s to 3 s. Rule: no camera trial to PSA-A while the robot is on PSA-A and PSA-A had a full mark in the last 2 block times (the robot has priority).
- Decision log: the trial is a RETURN with rule `C4` (reason "trial return: ..."); the end of a good trial is a STAY row with the reason "trial on PSA-A good for 10 s: block time of PSA-A back to 60 s".

## 5. Bottleneck: rate limit on the PSA-B N6 link (Ali's item a)

| Item | Value | Reason |
|---|---|---|
| Link | N6 of PSA-B: `v-psab-dn` (PSA-B end, UL to the DN) and `v-dn-b` (DN end, DL to PSA-B) (`Core/exp/lib/fault.sh:11`) | Own veth pair: a root qdisc limits only PSA-B. The N9 device of the I-UPF carries N9 to PSA-A and to PSA-B, so N9 would need a filter (`Core/exp/lib/n9delay.sh:3-5`). N6 counts the user bytes (no GTP-U header). Meaning: the capacity of the edge site. |
| Second link | N6 of PSA-A, same form (timeline `c2-central-full`, `c2-mixed`) | Central exit full |
| Tool | `tc qdisc replace ... root handle 60: tbf rate <R>mbit burst 10kb latency 50ms` (`Core/exp/lib/rate.sh`, timeline step `rate <a|b> <Mbit/s|off>`) | tc-tbf(8): "latency ... specifies the maximum amount of time a packet can sit in the TBF": the queue bound is in time, for camera (1200 bytes) and robot (227 bytes) packets alike. netem `rate` (tc-netem(8): "a replacement for TBF") bounds the queue in packets only (`limit`). |
| Edge rate | 6 Mbit/s | Carries the camera at normal load (4 Mbit/s) plus the robot (about 0.2 Mbit/s) and margin: B/B works at low load. Does not carry the camera at high load (8 Mbit/s): B/B fails at high load (Ali's item a). |
| Camera load | 4 Mbit/s normal (`CAM_RATE=4M`); load step to 8 Mbit/s in the timelines | New timeline step `cam-load <Mbit/s|off>`: a second UDP UL stream from UE1 to DN port 5201 (in the camera filter `5201-5202`, so it moves with the camera TI and the counters count it as camera). Port 5201 is the camera DL port of `tools/traffic.sh:16`; it is free with `CAM_DIR=ul`. 8 Mbit/s is far below the UL limit (about 21 Mbit/s); V6 (rt ≥ 0.98) checks the lab. |
| Central rate (A full) | 3 Mbit/s | Below the camera at normal load (4 Mbit/s): about 25 % camera loss, a clear C2 signal. |
| Latency | 50 ms | Below the camera PDB (5QI 4: 300 ms), far above the robot deadline (10 ms): a robot packet behind the camera queue misses its deadline, so the conflict is visible. |
| Burst | 10 kbyte | tc-tbf(8) "burst": "The minimum buffer size can be calculated by dividing the rate by HZ"; "For 10mbit/s on Intel, you need at least 10kbyte buffer". CONFIG_HZ=1000 on this host: 6 Mbit/s needs ≥ 750 bytes. T3 checks the rate. |
| Conflict with `fault` | The runner refuses a timeline with `fault x` and `rate x` for the same exit | Both use the root qdisc of the same devices (`Core/exp/lib/fault.sh:3-4`). |
| Checks | V15: each rate step worked; no tbf stays after the run (`Core/exp/lib/valid.sh` `v15_rate`). Counters of each limit (sent, dropped) in `rate-steps.txt` and `rate-post.txt` of the run. | Same form as V12 and V13 |

## 6. Per-flow state

The state is per flow already (`decide/stability.py` FlowStab, `decide/rules.py` RuleMem, `act.py` pending, `state.py` serving; refactor of 9 Dec). New:

- Camera: own hold (10 s), own confirmation (camera counters: 80 % of the camera packets on the new exit within 3 s), own block per exit with its end time and its doubling (section 4.3). The snapshot has `blocked_until` per point.
- Ping-pong guard per flow: hold, the block of a full exit, the doubling after a failed trial.
- One move per window in total (section 3 item 1).
- Conflict "B/B makes B full": section 3 items 3 and 4 (the camera leaves first, then the robot is checked again).

## 7. KPIs per flow

| Flow | KPI | Source |
|---|---|---|
| Robot | share within 10 ms UL / DL, longest outage, per phase | as today (`m_kpi_robot`, `m_outage`) |
| Camera | delivered throughput and loss % per phase | counters: delivered (DN, both exits) against sent (UE1), × 1200 bytes |
| Both | moves per flow, time on each exit, longest gap at a camera move | decision log, counters |

Summary columns (as built, `Core/exp/core-run.sh` and `Core/exp/lib/kpi_phases.py`): `cam_tput_mbps` (camera packets at the DN × 1200 bytes / time), `cam_core_loss_pct` (1 − at the DN / into the PSAs), `cam_share_b`, `both_ok_pct`, `moves_rob`, `moves_cam`. The runner keeps the old `summary.csv` as `summary-old-<time>.csv` when the header changes. One "phase" line per timeline phase in `kpi.txt` of each run.

Combined KPI `both_ok_pct`: share of the seconds (counter intervals, about 1 s) in which both flows meet their target: robot UL share within 10 ms ≥ 50 % (`KPI_ROB_MIN_PCT`, the C1 limit) and camera core loss < 5 % (`KPI_CAM_MAX_LOSS_PCT`). The first camera interval (partial, iperf3 start) is left out.

## 8. Scenarios (Ali's item e)

Modes: `b0` (A/A), `static` (B/A: robot on PSA-B, camera on PSA-A), `edge` (B/B, new routing file `Core/config/uerouting.edge.yaml`: UE1 and UE2 to PSA-B), `ctrl`. Camera 4 Mbit/s UL in all timelines. Edge limit 6 Mbit/s for the whole run in all C2 timelines: a new run setting `RATE_B_MBIT=6` (start value, set before t0 and removed after the run, as `N9_DELAY_MS`), not a timeline step at 0 s: check V14 item a allows no step before 20 s. The robot is on PSA-A during the calibration, so the edge limit does not change the reference.

| Timeline | Steps | b0 (A/A) | static (B/A) | edge (B/B) | ctrl, expected |
|---|---|---|---|---|---|
| `c2-central-full` | 20 rate a 3; 60 rate a off; 170 end (140 s in the design; changed to 170 s because the trial waits 2 block times while the robot is on A, section 4.3) | camera loss and robot queue on A (20 to 60 s) | camera loss on A (20 to 60 s) | good | camera to B after about 3 s (C2), robot stays on A (A carries the robot when the camera is gone); camera trial return to A about 142 s (last full mark about 23 s + 2 × 60 s) |
| `c2-protect` | 20 rate a 3; 40 rate a off; 50 n9 10; 70 cam-load 4; 100 cam-load off; 110 n9 0; 150 end | robot slow from 50 s | good from 50 s (camera on A has no limit after 40 s) | robot queue and camera loss from 70 s | camera to B (20 s); robot to B (C1, about 53 s; B/B at 4.2 Mbit/s fits); from 70 s B is full: the camera moves first, to A (slow, but the camera has 300 ms): only a camera move protects the robot |
| `c2-mixed` | 20 rate a 3; 50 rate a off; 50 n9 10; 80 cam-load 4; 110 cam-load off; 110 n9 0; 140 end | fails 20 to 110 s | camera fails 20 to 50 s | fails 80 to 110 s | near the best fixed setup in each phase; main comparison |
| `c1-delay` with `CAM_RATE=4M` | as today | | | | regression: the robot decisions of C1 and C4 as with 1 Mbit/s |

Note: in `c2-protect`, `static` is good from 50 s. This timeline shows that the controller makes the right choice under a conflict; `c2-mixed` shows that each fixed setup fails in one phase.

## 9. Runner changes (`Core/exp/`)

Done on 9 Dec for T3 (test tooling, no controller code): timeline step `rate` (`lib/rate.sh`), check V15, `rate-steps.txt`, `rate-post.txt`; the runner refuses `fault` and `rate` for the same exit; timelines `ti-both`, `t3-rate`.

Done on 9 Dec (approved, commit `bfecc56`; the list below was the proposal):

- V5 per flow: already per flow and direction (`core-run.sh`, `v5_exit` calls); add the expected exit of the camera for mode `edge` (`exp_exit`).
- Counters: `cam_psa_a`, `cam_psa_b` (PSA namespaces, section 4.1): done 9 Dec.
- V9 per flow: already counts each subscription ID; add the result per flow to the output line.
- Step `cam-load <Mbit/s|off>` (section 5), setting `RATE_B_MBIT` (section 8), mode `edge`, camera KPIs from the counters, summary columns of section 7.
- Controller: `decide/__init__.py` gets the order of section 3; `decide/rules.py` gets C2 and the camera return; the snapshot gets the camera metrics per exit (`psa_a`, `psa_b`, `delivered_a`, `delivered_b`, delivered share over the window). No change to C1, C3, C4.
- Before the code is used: `Core/ctrl/test/refactor_check.sh` on the runs of 8 Dec (camera 1 Mbit/s, no limit): the robot decisions must not change (C2 does not fire).

## 10. Lab limits (to add to `notes/phase5-stage3-core-runner.md` section 9)

1. QoS is signalled, not enforced: the OAI scheduler ignores 5QI, PDB and GFBR, and the UPF (gtp5g) has QoS off (`notes/ran-ts-test-plan.md:79`). Thus the robot and the camera share a full exit with no priority: the steering is the only protection.
2. One DN server (10.150.0.2) behind both exits. In a real network the edge and the central server are different hosts; here the DN replies through the link of the last uplink packet (`RAN/interfaces/netns.sh:48-76`).
3. DL-only flows do not move with TI in this lab: the DN sends the downlink of a connection through the link of its last uplink packet (`notes/phase5-stage3-core-runner.md` section 8 item 5). Thus the camera is UL (`CAM_DIR=ul`).
4. UE1 on DU1 and UE2 on DU2, cross links 40 dB in the core runs (`HUB_INIT` default of `Core/exp/core-run.sh`, decided 9 Dec): no UL interference between the cells. At 10 dB (the RAN lab default) the camera UL interferes with the robot UL at DU2 (same carrier, same UL slots; `tools/rfsim-hub/rfsim-hub.cpp:6`): camera 1 → 8 Mbit/s raised the UL retransmissions of UE2 from 0.04 % to 8.15 %, its UL MCS fell from 28 to 16, and the robot UL share within 10 ms fell from 90.3 % to 65.1 %. At 40 dB: 0.00 % retransmissions and MCS 28 at both rates; robot UL within 10 ms 96.0 % (1 Mbit/s) and 91.4 % (8 Mbit/s), 1 run each (runs `idle-b0-20261209-121414`, `-121616`, `-121817`, `-122018`). Same effect as Phase 4 W10 (`notes/ran-ts-test-plan.md` section 7.2 item 6). The RAN controller needs the neighbour cell within a few dB, so the combination phase goes back to the co-channel setup and the interference returns there.
5. The capacity limit is a tbf on N6, not a real link; the queue bound (50 ms) and the rates are our choice.
6. The robot UL radio tail (2 % to 13 % misses of 10 ms on a good path) stays (`notes/phase5-stage5-core-ctrl.md` section 7).
7. The camera "sent" counter is in the PSA (section 4.1): C2 sees only the loss between the PSA and the DN, not the radio, N3 or N9.
8. The robot UL stops for about 30 ms every 2.585 s, in all modes (section 12 item 2). Some of these stops put UE2 for 2 s to 3 s into a state in which every second robot packet waits one more 5 ms TDD period (robot UL share within 10 ms 50 % to 60 % in these seconds). Same rate in all modes, so the comparison of the modes stays fair. Cause: hypothesis, the UE blind search for new neighbour cells (section 12 item 2).
9. The hub, the RAN, the core and the controller share one host. A remote login (SSH) during a run can lower the hub rt below 0.98 (section 12 item 1); check V6 then marks the run as not valid.

## 11. Batch of 9 Dec (C2 timelines, 3 valid runs per mode)

Runs: `results/core-exp/c2-*-20261209-14*` to `-16*`, `c1-delay-ctrl-min-20261209-16*`; rows in `results/core-exp/summary.csv`. Settings: `CAM_RATE=4M RATE_B_MBIT=6`, cross links 40 dB, probe 20 ms. 42 runs, 39 valid; the 3 not valid runs (check V6, rt below 0.98, all mode `ctrl-min`) were repeated by the runner (cause: section 12 item 1).

Whole run, valid runs (range over the 3 runs):

| Timeline | Mode | both_ok_pct | Robot UL within 10 ms | Camera core loss |
|---|---|---|---|---|
| `c2-central-full` | b0 | 75.4 | 69.1 % to 72.0 % | 7.6 % |
| | static | 75.4 to 76.0 | 90.6 % to 92.2 % | 6.5 % |
| | edge | 100.0 | 91.3 % to 92.8 % | 0.0 % |
| | ctrl-min | 97.6 | 90.9 % to 91.5 % | 0.6 % |
| `c2-protect` | b0 | 45.3 | 42.7 % to 44.2 % | 3.6 % |
| | static | 85.8 to 86.5 | 90.9 % to 94.0 % | 3.1 % |
| | edge | 79.7 | 70.9 % to 74.7 % | 9.9 % |
| | ctrl-min | 93.9 | 86.7 % to 88.6 % | 1.0 % |
| `c2-mixed` | b0 | 34.8 to 35.5 | 31.2 % to 32.5 % | 5.7 % |
| | static | 77.5 to 78.3 | 88.8 % to 94.2 % | 4.9 % |
| | edge | 77.5 to 78.3 | 69.6 % to 74.3 % | 10.5 % |
| | ctrl-min | 93.5 | 85.8 % to 87.1 % | 1.1 % |

Result: each fixed setup fails in at least one timeline; `ctrl-min` keeps both flows in target in 93.5 % to 97.6 % of the seconds in all three. `edge` is the best setup only when the central exit alone is limited (`c2-central-full`); when the edge is full (`c2-protect` 70 s to 100 s, `c2-mixed` 80 s to 110 s) the robot has 1.6 % within 10 ms and the camera loses 29.7 %.

Moves of `ctrl-min` (same second in all valid runs, time from t0):

| Timeline | Camera to B (C2) | Robot to B (C1) | Camera to A | Robot to A (C4) |
|---|---|---|---|---|
| `c2-central-full` | 23.1 s | none (stays on A) | 143.1 s to 144.1 s (trial return, good: block time back to 60 s 10 s to 11 s later) | none |
| `c2-protect` | 23.1 s | 53.1 s | 72.1 s (C2 with the robot-first exception: PSA-A still blocked) | 121.1 s to 123.1 s |
| `c2-mixed` | 23.1 s | 53.1 s | 82.1 s (same exception) | 121.1 s to 124.1 s |

Regression `c1-delay` with the 4 Mbit/s camera (`ctrl-min`, runs `-162224`, `-162527`, `-162830`): robot to B 23.1 s, back 80.1 s to 81.1 s; robot UL within 10 ms 91.0 % to 91.6 % (runs of 8 Dec with 1 Mbit/s, mode `ctrl`: 90.8 % to 91.3 %). The camera does not change the C1 and C4 decisions.

**This conclusion is not proven (audit of 18 Dec, F22).** The numbers are correct, but the two groups differ in four settings and not only in the upload of UE1 (the camera):

| Setting | Runs of 8 Dec | Runs of 9 Dec |
|---|---|---|
| Upload of UE1 | 1 Mbit/s | 4 Mbit/s |
| Rule for C1 and C4 | share rule (mode `ctrl`) | minimum rule (mode `ctrl-min`) |
| Path loss to the other cell | 10 dB | 40 dB |
| Probe interval | 100 ms | 20 ms |

Why this matters: the mode changes the C1 and C4 rules themselves, and the probe gives C4 its input. Thus an effect of the larger upload can be hidden by an effect of another setting. The comparison shows only that the final setup of 9 Dec gives about the same result as the setup of 8 Dec. A check that decides it: `c1-delay`, mode `ctrl-min`, 40 dB and 20 ms, once with 1 Mbit/s and once with 4 Mbit/s. No such pair of runs exists.

More runs (12 Dec, git 5abf378; added on 18 Dec): 2 more valid runs for each mode and each timeline of the table, so 5 runs in total. The share of seconds with both flows in target agrees with the table within 0.7 points: `ctrl-min` 97.6 (`c2-central-full`), 93.9 (`c2-protect`), 92.8 and 93.5 (`c2-mixed`); `static` 76.0, 85.8 to 86.5, 77.5; `edge` 100.0, 79.7, 78.3; `b0` 75.4, 45.3, 34.8. C1 and C2 of 12 Dec have the changes of 10 Dec, so report them as a repetition and not as the same code.

## 12. Problems found in the batch and their causes

1. Hub rt below 0.98 in 3 runs, all `ctrl-min` (0 of 27 runs of the other modes). Cause: remote logins, not the controller. Each of the 3 low windows (`c2-protect-ctrl-min-20261209-152419` rt 0.931, `c2-mixed-ctrl-min-20261209-160913` 0.978, `c1-delay-ctrl-min-20261209-161921` 0.979) starts within 10 s after the first SSH login of a burst from the same remote host (system journal: 15:25:10, 16:10:02, 16:20:50; at 15:25:10 also the Ubuntu release check `check-new-release-gtk` started: the worst window). Later logins of the same burst (16:11:05, 16:12:15, 16:22:50, 16:24:59) and the login at 14:30:31 gave no low window. The valid `ctrl-min` runs have the same lowest rt as the other modes (0.982 to 0.983). That 3 of 4 login bursts fell into `ctrl-min` runs is timing (the batch order puts `ctrl-min` last in each timeline). Rule for later batches: no remote login while a batch runs, or accept the repeated runs.
2. Robot UL stop every 2.585 s (lab limit 8). Measured in `c2-mixed-*-20261209-13*` (modes ctrl, static, edge): spacing 2.57 s to 2.62 s, peak 15 ms to 40 ms, about 4 UL packets held for about 30 ms and then sent together (31, 21, 14, 8 ms); the DL and the radio stay good (DU2: 0 UL errors, 0 DTX, BLER 0, MCS 28); the probe of the same UE stops at the same time. 2.585 s × rt 0.99 = 2.56 s = 256 frames. Hypothesis: the UE blind search for new neighbour cells. Evidence: the UE starts the search when `frame_rx % 256 == 0` (`upstream/oai/openair1/SCHED_NR_UE/phy_procedures_nr_ue.c:1245-1255`) as a task in the UE thread pool; the full search runs for a neighbour entry with an unknown PCI (`upstream/oai/openair1/PHY/NR_UE_ESTIMATION/nr_ue_measurements.c:900-950`). The CU sends a periodical report on every measurement object, the serving cell first (`RAN/cu/neighbour.conf:57-58`; `upstream/oai/openair2/RRC/NR/MESSAGES/asn1_msg.c:1254-1262`); the serving object lists only the serving PCI, the UE skips it, and with no neighbour yet it adds an entry with an unknown PCI (`upstream/oai/openair2/RRC/NR_UE/rrc_UE.c:1709-1716`, TS 38.133 9.2.1). No other 256-frame action was found in the UE loop or in the gNB schedulers. Check that decides it: one run `c2-mixed`, mode static, with `UE1_EXTRA='--disable-blind-search' UE2_EXTRA='--disable-blind-search'` (`upstream/oai/executables/nr-uesoftmodem.h:87`, `tools/lab-up.sh:97-101`); the stops at 2.585 s must stop. Lab change: needs Ali's decision; before any RAN run, check the handover (the RAN controller needs the neighbour measurement).
   **Result of the check (runs of 9 Dec 21:08 to 21:25, evaluated on 18 Dec): confirmed.** `c2-mixed`, `static`, 140 s per run: with the blind search 54 to 55 UL stops above 15 ms per run, 2.56 s to 2.62 s apart (5 runs of 9 and 12 Dec); without it 0 stops in 3 of 3 runs. UL within 10 ms rises from 88.8 % to 94.2 % to 95.3 % to 99.2 %. In `ctrl-min` without the blind search (2 valid runs) the stops are also gone, and UL within 10 ms is 93.0 % to 93.5 % (with it: 85.8 % to 87.1 %). The final batches of phase 6 use the blind search, because the RAN controller needs the neighbour cells.
3. Robot UL within 10 ms of `ctrl-min` 3 to 5 points below `static`. Cause: the detection time before each move. Seconds of robot traffic missed (sum of (100 % − share within 10 ms) per second, mean of 3 runs), `c2-mixed`: ctrl 18.9 s, static 12.2 s; of the difference of 6.7 s, 2.3 s are in 20 s to 27 s (robot on A behind the camera queue until the camera leaves at 23.1 s), 2.5 s in 50 s to 57 s (C1 detects the N9 delay, move at 53.1 s), 0.9 s in 80 s to 86 s (B full until the camera leaves at 82.1 s). `c2-protect`: 18.6 s against 11.7 s, the same three windows give 6.6 s. Outside these windows `ctrl-min` is the same as `static` within about 1 s. This is the cost of the 3 s detection (C2: 3 s window, 2 decisions; C1: 3 windows), the price for no false moves; no change proposed.
4. `both_ok_pct` of the phase 0 s to 20 s is 94.7 % in `b0` and `ctrl-min` though nothing is limited. Cause: `Core/exp/lib/kpi_phases.py:159-160` puts a counter interval into the phase in which it starts; the interval 19.24 s to 20.25 s starts before the step at 20 s and already has 6.1 % camera loss. The whole-run value is not changed. Possible fix (not made): put an interval into the phase that holds its end, because the effect of a step comes after the step.

## 13. Edge cases not handled or not tested, and the tests

Update of 18 Dec: most of these cases have runs since 9 Dec (`results/core-exp/`, mode `ctrl-min`, `CAM_RATE=4M`). "Both good" = share of seconds with both flows in target. The moves are counted in `decisions.csv`. `moves_cam` in `summary.csv` is one higher when UE1 ends on PSA-B, because the controller deletes its request at the end.

| Edge case | Timeline | Valid runs | Both good | Result |
|---|---|---|---|---|
| UE2 moves to a full PSA | `e-ue2-into-full-b` | 3 of 4 | 84.8 % | UE2 moves at about 52 s, and UE1 leaves the full PSA 3 s later, as planned |
| Failed trial of UE1, doubling of the block | `e-trial-fail` | 4 of 4 | 94.2 %, after the fix of 10 Dec 95.3 % | Before the fix UE2 moved too (2 moves); after it 0 moves of UE2 |
| Both PSAs full for UE1 | `e-both-full` | 4 of 4 | 31.7 % | No PSA has room for UE1 from 40 s to 150 s, so no move can help. UE1 moves 5 times before the fix of 10 Dec, 3 times after it (as planned) |
| Fault on the PSA of UE1 | `e-fault-ue1` | 3 of 3 | 94.6 % | Both UEs leave the PSA with the fault |
| Long run with load steps | `e-long` | 3 of 4 | 55.4 to 55.6 % (`static` 53.0, `b0` 46.5) | Both PSAs are full for 240 s. UE1 moves 7 times, UE2 2 times. In the 240 s the tries of UE1 get rarer (block 60 s, then 120 s), as planned |
| Load on and off every 3 s | `e-bursty` | 1 of 1 | 68.0 % (`static` 68.0, `b0` 67.5) | UE1 moves 3 times (the plan: at most 3), UE2 0 times. Each burst fills the PSA that UE1 uses, so the controller gives no gain |
| UE1 below 100 packets per 3 s | `e-low-rate` | 0 of 3 (check V5) | - | No valid result. Still a limit of C2 |

The table below is the state of 9 Dec, before these runs.

| Edge case | State | Importance | Next step |
|---|---|---|---|
| Robot moves to a full exit | C1 checks only the robot's own block of PSA-B (`Core/ctrl/decide/rules.py:113`), not a full mark of the camera on B. If the camera fills B, the robot-first exception (section 4.2) moves the camera away after the robot arrives (about 3 s to 6 s of robot misses). A full B without the camera on it is not seen. | High: harms the higher-priority flow | Test first (timeline: camera on B, B limited, then the N9 delay on A); code only if the robot loss is large |
| Failed camera trial, doubling of the block | Code and unit tests (`Core/ctrl/test/test_decide.py`), never in the lab | High: untested path, ping-pong risk | Timeline `c2-trial-fail`: PSA-A limited longer than the trial wait |
| Both exits full for the camera | Camera stays (section 4.2), not tested | Medium | Timeline `c2-both-full`: rate a and rate b below the camera rate; check no ping-pong |
| Fault on the camera's exit | C3 is for the robot only; C2 sees 0 % delivered and moves the camera, not tested | Medium | `fault a` with the camera on A, `fault b` with the camera on B |
| Loss before the PSA (N3, N9, radio), camera below 100 packets per 3 s | C2 does not see it (lab limit 7; section 4.2) | Low in this lab (no loss on these links; a small camera does not fill an exit) | Document only |
| Robot-first move to an exit that is still full | Accepted by design (camera loss, PDB 300 ms) | Low | Seen in the timelines above when it happens |

Other tests: `c1-mild` with the 4 Mbit/s camera; one long run (done: `e-long`); 5 or more runs per mode for the thesis statistics (done for `c2-*`: section 11); `Core/ctrl/test/refactor_check.sh` after each controller change.
