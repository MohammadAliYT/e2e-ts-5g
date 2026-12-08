# Phase 5, Stage 3: core experiment runner and run validity

Status: design approved in principle by Ali on 8 Dec 2026 (folder structure, modes, checks V1–V10, temporary mangle chain). Also approved on 8 Dec: check V11, and a fixed delay with `tc netem` on the N9 link between the I-UPF and PSA-A (section 4.1). Additions made after an approval are marked "(new, not approved)". Code: `Core/exp/lib/` (common, valid, measure, n9delay) and `Core/exp/test/lib-test.sh`, tested live on 8 Dec. `Core/exp/core-run.sh` (modes `b0` and `static`) and the timelines `idle`, `ti-rob` and `ti-cam` were tested on 8 Dec (section 10). Decisions for the core controller: `notes/adr/ADR-001-core-only-controller.md` (draft).

Abbreviations: AF = application function, CN = core network, DN = data network, DNAI = DN access identifier, GPSI = generic public subscription identifier, KPI = key performance indicator, MSISDN = mobile station international subscriber directory number, NEF = network exposure function, NRF = network repository function, PCC = policy and charging control, PCF = policy control function, PDB = packet delay budget, PDR = packet detection rule, PFCP = packet forwarding control protocol, GTP-U = GPRS tunnelling protocol, user plane, GPRS = general packet radio service, PSA = PDU session anchor, PDU = protocol data unit, QER = QoS enforcement rule, QFI = QoS flow identifier, QoS = quality of service, RTT = round-trip time, rt = real-time factor of the RFsim hub, SMF = session management function, SUPI = subscription permanent identifier, TI = traffic influence, TOS = type of service, UDP = user datagram protocol, UDM = unified data management, UDR = unified data repository, UE = user equipment, ULCL = uplink classifier, UPF = user plane function, 5QI = 5G QoS identifier.

## 1. Scope and placement

The runner is a separate part of the repo. It does not change `Controller/`, `tools/` or `tools/scenario.sh`. It calls these scripts without a change: `tools/lab-up.sh`, `tools/lab-down.sh`, `tools/urllc.sh`, `tools/traffic.sh`, `tools/core-precheck.sh`, `tools/irtt-summary.py`.

| File | Job |
|---|---|
| `Core/exp/core-run.sh` | Runs one scenario for each mode and run. Writes one summary line per run. |
| `Core/exp/lib/valid.sh` | Validity checks (functions only). |
| `Core/exp/lib/common.sh` | Values that the runner, the checks and the measurements share: expected exit for each mode, mode file value, counter columns, N9 link ends, expected subscriber data. Added on 8 Dec with the OK of Ali. |
| `Core/exp/lib/n9delay.sh` | N9 delay: set, show and remove the netem qdisc (section 4.1). |
| `Core/exp/lib/measure.sh` | Per-flow counters, N4 capture, traffic start and stop, KPI extraction. |
| `Core/exp/core-batch.sh` | Reads a plan file and calls `core-run.sh` for each line (same plan form as `tools/batch.sh`). |
| `Core/exp/plans/`, `Core/exp/scenarios/` | Plan files and timelines. |
| `results/core-exp/` | One folder per run and `summary.csv`. |

## 2. Flows and UEs

| Flow | UE | Traffic | Policy (MongoDB `policyData.ues`) | Sources |
|---|---|---|---|---|
| Camera | UE1 (`imsi-208930000000001`) | iperf3 UDP, DN port 5201 (DL) and 5202 (UL) | filter `10.150.0.2/32 5201-5202`, precedence 128, 5QI 4 (GBR) | test plan D1 (`notes/ran-ts-test-plan.md:64`); `tools/traffic.sh:5`, `:16` |
| Robot | UE2 (`imsi-208930000000002`) | irtt, 227-byte payload every 10 ms, DN port 2112 | filter `10.150.0.2/32 2112-2112`, precedence 128, 5QI 82 (delay-critical GBR) | test plan D2 (`notes/ran-ts-test-plan.md:65`); `tools/urllc.sh:6`, `:22-23` |

The I-UPF receives one PDR for each flow with precedence 128 (camera: PFCP capture `results/h3/20261207-223822-udr/n4.pcap` frame 35, QER 3; robot: frame 39 of the same capture, QER 3 of UE2).

Records with precedence 127 (checked on 8 Dec):

- The policy data has a second record for UE1 with the same filter `5201-5202`, precedence 127, 5QI 7, and a record for UE2 with filter `1.1.1.1/32`, precedence 127, 5QI 7. Both are for the S-NSSAI (single network slice selection assistance information) `01112233`. The flow, QoS and charging data of that slice are 8 records: `flowRule` 2, `qosFlow` 2, `chargingData` 4.
- Origin: the default subscriber profile of the webconsole has a second slice 1/112233 with filter `1.1.1.1/32`, precedence 127, 5QI 7 (`webconsole/frontend/src/lib/dtos/profile.ts:457-488`). Hypothesis: the camera filter in the UE1 record is a manual change in the webconsole. No repo script writes these records.
- Effect now: none. The PCF reads the flow rules by UE, S-NSSAI and DNN (data network name) (`NFs/pcf/internal/sbi/processor/smpolicy.go:176`). The CU and the DUs offer only the slice 1/0x010203 (`RAN/cu/cu.conf:15`, `RAN/du/du1.conf:21`, `RAN/du/du2.conf:21`), and the UE log shows `NSSAI 1.66051` (0x010203). This agrees with the PFCP capture: no PDR with precedence 127.
- Action: remove the 8 records of the slice `01112233` (export them to `results/db-backup/` first). Nothing in the lab uses them. A lower precedence value gives a higher priority, so a record with precedence 127 must not stay as a hidden override. Check V11 makes sure that they are absent.

The policy data is in MongoDB only, not in a repo file (see section 9, item 11).

## 3. Steering candidates

Both flows are steering candidates. The robot flow is the first candidate. The camera flow can be a candidate in Stage 4/5. The runner and the counters must not assume that only the robot flow moves:

- The counters measure each flow on each exit (section 6).
- Check V5 has an expected exit for each flow and mode.
- The KPIs and `summary.csv` have one column set for each flow (exit share, move times, delay or rate).
- Check V9 counts TI requests for each flow.
- To move the camera flow with TI, the AF sends the camera filter text `permit out ip from 10.150.0.2/32 5201-5202 to assigned`. The PCF attach patch matches this filter as it matches the robot filter. Confirmed on 8 Dec (section 8, item 5): the SMF sent the filter `5201-5202` to the I-UPF at the TI request, and the camera uplink moved to PSA-B.
- Limit: a TI move changes the uplink path at once. The downlink of a connection follows its last uplink packet (connection mark in the DN, section 9, item 15). A flow with downlink data and almost no uplink packets stays on its first exit (section 8, item 5).

## 4. Modes

Each mode needs its own core configuration. `tools/lab-up.sh` stops when a running core has another mode (`tools/lab-up.sh:47-53`). The runner restarts the core (`tools/lab-down.sh all`) only when the mode changes. In one mode it restarts only the RAN for each run, as `tools/scenario.sh:209-210`.

| Mode | Core start | Expected exit at t = 0: robot / camera |
|---|---|---|
| `b0` | `CORE_MODE=ulcl`, no `UEROUTING` (mode file `ulcl `) | PSA-A / PSA-A |
| `static` | `UEROUTING=uerouting.static.yaml` | PSA-B / PSA-A |
| `ctrl` | as `b0`, and the core controller (AF) runs | PSA-A / PSA-A, then the controller decides |

All modes: `A3_MODE=none`, UE1 on DU1, UE2 on DU2 (radio fixed), `SMF_LEVEL=warn` (`Core/run-core.sh:8-9`).

### 4.1 Delay of the central path (N9 delay)

Decided by Ali on 8 Dec: PSA-A is the central core, PSA-B is the local campus edge. A fixed delay on the N9 link between the I-UPF and PSA-A shows this difference. Each mode runs with a delay value `N9_DELAY_MS`. Runs with 0 ms stay in the plan as the "cost of a move" case (gap and loss of a move, no delay gain).

Link and N4:

- The N9 traffic and the N4 (PFCP) traffic use the same link. PSA-A uses 10.100.0.12 for PFCP and GTP-U (`Core/config/upfcfg.psa-a.yaml:6`, `:15`) on the veth `v-psaa-core` (`RAN/interfaces/netns.sh:103`). The I-UPF uses one veth `v-upf-core` for N3, N4 and N9 (`RAN/interfaces/netns.sh:95`).
- Thus a delay on the full device also delays PFCP. The delay must apply only to GTP-U (UDP port 2152) to the other UPF. The filter does not include N3 to the CU (10.100.0.2), N9 to PSA-B (10.100.0.13), or PFCP to the SMF (10.100.0.1, UDP port 8805).

Method (`tc-netem(8)`, `tc-prio(8)`, iproute2 5.15):

- netem delays the packets that go out of a device (egress). Thus the runner sets it on both ends: I-UPF namespace (`e2e-upf`, device `v-upf-core`, destination 10.100.0.12) and PSA-A namespace (`e2e-psa-a`, device `v-psaa-core`, destination 10.100.0.11).
- `tc-netem(8)`: "It is possible to selectively apply impairment using traffic classification": a `prio` qdisc, netem on one band, a `u32` filter.
- The default priomap of `prio` (`1 2 2 2 1 2 0 0 1 1 1 1 1 1 1 1`, `tc-prio(8)`) sends some TOS priorities to band 1:3. Thus netem is on band 1:4 of a 4-band `prio`. Only the filter sends packets to band 1:4.
- A fixed delay without jitter does not reorder packets (`tc-netem(8)` connects reordering to jitter).
- `limit 1000` is set explicitly (`tc-netem(8)` gives no default). At about 25 Mbit/s and 10 ms the queue holds about 21 packets.

Commands for one end (the other end: `e2e-psa-a`, `v-psaa-core`, `dst 10.100.0.11/32`):

```bash
ip netns exec e2e-upf tc qdisc add dev v-upf-core root handle 1: prio bands 4 priomap 1 2 2 2 1 2 0 0 1 1 1 1 1 1 1 1
ip netns exec e2e-upf tc qdisc add dev v-upf-core parent 1:4 handle 40: netem delay 10ms limit 1000
ip netns exec e2e-upf tc filter add dev v-upf-core parent 1: protocol ip prio 1 u32 match ip dst 10.100.0.12/32 match ip protocol 17 0xff match ip dport 2152 0xffff flowid 1:4
```

Placement: `Core/exp/lib/n9delay.sh`. The runner sets the delay after the lab start, writes the value in the run data and removes the `prio` qdisc in the exit trap (as the `E2E_CORE` chain). `RAN/interfaces/netns.sh` does not change.

Hypotheses, confirmed by the pre-test of 8 Dec (section 10, step 4; `results/core-exp/libtest-20261208-113008`):

- The GTP-U packets of gtp5g go through the qdisc of the veth. Confirmed: the netem class sent 3908 packets on the I-UPF end (robot UL, about 40 s on PSA-A at 100 packets/s) and 10162 packets on the PSA-A end (robot DL and camera DL).
- The GTP-U packets have no IP options. The `u32` match `ip dport` needs a 20-byte IP header. Confirmed: the netem class sent packets (see above), and the robot delay on PSA-A increased by 10 ms (below).
- The filter does not delay PFCP. Confirmed: PFCP heartbeat request to response time 0.078 ms mean, 0.113 ms max at PSA-A (7 heartbeats); I-UPF 0.079 ms, PSA-B 0.106 ms.

Delay value (new, not approved): 10 ms one-way in each direction (RTT on PSA-A about 20 ms longer).

Result of the pre-test with 10 ms (irtt one-way delay of the robot flow, p50; in brackets the 0 ms values of `results/h3/20261207-223822-udr`):

| Path | UL p50 | DL p50 | Within 10 ms UL / DL |
|---|---|---|---|
| PSA-A before the TI | 16.21 ms (6.06) | 13.58 ms (3.63) | 0.0 % / 0.0 % |
| PSA-B during the TI | 5.92 ms (5.16) | 3.61 ms (3.60) | 92.3 % / 99.4 % |
| PSA-A after the TI | 15.72 ms (4.88) | 13.55 ms (3.65) | 0.1 % / 0.1 % |

The delay on PSA-A increased by about 10 ms in each direction. The delay on PSA-B did not change.

- TS 23.501 Table 5.7.4-1, NOTE 7: a UPF "close" to the 5G-AN is at "roughly 10 ms". NOTE 4 (5QI 82) uses a CN PDB of 1 ms, as an edge site (PSA-B). Hypothesis: the text is as in the official 3GPP version. It was read on a mirror of v20.2.0. Check: compare with the official TS 23.501 version that the thesis cites.
- Measurement with 0 ms (H3 runs, irtt, client and server on the same host clock, so one-way values are correct). Run `results/h3/20261207-223822-udr`, robot one-way delay p50 / p99: PSA-A before the TI UL 6.06 / 19.09 ms, DL 3.63 / 5.55 ms; PSA-B UL 5.16 / 15.94 ms, DL 3.60 / 5.15 ms; PSA-A after the TI UL 4.88 / 15.73 ms, DL 3.65 / 5.38 ms. At 0 ms the two paths are the same.
- Smallest one-way delay: UL 1.44 ms, DL 1.75 ms. With 10 ms on N9, all robot packets on PSA-A are later than 10 ms. PSA-A misses 10 ms for 99 % of the packets from about 7.7 ms (DL) and 8.3 ms (UL). 10 ms gives a margin.
- Limit: PSA-B does not meet 10 ms for all packets. DL meets it at p99. UL misses it for 4 % to 7 % of the packets at 0 ms, because of the radio. Thus the KPI is the share within 10 ms in each direction, not a pass or fail value.
- Optional second value: 20 ms (TS 23.501 NOTE 13, the CN PDB of 5QI 1 to 9).

## 5. Validity checks

A run is valid only if all checks pass. The runner repeats an invalid run, at most `MAX_RETRY` extra runs for each mode (as `tools/scenario.sh`).

| Check | What | Source |
|---|---|---|
| V1 | Lab start: both `ok UEn has IP` lines. | lab workflow skill; `tools/scenario.sh:211` |
| V2 | `results/core/mode` is the value for the mode. | `Core/run-core.sh:84`; `tools/lab-up.sh:47-53` |
| V3 | The NRF runs with `oauth: false`. | `Core/run-core.sh:36-40`; `tools/h3-ti-test.sh` |
| V4 | No traffic influence data in the UDR at the run start (`applicationData.influenceData` count = 0). If the count is not 0: restart the core and repeat the run. | `Core/run-core.sh:72-75` removes the data only at core start. Run `results/h3/20261207-230136-gpsi-preuse`: stored data moved the robot flow from t = 0. |
| V5 | Each flow is on its expected exit (section 4) in the first 10 s of the timeline: 80 % or more of its packets. | pass rule of `tools/core-precheck.sh:16`. `core-precheck.sh` does not run in mode `static` (`:24-31`). |
| V6 | hub rt ≥ 0.98 during the timeline. | test plan D11; `tools/scenario.sh:332-333` |
| V7 | Session kept: the same UE IP addresses before and after; no PFCP session establishment to the I-UPF (10.100.0.11) during the timeline. | `tools/h3-ti-test.sh` (IP check). Hypothesis for the PFCP part: a new PDU session starts with a session establishment at the I-UPF (SMF log "Add PSAAndULCL" at session start). Pre-test of 8 Dec: a TI move gives no establishment at the I-UPF (only one at PSA-B), so the check does not fail on a move. A session start in the timeline was not tested yet. |
| V8 | The irtt result and the iperf3 result exist. Different from `tools/scenario.sh` (an irtt failure keeps a run valid there), because the flow KPIs are the result here. | `tools/urllc.sh`, `tools/traffic.sh` result lines |
| V9 | Mode `ctrl`: the controller runs until the end; its decision log exists; each TI request it made has a DELETE with answer 204; the V4 count is 0 after it stops. | The NEF keeps its subscriptions in memory only (`Core/run-core.sh:73-74`). |
| V10 | Radio fixed: 0 handovers, 0 RRC re-establishments, the same serving DU at the start and at the end. | same log lines as `tools/scenario.sh:96-101` and `:314-315` |
| V11 | Subscriber data as expected before the first run of a core start: the flow rules and 5QIs of section 2, and the GPSI of each UE. The two lab UEs have exactly 2 flow rules, no flow rule with precedence lower than 128, and no record outside the S-NSSAI `01010203` (expected result of the query: `2 0`). | Approved by Ali on 8 Dec. The data is in MongoDB only (section 9, item 11). Records with precedence 127: section 2. |
| V12 (new, not approved) | N9 delay as planned: before the timeline, `tc qdisc` shows netem with `N9_DELAY_MS` on both ends (no qdisc for 0 ms); after the timeline, the packet counters of the netem class are above 0 on both ends; after the exit trap, no netem stays. | section 4.1 |

Option `PRECHECK=full`: once for each batch, before the first run, the 8-path pre-check (`tools/core-precheck.sh` with PSA-A, then with `uerouting.precheck-b.yaml`). It takes about 6 minutes (two core starts). If it fails, the batch stops.

## 6. Measurements

- Per-flow counters (approved): the runner adds temporary mangle chains in the DN namespace. They have one rule for each flow (robot UDP 2112, camera UDP 5201-5202), each exit (`v-dn-a`, `v-dn-b`) and each direction: 8 rules. The exit trap removes the chains. Two chains, not one: `iptables(8)` allows `-i` only in INPUT, FORWARD and PREROUTING, and `-o` only in FORWARD, OUTPUT and POSTROUTING. Thus `E2E_CORE_UL` (jump from PREROUTING) has the uplink rules and `E2E_CORE_DL` (jump from POSTROUTING) has the downlink rules (`Core/exp/lib/measure.sh`). `RAN/interfaces/netns.sh` does not change. Reason: the present DN counters count each exit for all flows together (`tools/h3-ti-test.sh`, sampler), so the share of one flow cannot be read when both flows use the same exit.
- N4 capture (UDP 8805, small): input for V7 and for the time of each move (PFCP message to PSA-B).
- Robot packet capture is optional (short snaplen), as in `tools/h3-ti-test.sh`. Camera: counters only.

## 7. KPIs

Robot flow (5QI 82):

- Deadline: TS 23.501 Table 5.7.4-1 gives 5QI 82 a PDB of 10 ms between the UE and the UPF that terminates N6. NOTE 4 of the table: subtract a static CN PDB of 1 ms to get the budget of the radio part (9 ms).
- Phase 4 used 9 ms, because it measured the effect of the RAN steering (`tools/irtt-summary.py:4`, `notes/ran-ts-comparison.md:171`, decision D10).
- Proposal (new, not approved): in Phase 5 the steering changes the CN path. So the main deadline is the full PDB, 10 ms one-way. irtt measures from the UE to the DN server, which is one veth hop after the N6 interface of the PSA (`tools/urllc.sh:6`). The 9 ms value stays as a second column, to compare with Phase 4. `tools/irtt-summary.py` takes the deadline as an argument, so no change is needed.
- Values for each run: share within 10 ms and within 9 ms (UL and DL), p50, p99, loss, longest gap at each move.

Camera flow (5QI 4): received rate, loss, jitter (iperf3).

Steering: share of each flow on PSA-B; time from each TI request to the first packet on the new exit; number of moves, TI requests and DELETEs (mode `ctrl`).

## 8. Open points

1. Timeline content: the steps that trigger the core rules C1 (delay), C2 (load), C3 (failure) and C4 (return) of the Stage 1 design. The step form is `<s> <step>` (`Core/exp/core-run.sh`, steps `end`, `ti-post`, `ti-delete`). The steps for C1–C4 are decided with the controller in Stage 4/5 (ADR). Timelines now: `idle` (no move) and `ti-rob` (one TI move at fixed times, to test the runner).
2. Delay of the central path: decided by Ali on 8 Dec, netem on N9 (section 4.1). Open: decision on the value. Proposal: 10 ms. The pre-test and the runs of 8 Dec show that with 10 ms the robot flow misses 10 ms on PSA-A for all packets and meets it on PSA-B for 99 % (DL) and 92 % to 95 % (UL).
3. MSISDN provisioning: `Core/exp/setup-gpsi.sh` sets the GPSI of each UE from `lib/common.sh` (`SUBSCRIBERS`) and shows the result. Check V11 makes sure that the GPSIs are correct before each run.
4. Move gap (8 Dec): the longest time between two robot replies in the 4 s (400 packets) after each TI step. No run lost a packet.

   | Run | Robot moves | At TI request | At DELETE |
   |---|---|---|---|
   | `ti-rob`, 10 ms (`ti-rob-b0-20261208-114310`, test plan step 2) | yes | 27.0 ms | 61.2 ms |
   | `ti-rob`, 0 ms (`ti-rob-b0-20261208-121343`) | yes | 45.4 ms | 44.7 ms |
   | `ti-cam`, 10 ms, camera DL (`ti-cam-b0-20261208-121542`) | no | 32.0 ms | 27.1 ms |
   | `ti-cam`, 10 ms, camera UL (`ti-cam-b0-20261208-121917`) | no | 27.6 ms | 33.3 ms |

   Without a robot move the longest gap is 27 ms to 33 ms (radio and rt jitter). With a move it is 27 ms to 61 ms. The hypothesis of 7 Dec (the move back to the longer path causes the 61 ms) is not confirmed: at 0 ms both moves give about 45 ms. Result: a move adds at most about 30 ms to one gap and loses no packet. Hypothesis: this is the time for the PFCP modification and the first packets on the new path. Check: more runs of `ti-rob` at 0 ms in Stage 5.
5. Camera TI (section 3), timeline `ti-cam` (TI request for the camera filter at 20 s, DELETE at 40 s):
   - Camera downlink (`CAM_DIR=dl`, `ti-cam-b0-20261208-121542`): TI request 201, DELETE 204, but the camera share on PSA-B is 0.000. The run is also invalid (V6, rt min 0.970). Cause: the core did its part (the N4 capture shows the PFCP modification with the filter `5201-5202` to the I-UPF at 20 s, as for the robot). The camera stream (iperf3 UDP, reverse mode) sent 1 uplink packet only, at the start, through PSA-A (`cam_ul_a=1`). The DN sends the downlink of a connection through the link of its last uplink packet (`RAN/interfaces/netns.sh:6`, `:71-76`). Thus the camera downlink stays on PSA-A. The robot sends uplink packets every 10 ms, so its downlink follows its uplink.
   - Camera uplink (`CAM_DIR=ul`, `ti-cam-b0-20261208-121917`): valid, rt min 0.986, TI 1/1. Camera share on PSA-B 0.341 (uplink packets on PSA-B from 20 s to 40 s), robot share 0.000, camera 1.00 Mbit/s, 0.00 % loss. The port range `5201-5202` works in the user plane (before, only the single port 2112 was tested).
   - Proposal (new, not approved): the camera flow runs in the uplink direction (`CAM_DIR=ul`) in all Phase 5 runs. A camera sends its video to the network, so this is also the realistic direction. The default in `core-run.sh` is still `dl`.
6. KPI deadline (section 7): decision on 10 ms main plus 9 ms second column. `summary.csv` has both columns now.

## 9. Lab limits (differences from a real 3GPP deployment)

Security and exposure:

1. The NRF runs with `oauth: false` in ULCL mode (`Core/run-core.sh:10-13`, `:36-40`). Without OAuth the NEF does not check the AF. Accepted by Ali as a lab simplification.
2. The AF is in the trusted domain. It uses a fixed AF identifier (`e2e-af`). There is no CAPIF and no AF authorization.

Changed free5GC code (patch files in `Core/patches/`):

3. `free5gc-pcf-session-binding.patch`: backport of free5GC PCF commit d50a287.
4. `free5gc-pcf-ti-attach.patch`: the PCF attaches the routing data of a TI request to the PCC rule that has the same flow, at a notification and at session start. Stock PCF: a new PCC rule with a lower priority and no QoS data, so the flow does not move.
5. `free5gc-nef-ti-gpsi.patch`: a TI request with a GPSI goes to the UDM (GPSI to SUPI), then to the UDR with the SUPI (TS 29.522). Stock NEF: a GPSI goes to the PCF, which finds a session only by UE address.
6. `free5gc-pcf-flow-direction.patch` and `free5gc-smf-dc-gbr.patch`: from Phase 4 (flow direction in the flow rules; delay-critical GBR 5QIs in the SMF).
7. gtp5g kernel module 0.9.13 in place of 0.9.5: version 0.9.5 does not match the downlink N9 PDR of the I-UPF (gtp5g pull request #138).

Functions that do not work or are not used:

8. The N5 TI path (AF with UE IP address to the PCF) does not work with SMF v1.4.6 (a PCC rule with an application ID only fails: "too few fields 0"). The runner uses the UDR path.
9. Static baseline: the SMF selects the ULCL path by destination address only, not by port (`Core/config/uerouting.static.yaml`, comment on `ulcl_procedure.go:233-234`).
10. TI with `anyUeInd` applies to all UEs. The runner uses the GPSI of one UE.

Configuration and data:

11. Subscriber data (flow rules, 5QIs, GPSIs) is in MongoDB only, made with the webconsole and by hand. No repo file has it. The default webconsole profile added records for a second slice (section 2).
12. PSA-B has an N3 interface in the SMF configuration, because SMF v1.4.6 selects a PSA only with N3 and N9 (`Core/config/smfcfg.ulcl.yaml`, `bp_manager.go:58-67`). In a real ULCL deployment PSA-B can have N9 only.
13. The I-UPF uses one address for N3 and N9.
14. The core start removes all TI data from the UDR (`Core/run-core.sh:72-75`). A real core keeps it.

User plane and DN:

15. One DN server address (10.150.0.2) is behind both exits. The return path uses connection marks and source routes (`RAN/interfaces/netns.sh`, `dn_ulcl`). A real edge site has its own application server; there is no application relocation. Consequence: the downlink of a connection changes its exit only after an uplink packet on the new exit. A downlink-only flow does not move (section 8, item 5).
16. All nodes are on one host. Without netem the central and edge paths have the same delay. The central path delay is a fixed netem delay on N9 only, with no jitter and no loss (section 4.1). A real transport network has jitter.
17. Nobody receives the UP path change notification (notification address `127.0.0.1:9099` has no listener).
18. QoS is signalled but not enforced: the OAI scheduler ignores 5QI, PDB and GFBR, and the UPF has QoS off (`notes/ran-ts-test-plan.md:79`).

RAN:

19. RFsim hub, co-channel, software real-time limit (rt), A3 off, radio fixed for Phase 5.
20. 5QI 82 (PDB 10 ms, PER 1e-4) cannot be met in the UL in this lab, also on a good CN path: the UL one-way delay has a radio tail (p99 15 ms to 20 ms; 2 % to 13 % of the robot packets miss 10 ms with 0 ms on N9). The DL meets 10 ms for about 99.5 %. Analysis: `notes/phase5-stage5-core-ctrl.md`, section 7.

Stock behaviour seen in the H3 runs (not changed):

21. After a TI DELETE, the SMF removes the PDRs on PSA-B but keeps the PSA-B session.
22. SMF warning "Unexpected state ... PFCPModification" after a charging update (`charging_trigger.go:104`); `CheckState` only writes a log line.

## 10. Test plan (after approval of the code; no lab run before)

1. `bash -n`, then a dry run of each check on the saved H3 folders: V4 must find the state of the `gpsi-preuse` run; V5 must see PSA-B for the robot flow in that run.
2. One `b0` run and one `static` run on a fresh lab. Expected: both valid; robot on PSA-A, then on PSA-B; camera on PSA-A in both. Done on 8 Dec (`Core/exp/core-run.sh idle`, `N9_DELAY_MS=10`), both valid:

   | Run | rt min | Robot UL / DL p50 | Robot within 10 ms UL / DL | Robot share PSA-B | Camera rate, loss, share PSA-B |
   |---|---|---|---|---|---|
   | `idle`, b0 | 0.989 | 15.5 / 13.6 ms | 0.0 / 0.0 % | 0.000 | 1.00 Mbit/s, 0.00 %, 0.000 |
   | `idle`, static | 0.990 | 5.7 / 3.6 ms | 93.8 / 99.6 % | 1.000 | 1.00 Mbit/s, 0.00 %, 0.000 |
   | `ti-rob`, b0 | 0.986 | 14.6 / 12.9 ms | 31.5 / 33.1 % | 0.336 | 1.00 Mbit/s, 0.00 %, 0.000 |

   The core restarted at each mode change. V12 "gone" passed after each run.
3. One run with TI data left in the UDR on purpose. Expected: V4 marks the run invalid; the core restarts; the repeated run is valid. Done on 8 Dec: run 1 "V4 FAIL start: influenceData count 1", invalid, no timeline; run 2 after the core restart: V4 count 0, valid.
4. N9 delay pre-test, one `b0` run with 10 ms and one TI request. Expected: the PFCP heartbeat request to response time at PSA-A in the N4 capture stays below 1 ms; the robot RTT on PSA-A is about 20 ms longer than at 0 ms; on PSA-B it does not change; V12 passes. Done on 8 Dec with `Core/exp/test/lib-test.sh 10 60`: all checks V1–V12 passed (18 lines), results in section 4.1.
5. Open points 4 and 5 (section 8): `ti-rob` with 0 ms, `ti-cam` with 10 ms (camera downlink, then uplink). Done on 8 Dec. `ti-rob` 0 ms: valid, robot share on PSA-B 0.336. `ti-cam` downlink: invalid (V6), camera did not move. `ti-cam` uplink: valid, camera share on PSA-B 0.341. Results and cause in section 8, items 4 and 5.
