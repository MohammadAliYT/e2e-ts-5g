# ADR-001: Core-only traffic steering controller (Phase 5)

Status: accepted on 8 Dec 2026 (draft of 8 Dec 2026; Ali accepted the proposals of sections 2.2, 2.5, 2.6 and 2.7 and the camera direction on 8 Dec). Items still marked "(proposal)" need a decision from Ali. All other items are decisions that Ali made in Stage 1 (Phase 5 design, 7 Dec) or later, or facts from the lab.

Abbreviations: AF = application function, ADR = architecture decision record, CN = core network, DN = data network, DNAI = DN access identifier, GBR = guaranteed bit rate, GPSI = generic public subscription identifier, I-UPF = intermediate UPF, KPI = key performance indicator, NEF = network exposure function, NRF = network repository function, PCC = policy and charging control, PCF = policy control function, PDB = packet delay budget, PDR = packet detection rule, PFCP = packet forwarding control protocol, PSA = PDU session anchor, PDU = protocol data unit, QoS = quality of service, RAN = radio access network, rt = real-time factor of the RFsim hub, SMF = session management function, SUPI = subscription permanent identifier, TI = traffic influence, UDM = unified data management, UDR = unified data repository, UE = user equipment, ULCL = uplink classifier, UPF = user plane function, 5QI = 5G QoS identifier.

## 1. Context

Part 2 of the thesis is traffic steering in the core network. A controller moves a flow of one UE between two exits of the core while the PDU session stays the same. Part 1 (RAN controller) is finished; part 3 combines both parts.

The lab (branch `phase5-core-ts`):

- free5GC v4.3.0: SMF v1.4.6, PCF v1.4.6, NEF v1.2.6, UDR v1.4.5. Changed code is in patch files in `Core/patches/` (section 4).
- ULCL topology (`Core/config/smfcfg.ulcl.yaml`): I-UPF 10.100.0.11 (N3 and N9), PSA-A 10.100.0.12, PSA-B 10.100.0.13 (DNAI `edge`). One DN namespace with one server address (10.150.0.2) behind both exits; the return path uses connection marks (`RAN/interfaces/netns.sh`, `dn_ulcl`).
- Two flows, both active at all times (`notes/phase5-stage3-core-runner.md`, section 2): camera = UE1, iperf3 UDP, 5QI 4 (GBR); robot = UE2, irtt every 10 ms, 5QI 82 (delay-critical GBR, PDB 10 ms, TS 23.501 Table 5.7.4-1).
- Experiment runner and run validity: `Core/exp/` (Stage 3), checks V1–V12, tested on 8 Dec.

## 2. Decisions

### 2.1 Scope (Ali, Stage 1)

- The controller acts only in the core. It uses no radio data and does not move UEs between DUs.
- The radio side is fixed: RAN controller off, A3 off (`A3_MODE=none`), UE1 on DU1, UE2 on DU2. Check V10 makes sure of this in each run.

### 2.2 Exits (Ali, Stage 1 and 8 Dec)

- PSA-A is the central core. A fixed delay on the N9 link I-UPF ↔ PSA-A (tc netem, GTP-U only, both directions) shows the distance (note section 4.1). Value (decided by Ali on 8 Dec): 10 ms one-way. Reasons: TS 23.501 Table 5.7.4-1 NOTE 7 ("close" UPF, roughly 10 ms; read on a mirror of v20.2.0, to be checked against the official version) and the pre-test of 8 Dec (with 10 ms the robot flow misses 10 ms on PSA-A for all packets). Runs with 0 ms stay as the "cost of a move" case.
- PSA-B is the local campus edge. A bandwidth limit on PSA-B can come later (for rule C2). No shaping now.

### 2.3 Actuation: AF with NEF traffic influence (Ali, Stage 1; path from test H3)

- The controller is an AF in the trusted domain. It sends Nnef_TrafficInfluence requests (TS 29.522) to the NEF: POST to move a flow to PSA-B (`trafficRoutes` with DNAI `edge`), DELETE to move it back to PSA-A.
- Path: the UDR path with the GPSI of one UE (`gpsi`, `trafficFilters` with the flow description). The NEF asks the UDM for the SUPI (GPSI patch), writes the influence data in the UDR with the SUPI, and the UDR notifies only the PCF of that UE (udr `callback.go:272-279`). Tested in H3 (`results/h3/20261207-225903-gpsi`) and by the runner (`results/core-exp/ti-rob-b0-20261208-114310`: robot share on PSA-B 0.336 for a move of 20 s in 60 s, 0 lost packets).
- Not used: the N5 path (PCF), because SMF v1.4.6 cannot use a PCC rule with an application ID only (section 4.2, item 1); `anyUeInd`, because it applies to all UEs (section 4.2, item 7). A custom SMF endpoint stays a fallback only; it is not needed.

### 2.4 Rules (Ali, Stage 1); values (proposal, Stage 5)

| Rule | Trigger | Action |
|---|---|---|
| C1 delay | The delay of a flow on its exit is above its budget for a time. | Move the flow to the other exit if the target check passes. |
| C2 load | The load on an exit is above a limit. | Move one flow away from that exit (the camera is a candidate, note section 3). |
| C3 failure | No packets of a flow on its exit for a time (exit fault). | Move the flow to the other exit. |
| C4 return | The cause of a move is gone for the dwell time. | DELETE the TI subscription: the flow goes back to PSA-A. |

Stability (Ali, Stage 1): hysteresis, dwell time after a move, target check, at most one move per flow per window, confirmation of each move (the flow is on the new exit after a time limit, else the move counts as failed). Each decision is one line in a decision log (CSV). The values (budgets, limits, times) come from environment variables and are written in the header of the decision log, as in the RAN controller (`CLAUDE.md`, decide module). The start values are proposed in Stage 5 from b0 and static runs.

### 2.5 Controller inputs (decided by Ali on 8 Dec)

Fact: this free5GC version gives an AF no monitoring data.

- The SMF event exposure service answers "501 Not Implemented" to a subscription (`smf/internal/sbi/api_eventexposure.go:56-57`).
- The NEF serves only traffic influence, PFD management and OAM (`nef/internal/sbi/server.go:53-92`); there is no NEF event exposure.
- The SMF, PCF and NEF code has no QoS monitoring.

Decision: the controller measures its inputs itself, as an application-side AF:

- Delay (C1): the one-way delay of the robot flow at the application (irtt, the same tool as the KPI). Confirmed on 8 Dec: without `-q`, the irtt 0.9.0 client writes one line per reply, `seq=<n> rtt=<d> rd=<DL one-way> sd=<UL one-way> ipdv=<d>`. The runner starts irtt itself (`Core/exp/lib/measure.sh`, `m_robot`), so the controller input and the KPIs come from the same packets (decided by Ali on 8 Dec).
- Delay of PSA-A while the robot is on PSA-B (C4): a probe flow from UE2 to the DN port 2113, one packet each 100 ms (`m_probe`). No flow rule and no TI filter has port 2113, so the probe always goes through PSA-A (decided by Ali on 8 Dec; alternative not selected: a timed trial return, which costs a move for each trial and can cause ping-pong).
- Load and failure (C2, C3): the per-flow, per-exit packet counters in the DN namespace (`Core/exp/lib/measure.sh`, chains `E2E_CORE_UL` and `E2E_CORE_DL`).
- Confirmation: the same counters (the flow appears on the new exit).

Lab limit: a real AF would get QoS monitoring results from the 5G system (TS 23.501 clause 5.33.3, QoS monitoring for URLLC; not checked against the specification text here). Record this in the thesis as a difference.

### 2.6 Placement and language (decided by Ali on 8 Dec)

- Program in `Core/ctrl/`, separate from `Controller/` (RAN) and `tools/`. It runs in the host namespace (the NEF listens on 127.0.0.5) and reads the counters with root rights.
- Language: Python 3 with the standard library only (HTTP client, CSV), because the controller sends a few HTTP requests per minute and needs no FlexRIC API. Alternative: Go with the free5GC `openapi` models.
- The runner starts it in mode `ctrl` and checks it with V9 (note section 5).

### 2.7 Baselines, KPIs, validity (Ali, Stage 1; Stage 3)

- Baselines: B0 (all flows via PSA-A) and static (robot via PSA-B, camera via PSA-A, `Core/config/uerouting.static.yaml`). Tested on 8 Dec (note section 10).
- KPIs: robot delay p50 and p99, share within the deadline, jitter, loss; camera rate and loss; move gap, loss and move time; session kept; number of moves, ping-pongs, wrong moves, detection time. Deadline (decided by Ali on 8 Dec): 10 ms (PDB of 5QI 82), and 9 ms as a second column (RAN part, as in Phase 4).
- Validity: checks V1–V12 (note section 5). A run is valid only if all pass.

## 3. Alternatives that were not selected

1. Stock PCF with the UDR path: the PCF makes a new PCC rule with precedence "highest + 1" (129) and no QoS data (pcf `policyauthorization.go:1274-1285`, `notifier.go:157-165`, `util/pcc_rule.go:243-251`). gtp5g uses the PDR with the lowest precedence value first (gtp5g v0.9.13 `pdr.c:405-418`), so the flow stays on the rule with precedence 128 and does not move (test H3). Selected instead: the attach patch (section 4.1, item 3).
2. N5 path (NEF → PCF policy authorization): does not work with SMF v1.4.6 (section 4.2, item 1).
3. Custom SMF endpoint: not necessary, because the NEF path works with the two patches.
4. `anyUeInd`: moves the flow of all UEs that match the filter.

## 4. Lab changes and limits

### 4.1 Changes (each one is in the repo)

1. OAuth off: the NRF runs with `oauth: false` in ULCL mode (`Core/run-core.sh:10-13`, `:36-40`). Reason: with OAuth the NEF needs a token (nef `nef_context.go:186-195`), and the NRF gives one only to a registered NF profile with a certificate (nrf `access_token.go:98-170`); the AF has none. Accepted by Ali on 7 Dec as a lab simplification. Single mode keeps `oauth: true`. Check V3.
2. gtp5g kernel module 0.9.13 in place of 0.9.5 (7 Dec). Version 0.9.5 does not match the downlink N9 PDR of the I-UPF (gtp5g pull request #138). The results of Phases 1–4 were taken with 0.9.5.
3. `free5gc-pcf-ti-attach.patch`: the PCF attaches the routing data of a TI request (traffic control data with `routeToLocs`) to the existing PCC rule with the same flow (flow descriptions normalized with the free5GC `flowdesc` package). The precedence (128) and the QoS data (QFI of 5QI 82) stay. A DELETE removes only the traffic control data. This also applies at session start (`smpolicy.go`), when influence data exists before the session.
4. `free5gc-nef-ti-gpsi.patch`: a TI request with a GPSI and no UE address goes to the UDM (`GET /nudm-sdm/v2/{gpsi}/id-translation-result`, GPSI to SUPI), then to the UDR with the SUPI (TS 29.522: the NEF uses Nudm_SDM for one UE given by a GPSI). Stock NEF: a GPSI request goes to the PCF, which finds a session only by UE address.
5. `free5gc-pcf-session-binding.patch`: backport of free5GC PCF commit d50a287. The session binding stops at the UE that has the session; before, the next UE overwrote the match with "not found" (`context.go`, `SessionBinding`).
6. From Phase 4: `free5gc-pcf-flow-direction.patch` (flow direction in the flow rules) and `free5gc-smf-dc-gbr.patch` (5QI 82 to 90 as GBR in the SMF).
7. Subscriber data: the precedence-127 records of the second webconsole slice (1/112233) were removed on 8 Dec (backup in `results/db-backup/`). Check V11 makes sure that each UE has only its flow rule with precedence 128.

### 4.2 Limits of SMF v1.4.6 and PCF v1.4.6 (not changed)

1. A PCC rule with an application ID and no flow description fails in the SMF: "too few fields 0" (free5GC util v1.4.0 `flowdesc/ip_filter_rule.go:204-272`). Thus the N5 path does not work.
2. Static ULCL selects by destination address only, not by port (`smf/internal/sbi/processor/ulcl_procedure.go:228-236`).
3. The SMF selects a PSA only if it has N3 and N9 interfaces (`smf/internal/context/bp_manager.go:64-68`). Thus PSA-B has an N3 interface in the SMF configuration; in a real ULCL deployment it can have N9 only.
4. After a TI DELETE, the SMF removes the PDRs on PSA-B but keeps the PSA-B PFCP session.
5. `CheckState` only writes a warning ("Unexpected state"); the result is not used (`smf/internal/context/sm_context.go:481-487`). Seen after a charging update; no effect on the move.
6. No monitoring for an AF (section 2.5).
7. `anyUeInd` applies the influence data to all sessions with the same DNN and slice (udr `callback.go:272-288`).
8. The NEF keeps its subscriptions in memory only. After a core restart an old subscription cannot be deleted through the NEF, and the PCF applies the stored data at the next session (pcf `smpolicy.go:406-414`, patched tree). Thus the core start drops the influence data (`Core/run-core.sh:72-75`) and check V4 tests it.

### 4.3 Other differences from a real 3GPP deployment

The full list is in `notes/phase5-stage3-core-runner.md`, section 9 (21 items): for example, one DN server behind both exits (no application relocation), all nodes on one host, QoS signalled but not enforced, no listener for the UP path change notification.

## 5. Consequences

- The controller can move each flow of one UE alone, at run time, with the session kept (V7). The robot flow on PSA-B meets 10 ms for 99 % (DL) and 92–95 % (UL) of the packets with the N9 delay; on PSA-A it meets it for 0 %.
- A move adds at most about 30 ms to one gap between robot packets and loses no packet (longest gap 27–61 ms with a move, 27–33 ms without a move; note section 8, item 4).
- The results depend on 5 patches (section 4.1). A free5GC update needs a new check of each patch.
- The camera move (C2 candidate) works for the camera uplink (share on PSA-B 0.341, port range `5201-5202`). A downlink-only flow does not move, because the DN return path follows the last uplink packet of a connection (note section 8, item 5). Decided by Ali on 8 Dec: the camera runs in the uplink direction (`CAM_DIR=ul`, default of `Core/exp/core-run.sh`).

## 6. Next steps

1. Done on 8 Dec: Ali accepted the 10 ms N9 delay, the 10 ms + 9 ms deadline, the camera uplink direction, the controller inputs (2.5) with a probe on PSA-A for C4, and the placement and language (2.6). Order of Stage 5: skeleton (STAY only, decision log, mode `ctrl`, V9), then C1 and C4, then C3, then the design of C2.
2. Timelines for C1–C4 (proposal, Stage 5): C1 = a step of the N9 delay during the run; C2 = a bandwidth limit on the PSA-B path or a camera rate step; C3 = the PSA-B N6 link down for some seconds; C4 = the end of each of these steps.
3. Controller code in `Core/ctrl/`, mode `ctrl` in the runner, check V9.
