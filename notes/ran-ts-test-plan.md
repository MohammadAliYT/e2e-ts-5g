# RAN TS controller: test plan and planning status (1 Dec 2026, updated 3 Dec 2026, 19:00)

Status (3 Dec, 19:00): W7 (option c CU patch) is done and tested. W8 is done: a load move to the weaker co-channel cell does not help in this lab. The lab holds real time (rt ≥ 0.98, D11) only up to a limited load; the scope of the load scenarios is reduced (D12). Stale core sessions are fixed (`lab-down.sh`). Next: the `decide/` module (section 11). Section 7.4 has the details.
TS = traffic steering. UE = user equipment. DU = distributed unit. CU = central unit. RIC = RAN intelligent controller.

## 1. The idea in short

- We have A3 (OAI's standard handover rule) as the baseline.
- We have the KPIs (key performance indicators) and KPMs (key performance measurements) we need: MAC, RLC, KPM and the UE measurement reports (phase 1b).
- Now we build the controller that does the traffic steering.
- We start with a rule-based (heuristic) controller. We check that it works. Later we move to ML or other smarter logic, if time allows. If not, ML is future work.
- Main rule: QoS first. If the telemetry shows that a QoS target is missed or at risk, we do TS. If all QoS targets are met, we do nothing.

## 2. The tests we want to run

### 2.1 Configurations

| Name | What it is |
|---|---|
| B0: A3 off | No handover rule, no controller. The UE moves only after a radio link failure (RLF). `A3_MODE=none` (tested 1 Dec). |
| B1a: A3 Set-1 | A3 with TR 36.839 set 1: offset 3 dB, TTT (time to trigger) 480 ms. Late handover. |
| B1b: A3 Set-5 | A3 with TR 36.839 set 5: offset −1 dB, TTT 40 ms. Early handover. |
| Controller | Our rule-based controller, with the CU in "A3 report only" mode (option c, section 6; `A3_MODE=report`). |

We run both A3 sets because they behave differently. Set-1 failed in 8 of 12 moves (23 Nov). Set-5 was clean, but it is weak against ping-pong. Both results are from the slow lab (real-time factor below 1) and must be repeated (section 7).

### 2.2 Scenarios

| # | Scenario | Question |
|---|---|---|
| S1 | Poor coverage (the UE moves away from its DU) | Is the controller at least as good as A3? |
| S2 | Ping-pong (the UE stays near the crossing point, gap ±1 dB) | Does the controller avoid ping-pong where Set-5 fails? |
| S3 | High load only | Does steering improve QoS and total goodput? |
| S4 | Cell degradation | Does the controller detect it and move the UEs? |
| S5 | Degradation + load | Moving UEs off a degraded cell overloads the other cell. Does the controller avoid this cascade? |
| S6 | Mobility + load | The UE moves toward a full cell. A3 would hand it over. Does the controller do better? |

Scope since 3 Dec: D12 (load scenarios at ≤ 10 Mbit/s per UE; W8 result).

### 2.3 Test matrix

| Scenario | B0 | B1a Set-1 | B1b Set-5 | Controller |
|---|---|---|---|---|
| S1 Coverage | ✓ | ✓ | ✓ | ✓ |
| S2 Ping-pong | – | ✓ | ✓ | ✓ |
| S3 Load | ✓ | ✓ | ✓ | ✓ |
| S4 Degradation | ✓ | ✓ | ✓ | ✓ |
| S5 Degradation + load | ✓ | ✓ | ✓ | ✓ |
| S6 Mobility + load | ✓ | ✓ | ✓ | ✓ |

- Each cell: N = 5 runs. Same scripted hub timeline and same traffic for every configuration.
- About 23 × 5 × 3 min ≈ 6 h of runs. We need a scripted test runner.

## 3. What we want to know from each test

- Which KPIs were measured and their results (section 5).
- What happened: one decision log (CSV) per run. One row per decision: time, UE, cause, input values, rule that fired, action, handover confirmation time.
- Which kind of steering:
  - UE-level: one UE is moved to another DU (inter-DU handover). This is what we have. Decisions can still be cell-triggered (load, degradation).
  - Cell-level: a cell parameter changes for all its UEs (for example the CIO, cell individual offset). Only with option d (section 6), not planned now.
- The real-time factor of the RFsim hub (simulated seconds / wall seconds). We accept a run only if rt ≥ 0.98 (D11). The hub logs it every 10 s in `results/lab/hub.out` (line `[hub] rt ...`). Per-run check: section 8, W4.
- One timeline plot per run: KPIs over time, with handovers marked.

## 4. Rule base: decision criteria

1. **Trigger:** a QoS target is missed or at risk. "At risk" = a measurable early sign, for example: head-of-line (HOL) delay above 50 % of the RAN budget and rising; served rate near the GFBR while the cell is full; serving RSRP falling toward the failure zone; UL BLER rising (UL load in the other cell raises the UL BLER of a URLLC UE, section 7.2 item 6). No action when all QoS targets are met.
2. **Cause check:** is the cause coverage, load or degradation? Can a move fix it? If the cause is UL scheduling, or the other cell is just as bad, we do not move.
3. **Target check:** is the target clearly better after the move? We use the UE's RSRP of both cells (phase 1b) and the predicted load of the target. A move to a weaker co-channel cell is possible since 2 Dec (UE patch, section 7); the limit of "how much weaker" stays a rule parameter. W8 (section 7.4 item 12): a load move to the weaker co-channel cell does not help in this lab.
4. **Stability:** hold time of about 10 s after a handover or re-establishment, load hysteresis (a UE does not go back to the cell it left until that cell's load is below a lower threshold), ping-pong guard.
5. **Combined scenarios:** we check the cascade question (S5) and the "full target cell" question (S6).

Cell degradation = all UEs on one DU get worse at the same time (MCS, BLER, PUSCH/PUCCH SNR, RSRP, re-establishments). One UE getting worse = the UE moves away.

## 5. QoS targets and KPIs (decided)

| # | Decision | Status (3 Dec) |
|---|---|---|
| D1 | UE1 (eMBB): default QoS flow 5QI 9 + extra flow 5QI 4 (GBR) on the iperf3 ports 5201–5202, bidirectional. GFBR DL 10 / UL 5 Mbit/s, MFBR DL 40 / UL 20 Mbit/s (MFBR above the capacity, so it limits nothing). | Done. CU: `UE 1: created new DRB 2 for QFI 2 (5QI 4)`. N3: iperf3 UL on QFI 2, ping on QFI 1. |
| D2 | UE2 (URLLC): default QoS flow 5QI 9 + extra flow 5QI 82 (delay-critical GBR, 10 ms, 10⁻⁴) on port 2112, bidirectional. irtt with a 227-byte payload (255-byte IP packet) every 10 ms. Proof of 10⁻⁴ takes 300 s. | Done. CU: `UE 2: created new DRB 2 for QFI 2 (5QI 82)`. N3: irtt UL 502 and DL 501 packets on QFI 2, ping on QFI 1. |
| D3 | The QoS flows come from free5GC flow rules. They replace the `1.1.1.1` defaults. | Done (section 9a). |
| D4 | SMF patch: add 82–90 to `standardGbr5QIs` (free5GC treats 82 as non-GBR) | Done: `Core/patches/free5gc-smf-dc-gbr.patch` (SMF v1.4.6). |
| D5 | KPIs are measured at the application (irtt, iperf3). The controller uses only RAN inputs. | – |
| D6 | Main KPIs: URLLC deadline-miss ratio (late + lost) and 99th-percentile one-way delay; interruption time per move; eMBB time below GFBR and goodput; handovers, ping-pongs, re-establishments; total goodput | – |
| D7 | Three causes (coverage, load, degradation), one trigger (QoS missed or at risk) | – |
| D8 | P1: option c ("A3 report only" CU patch) with a fallback. Option d only if c fails, or later as a cell-level extension. | Done (W7, section 7.4 item 10). |
| D9 (2 Dec) | Option B: real QoS flows end to end (core → CU → UE), not only per-UE targets in the controller. Reason: valid per-flow data now and for later work. | Done (D1–D4 + PCF and UE patches, section 7). |
| D10 (3 Dec) | **5QI 82 target.** The 3GPP target stays the reference (PDB 10 ms, PER 10⁻⁴, TS 23.501). It is not relaxed, so failures are not hidden. The controller is judged by the URLLC deadline-miss ratio and the 99th-percentile one-way delay per run (D6), compared between configurations on the same timeline. Each URLLC run is 300 s (about 30 000 packets at 10 ms), reported with the miss count, because 10⁻⁴ cannot be shown with fewer packets. Lab results under UE1 UL load (49.7 % within 9 ms) are reported as inter-cell UL interference, not as a controller result. | Decided on 3 Dec. Thesis choice, reversible; Ali to confirm before the thesis text uses it. |
| D11 (3 Dec) | **Real-time limit for a valid run: rt ≥ 0.98** (was 0.99). With `--thread-pool N` the lab holds about 0.98 up to 10 + 10 Mbit/s DL (2 UEs) and 25 Mbit/s DL (1 UE). Cost: the lab can run up to 2 % slower than the wall clock, so wall-clock rates and delays are up to 2 % pessimistic, about the same for all configurations. The rt of each run is reported. | Decided by Ali on 3 Dec. |
| D12 (3 Dec) | **Scope of the RAN controller.** Small rule base: coverage rule (S1, S2), degradation (S4), and one QoS/load rule for S3, S5, S6 at ≤ 10 Mbit/s per UE. W8 shows that a move to the weaker co-channel cell does not help, so "the controller correctly does not move" is a valid result there. `decide/` gets a clear policy interface (snapshot in, decision out), so a score-based policy can replace the rules later; ML stays future work. Baselines run with the default LDPC iterations (8); the LDPC workaround is decided only if baseline runs fall below rt 0.98. Order after the RAN controller: core steering (ULCL), then the combination. | Agreed on 3 Dec. |

**What "real 3GPP QoS" means in this lab (for the thesis):** the signalling is 3GPP-conformant (QoS flows with 5QI, NAS QoS rules with UL/DL packet filters, a DRB per QFI, SDAP mapping, GFBR/MFBR in NAS/NGAP/PFCP). The treatment is not: the OAI w46 default scheduler ignores 5QI, priority, PDB and GFBR (DRB priority fixed at 13), and the UPF (gtp5g) has QoS off by default (and only AMBR/MFBR). The 3GPP values (TS 23.501 Table 5.7.4-1) are the targets; the controller enforces them by steering.

Weak KPIs (not used as main results): mean delay, PRB use, iperf3 loss under overload, mean throughput over a long run.

## 6. A3 and the controller (P1)

**The problem:** A3 is an independent rule that looks only at signal strength. If the controller moves a UE to a weaker cell for load, A3 moves it straight back. That is normal behaviour, not a bug: two decision makers disagree.

**What the OAI source (w46) shows:**
- The A3 settings are static (config file, per neighbour PCI or default). They cannot change at run time. A per-PCI A3 offset works like a fixed CIO pair.
- OAI NR does not use the CIO.
- The CU starts an F1 handover at once on every A3 report from an F1-connected neighbour (`rrc_gNB.c:1920`, `nr_rrc_trigger_f1_ho`). The controller cannot stop it.
- The copy of the report to the RIC (`rrc_gNB.c:2394`, `signal_rrc_msg`) runs before the A3 handling. So the controller gets the report even if the CU does not act on it. (Checked in the local checkout, 1 Dec.)
- The handover tutorial says "The A3 event cannot be disabled", but `gnb_config.c:2512` returns when the A3 list is empty, so no A3 report config is built. **Tested 1 Dec: works** (`A3_MODE=none` in `RAN/run-node.sh`).

**Options:**

| Option | What it is |
|---|---|
| a | Controller + A3 Set-5 as today. A3 undoes load moves. |
| b | A3 "off" (offset 15 dB) + controller does everything. No A3 reports, only periodic ones, so coverage reactions are slow. |
| c | CU patch "A3 report only": the UE still sends A3 reports (Set-5 values). The CU gives the copy to the RIC but does not hand over. The controller decides. One decision maker. |
| d | CU patch to change the A3 offset or CIO at run time. The controller changes the rule, and A3 moves the UEs. Cell-level action. Large work. |

**Why c over d:** c controls one specific UE (fits "QoS first per UE"), acts fast on the report copy, is certain (the move happens when the controller decides), and is about 20 lines in 4 files. d affects every UE near the border, is slow (new config to every UE, then TTT, then report), and is large work.

**Why Set-5 values for option c, not Set-1:** the controller can always wait longer, but it can never react earlier than the report. Set-1 reports too late (8 of 12 moves failed). Set-1 stays as a baseline.

**Decision (1 Dec):**
1. Test: does the CU start without an A3 config, and does the UE then send no A3 reports? **Done, works.**
2. Build and test the option c patch with the fallback (section 6.1). **Done (3 Dec), section 7.4 item 10.**
3. If c does not work: option d. (Not needed.)

### 6.1 Option c design: fallback and edge cases

As built (3 Dec): see section 7.4 item 10. The fallback got an extra coverage-emergency condition (neighbour ≥ margin dB stronger) and also runs on periodical reports.

**Patch point:** `rrc_gNB.c:1920`, the call `nr_rrc_trigger_f1_ho(...)` in the A3 branch of `process_Event_Based_Measurement_Report()`. New config flag, for example `A3_report_only = 1;` in the measurement config (parser: `gnb_config.c`, near line 2512).

**Fallback rule (changed from a plain timer):** a plain timer ("no handover within 500 ms → the CU hands over") breaks every deliberate "stay" decision, because RC CONTROL has no "keep" message. A "repeat count" rule (4th A3 repeat, about 3 s) also fails: after a load move to a weaker cell, the UE keeps reporting A3 for the old cell, and the fallback would move it back (ping-pong). So the CU does its own handover only in these cases:
- **RIC gone:** no active RC REPORT subscription → normal A3 for all UEs.
- **Coverage emergency:** serving RSRP is below a floor (config value, calibrated from the F2 runs where T310 expired) AND the neighbour meets the A3 condition.

**CU side (patch):**

| # | Case | Handling |
|---|---|---|
| C1 | Flag not set | OAI unchanged (default off) |
| C2 | Controller crashed or E2 link lost | No RC subscription → normal A3. Verified 3 Dec: after `kill -9` of the controller the subscription is removed. |
| C3 | Controller decides "stay" | No fallback, unless coverage emergency (C4) |
| C4 | Coverage emergency | CU hands over to the best neighbour itself; log line with reason |
| C5 | Controller handover and CU fallback at the same time | Before any handover: if a handover for this UE runs (`ue->ho_context`), refuse the second one and log it. |
| C6 | Target not F1-connected | Existing OAI path, no change |
| C7 | UE released, re-established or handed over | Clear the per-UE fallback state (not needed: the fallback has no per-UE state) |
| C8 | Every A3 report in report-only mode | One log line: UE, serving RSRP, best neighbour RSRP, action (none / fallback + reason) |

**Controller side:**

| # | Case | Handling |
|---|---|---|
| R1 | Old measurement report | Use only reports younger than a limit (set from the report interval; phase 1b keeps the age) |
| R2 | Report without the neighbour cell | No decision |
| R3 | Handover fails (T304) → UE back on the old DU | 10 s hold time; block that target for this UE for a while; count failures |
| R4 | RLF before the decision → re-establishment, new RNTI | Map the UE by CU UE ID (already done); hold time |
| R5 | Two UEs to one target at once | At most one move per target per decision round; check the target's predicted load |
| R6 | Ping-pong | Hold time, load hysteresis, minimum margin between source and target |
| R7 | After a load move, the UE keeps sending A3 reports for the old cell | Remember the reason of the last move; do not treat these reports as a coverage trigger while the load reason holds (unless coverage emergency) |
| R8 | Controller target below the RSRP floor | Never move a UE to a target below floor + margin (same floor as C4) |
| R9 | CU or controller restart during a run | Re-subscribe; drop pending requests; mark the run invalid |
| R10 | Blocking: CONTROL waits on the FlexRIC event loop that also delivers the reports | Never send from the report callback. Queue decisions to the main loop; decision interval 1 s (existing window). A fast path on a new measurement report only if S1 shows late moves. |

**Patch tests:**
1. Flag off → normal A3 (same as the 23 Nov Set-5 result).
2. Flag on, no controller → no handover until the coverage emergency; then the fallback hands over.
3. Flag on, controller running → only controller handovers.
4. Flag on, controller killed during a run → C2 fallback to normal A3.

All 4 passed on 3 Dec (section 7.4 item 10). Test 2 was run with the controller subscribed but sending no command.

## 7. Status

### 7.1 Status as of 1 Dec

**Done:**
- Phase 1b (commit `ecc1803`, 20 Nov): the controller gets every UE MeasurementReport (serving + up to 4 neighbour RSRP).
- irtt works (UE2 → DN, 0 % loss with server option `-i 0`).
- A3 diagram (flow + parameter cases) published as an artifact.
- Option c patch points checked in the local checkout.

**Test results (30 Nov – 1 Dec):**
- A2 (UE uplink packet filter): **failed** on 1 Dec. Cause found and fixed on 2 Dec (section 7.2).
- A3 / W6 (does the CU accept a GBR flow): **passed** (1 Dec, 13:3x). CU log: `UE 2: created new DRB 2 for QFI 2 (5QI 4)`.
- Two PCF panics on the way, caused by our database edits, not by GBR (section 9a).
- URLLC one-way delay on 1 Dec (UL median 21 ms, DL median 8.6–9 ms) was measured in the slow lab. Not valid (section 7.2).
- Two UEs moved at once: allowed by the controller code. Not tested.

### 7.2 Status as of 2 Dec

**1. Real-time lab (W4).** All results before 2 Dec ran slower than real time (rt 0.5–0.8). RFsim runs in lockstep, so the radio part stays correct and nothing warns. But every wall-clock part (script sleeps, iperf3 rates, irtt timestamps, `ho.sh`, the controller tick) is stretched. Fix: hub threads + real-time cap, and `-E` (three-quarter sampling) on the DUs. Result: rt 1.000 in the 2 Dec session, logged every 10 s in `results/lab/hub.out` (verified 3 Dec). **All older A3, capacity and delay results must be repeated.** Note (3 Dec evening): rt 1.000 held only at low load; under load see section 7.4 item 11.

**2. URLLC UL delay (W3).** `ulsch_max_frame_inactivity = 0` and `min_grant_prb = 5` inside the `MACRLCs` block (outside the block they are ignored), plus `Controller/patches/oai-ul-default-grant-data.patch` (OAI treated a UE with data as idle). Result at rt 1 (before items 5 and 6): URLLC UL median 6.6 ms, 70 % within 9 ms (5QI 82 still missed in UL); URLLC DL median 3.6 ms, 99.8 % within 9 ms (met). **Repeated on 3 Dec, see section 7.3.**

**3. Handover to a weaker co-channel cell failed at real speed.** Cause: the OAI UE uses only the serving PBCH decode as its in-sync / out-of-sync indication (`phy_procedures_nr_ue.c:118`, "TODO"). Both DUs send their SSB at the same time on the same subcarriers, so after a handover to a cell 3 or 6 dB weaker, every PBCH decode fails. After N310 = 10 failures + T310 = 2 s (defaults), the UE declares RLF, although PDCCH/PDSCH still work (TA command received, measurement reports sent). In the slow lab the test moved on before 2.2 s. Fix: `Controller/patches/oai-ue-conn-ssb-cancel.patch` (new module `nr_ue_ssb_cancel_conn.c`): remove the neighbour SSB before the serving PBCH decode (details: `notes/ue-ssb-cancel-design.md` section 8). Result: 12/12 handovers PASS at 3 and 6 dB, also with 10 s on the weak cell; with the fix off: FAIL as before.

**4. QoS flows end to end (D1–D4, D9).** Three faults found:
- OAI UE: the PDU Session Establishment Accept decoder kept only the last QoS rule, and the UE put all UL on that QFI. Fix: `Controller/patches/oai-ue-qos-rules-accept.patch` (all rules to SDAP, default QFI from the DQR bit, log line per rule and filter).
- free5GC SMF v1.4.6: `standardGbr5QIs` has no delay-critical GBR 5QIs (82–90). Fix: `Core/patches/free5gc-smf-dc-gbr.patch`.
- free5GC PCF v1.4.6: every flow rule gets `FlowDirection: DOWNLINK` (`smpolicy.go:296`), so the UE (correctly) does not use it for UL. Fix: `Core/patches/free5gc-pcf-flow-direction.patch` (optional `flowDirection` in the `flowRule` record; default DOWNLINK as before).

Result: both UEs have rule 2 `UL+DL`; CU DRB 2 = 5QI 4 (UE1) and 5QI 82 (UE2); N3: UE1 iperf3 UL and UE2 irtt UL/DL on QFI 2, ping on QFI 1.

**5. Cross-cell coupling: PUSCH on PUCCH (W9 done).** Measured: during UE1's UL load (15 Mbit/s, 106 PRBs), DU2 missed 104 of UE2's HARQ-ACKs in 30 s (`pucch0_DTX`), 15 DL blocks lost, DL BLER 0.58. Cause: each DU blocks a PUCCH PRB only in the slots where it schedules its own PUCCH; it cannot know the other DU's PUCCH. `ul_prbblacklist` cannot help: it also blocks the DU's own PUCCH (`gNB_scheduler_uci.c:1107–1120`).
- Fix: `Controller/patches/oai-gnb-pusch-reserved-prbs.patch`, config `pusch_reserved_prbs = "0,1,2,3,4,5,6,7,8,9,10,11";` in `MACRLCs` of both DUs (PUSCH avoids them, PUCCH can use them; PUCCH format 0 is on PRB 8 + UE index; CSI on PUCCH is off, so PRBs 0–7 are free).
- **First config error (my mistake):** only `8,9,10,11` reserved. OAI's UL data allocation is first fit from PRB 0 (`get_rb_alloc()`), so the band split into 0–7 and 12–105, and UE1 always got the 8-PRB block: UL capacity fell to about 5.4 Mbit/s (13 % UL PRB). Reserving the whole low edge (0–11) keeps one free block 12–105.
- Result: `pucch0_DTX` 0, DL retransmissions 0, DL BLER 0.00 under the same load.
- **Capacity (W9, 22:47–22:50, rt 1):** UL **21.6 Mbit/s** at 81 % UL PRB (before: 24.8 Mbit/s, so −13 %; 12 of 106 PRBs = 11 %); DL **65.4 Mbit/s** at 73 % DL PRB (unchanged). Note (3 Dec evening): the DL value was very likely measured below real time (section 7.4 item 16).
- Not covered: Msg3 of the random access.

**6. Idle UL BLER = UL inter-cell interference between small grants (W10 done).**
- Before: both UEs idle, UL BLER 0.05–0.22 at MCS 12–16, `ulsch_DTX` 0 (real decode errors). One UE alone: BLER 0.002 at MCS 28.
- Check: cross links at 30 dB (`HUB_INIT='loss ue1 du2 30;loss ue2 du1 30'`): 0 retransmissions, BLER 0.000, MCS 28 for both UEs. So the errors come from the other cell's UE.
- Cause (OAI w46, `gNB_scheduler_ulsch_default_policies.c`): default grants go to the start of the largest free PRB block (`find_largest_free_block()`); small data grants use first fit from the lowest PRB (`get_rb_alloc()`). Both DUs run the same code on the same map, so their small grants overlap.
- Fix: `Controller/patches/oai-gnb-ul-alloc-from-top.patch` (new module `nr_ul_alloc_dir.c`), config `ul_alloc_from_top = 1;` in `MACRLCs` of **DU2 only**. DU2 places default grants and retransmissions at the top of the largest free block, and new data with first fit from the highest PRB down. DU1 keeps the OAI behaviour. Applies after `oai-gnb-pusch-reserved-prbs.patch`.
- Result at 10 dB: idle, both UEs 0 retransmissions in 60 s, BLER 0.000, MCS 28. During UE1's UL load: UE1 about 7 % retransmissions (MCS 25), idle UE2 BLER 0.11–0.16 (MCS 12–15). That is real UL inter-cell interference under load (large allocations reach the top of the band); no placement avoids it.
- **For the thesis and the rule base:** UL load in one cell raises the UL BLER, and so the UL delay, of a URLLC UE in the other cell. The controller sees it only through UL BLER / MCS.

**Other findings 2 Dec:**
- Both DUs use `hoppingId = 40` (copied from the OAI example config). TS 38.211 uses the PCI when `hoppingId` is not set, so two cells get different PUCCH sequences by default. Not the main coupling path (no DTX when both UEs are idle), but a planned config fix (W11).
- The idle-UE UL BLER of 0.10 noted on 1 Dec lies inside OAI's link adaptation band (0.05–0.15), so the MCS stays where it is.

### 7.3 Status as of 3 Dec

**7. URLLC delay test (W5, W12).** Tool: `tools/urllc.sh` (irtt, 10 ms interval, 227-byte payload; sets the UE route to the DN; writes JSON to `results/urllc/`). Analysis: `tools/irtt-timeline.py`.
- Idle, 300 s, UE2: UL within 9 ms 81.4 % (median 6.6 ms), DL within 9 ms 99.9 %.
- UE1 UL load 15 Mbit/s, UE2 idle: UL within 9 ms 49.7 %, DL within 9 ms 85.7 %. The DL side showed a second cluster at 11–21 ms, traced to DL HARQ retransmissions.
- Test A/B: the PUCCH sequence (`hoppingId`) is not the cause (no gain). W11 is set anyway: `hoppingId = 41` on DU2 (the test does not change with it, so it stays as a clean config).

**8. Download collisions: DL allocation from the top (W13, new).**
- Test C (UE1 DL 2 Mbit/s, no UL load): UE2 DL retransmissions 846 (8.8 %), DL BLER 0.107, MCS fell 27 → 16, DL within 9 ms 92.3 %.
- Cause (OAI w46, `gNB_scheduler_dlsch_default_policies.c`): all three DL allocation points (retransmissions, MAC-CE-only and data) use `get_rb_alloc()`, first fit from PRB 0. Both DUs put small DL packets on the same low PRBs. The DL twin of the UL problem in item 6.
- Fix: `Controller/patches/oai-gnb-dl-alloc-from-top.patch`: new `MACRLCs` parameter `dl_alloc_from_top`, set to 1 on DU2 only (the code is inert on DU1 with the default 0). Needs `oai-gnb-ul-alloc-from-top.patch` applied first. Log line on start: `[e2e-ts dl-alloc] DL allocations from the top of the band`.
- Test D (repeat of C, after the fix): UE2 DL retransmissions 0 during the 60 s run (dlsch_rounds +9589, retransmission columns 0/0/0, dlsch_errors 0), DL MCS back to 18, DL within 9 ms 100.0 % (max 6.6 ms), UL within 9 ms 90.3 %.
- Test E (repeat of UE1 UL 15 Mbit/s): DL within 9 ms 99.9 % (was 85.7 % before the fix), UL within 9 ms 51.7 % (UL physics under load, unchanged in kind).
- Committed on 3 Dec (W5, W11, W13). Commit message: "W5: urllc.sh + irtt-timeline.py; W11: hoppingId 41 on DU2; DL allocations from the top on DU2".

**9. Capacity test (W14, run 3 Dec, 12:58–13:15).** Script `tools/cap-test.sh` with DL 10–100 Mbit/s and UL 10–30 Mbit/s for case A, case B with UE2 loading the other cell.
- DL, UE1 alone: saturates at about 65 Mbit/s at 73 % DL PRB. Queue grows from 60 Mbit/s (delay 23 ms), 3 s at 100 Mbit/s.
- UL, UE1 alone: saturates at about 21 Mbit/s at 79 % UL PRB (W9: 21.6).
- DL with UE2 loading the other cell (5 Mbit/s): from 14 Mbit/s, UE1's BLER is 0.07–0.10 with MCS about 17 (alone: 0.00). UE2's BLER is 0.14–0.16. Hypothesis: downlink co-channel interference from the other cell's load. Not confirmed; to be checked in W8.
- UL with UE2 loading the other cell (1 Mbit/s): UE1's BLER 0.09–0.10, the same as alone. UE1 delivers 7.2 Mbit/s at 7 offered.
- **Not verified:** the real-time factor during this run. `hub.out` has only two real-time lines inside the run window, so the log cannot confirm rt held. The results match the earlier real-time numbers (65 DL, 21 UL), so the run looks valid. Check on the next run (W4).
- **Superseded (3 Dec evening, section 7.4 item 16):** this run was not at real time; its DL capacity numbers are not valid.
- **CPU log not used:** `tools/cpu-log.sh` writes rows with 13 fields and integer values, although its `printf` writes seven values with one decimal. The cause is not found; a trace showed only the script's own writes. Dropped (3 Dec evening: removed from git and from `cap-test.sh`).

### 7.4 Status as of 3 Dec, evening

**10. W7: option c CU patch ("A3 report only"), done.** Patch: `Controller/patches/oai-cu-a3-report-only.patch` (new module `openair2/RRC/NR/rrc_gNB_a3_report_only.c/.h`; hooks in `rrc_gNB.c` at the A3 branch (line 1920) and after the periodical report; config parser in `gnb_config.c`; `rc_rrc_msg_copy_subscribed()` in `ran_func_rc.c`). Config in `nr_measurement_configuration`: `A3_report_only = 1;`, `A3_report_only_rsrp_floor` (dBm, default −120), `A3_report_only_margin` (dB, default 8). Lab: `A3_MODE=report` in `RAN/run-node.sh` (Set-5 A3 values + the flag; `A3_FLOOR`, `A3_MARGIN` passed by `tools/lab-up.sh`).
- Fallback (changed from the design in section 6.1): the CU hands over by itself (a) on an A3 report when no RIC subscription asks for RRC message copies (C2), (b) on an A3 or a periodical report when the serving RSRP is below the floor or the best F1-connected neighbour is ≥ margin dB stronger (C4). The margin rule was added because in the co-channel lab the radio link fails on the gap between the cells, not on the absolute RSRP (lab RSRP values are about −41 to −49 dBm, so the floor never fires here). The periodical check is needed because OAI sets A3 `reportAmount r4` (`rrc_gNB.c:820`): the UE sends only 4 A3 reports per trigger. No per-UE state (C7 not needed). C5: refused if `ue->ho_context` is set.
- Log: one line per A3 report (C8); one summary line per UE every 10 s for the periodical checks (`UE n periodical checks (last 10 s): no emergency 20, ...`). 20 checks per 10 s because OAI adds one periodical measId per measObject (`MESSAGES/asn1_msg.c`, `get_MeasConfig()`).
- Patch tests (hub test, 4 moves): 1 flag off → normal Set-5, 4/4 PASS; 2 controller subscribed, no command → no handover until the margin, 4/4 handovers at 8 dB (`A3@8dB`), the UE stayed in sync up to 7 dB weaker; 3 controller commands → only controller handovers (4/4, 1.0–2.0 s, 0 fallback); 4 controller killed with `kill -9` → subscription removed, normal A3 (fresh lab: 6 A3 reports per UE, all `no RIC subscription`, 0 `RIC decides`). In report-only fallback and in Set-5 the UE ping-pongs at the crossing point (Set-5 offset −1 dB), as expected for S2.

**11. Real-time limit under load, `--thread-pool N` (W4).** All load results before 3 Dec evening ran below real time: 20 + 20 Mbit/s DL gave rt 0.75–0.81, 40 + 40 gave 0.65–0.71. Measured with `-q 1`: per-slot UE DL decoding median 310–350 µs, 90th percentile 600–640 µs, max 1.3–1.4 ms, against a 500 µs slot; 4 softmodems with 8 real-time pool threads each on 16 cores (host 61 % idle). OAI help text for `--thread-pool` (`executables/softmodem-common.h`): "use N for no pool … recommended with rfsim". Sweep, one UE per DU, DL per UE (rt): default pool 2 M 0.99, 5 M 0.95, 10 M 0.73–0.75, 15 M 0.67–0.70; with N 2 M 0.99, 5 M 0.985–0.989, 10 M 0.982–0.983, 15 M 0.88. `--thread-pool N` is now the default for DUs and UEs (`RAN/run-node.sh`, `UE/run-ue.sh`). With strong co-channel interference (W8 config A) rt falls again (0.97 at 5 + 5, 0.92 at 10 + 10); hypothesis: failed LDPC decodes run all 8 iterations. Not measured.

**12. W8: load pre-test, done** (`tools/load-pretest.sh`, `tools/load-summary.py`; summary from the controller throughput, per-point rt, invalid points marked). Run 3 Dec 17:1x, gaps 0/3/6 dB, 5 and 10 Mbit/s DL per UE, config A = UE2 on the weaker DU2, config B = both UEs on DU1:
- B: stable at all gaps, MCS 28, BLER 0; 5 of 6 points valid (rt 0.982–0.989).
- A: one valid point: gap 3 dB, 5 + 5 Mbit/s: total 8.5 Mbit/s (A) vs 10.3 (B), A − B = −1.8 Mbit/s. At 3 dB / 10 + 10, UE2 lost the link on DU2 (re-establishment on DU1). At 0 dB rt 0.97 / 0.77 (invalid). 6 dB not tested in A (UE2 was already back on DU1).
- An earlier run below real time (20 + 20 and 40 + 40) showed the same direction: A − B = −15 and −37 Mbit/s; UE2 MCS 1–3 on the weaker cell, UE1 MCS 14 from the interference.
- **Result:** in this co-channel lab a load move to the weaker cell does not help; it loses throughput or the link. The overload case (DU1 full) cannot be tested at rt ≥ 0.98 (DU1 is not full at 10 + 10).

**13. Stale core sessions, fixed.** Symptom: after a plain `tools/lab-down.sh` the next UE sometimes got no IP (AMF: `Duplicated PDU session ID[1]`, `Release SmContext Failed … 500`). Cause: `pkill -TERM -f` matched the `sudo` wrapper, the UE and OAI's helper child (`start_background_system()`, `common/utils/system.c`). sudo relays SIGTERM (sudo manual, "Signal handling"), so the UE got two TERMs; the second stops it at once (`trigger_deregistration()`, `nr-uesoftmodem.c`), and the NAS deregistration was lost. Fix in `tools/lab-down.sh`: `stop … oldest` sends one TERM to the oldest match (the sudo wrapper). Test: 2 cycles, each 2 deregistrations, 0 duplicates, 2 UEs with IP, no core restart.

**14. `lab-down.sh` now stops the controller** (`e2e_ctrl` was not matched by `[x]app_`). Tested.

**15. UE failures in report mode (closed as rare).** Two single failures: 17:53 (`--thread-pool N`) UE1 stopped silently (no RLF, no re-establishment); 18:02 (default pool) UE2 RLF near the crossing point, then re-establishment. Repeat series 18:07–18:35 (`results/rep/run-20261203-180741/`): 3 runs per pool setting, all moves PASS (24/24 per setting). The failures are rare and not tied to `--thread-pool N`. Consequence for the baseline runner: check every run for UE drops and re-establishments, mark such runs invalid, and save the logs of each run.

**16. W14 repeated at real time** (`cap-test.sh`, case A, UE1 alone, 18:45–18:49, `--thread-pool N`). DL: the offered rate was delivered up to 40 Mbit/s (MCS 28, BLER 0, 35 % DL PRB at 40 M), but rt ≥ 0.98 held only up to 25 Mbit/s (15 M 0.985; 20 M 0.985–0.988; 25 M 0.987–0.992; 30 M 0.978–0.984; 40 M 0.967–0.984; the 5 M and 10 M steps were not covered by the read-out). UL: up to 21 Mbit/s at 76 % UL PRB, BLER 0.08–0.11, rt ≥ 0.983 at all steps (5–20 M). So at real time the DL cell cannot be filled (about 22 % DL PRB at 25 Mbit/s), but the UL cell can (about 76–79 % UL PRB).

**Phase 4 implementation stage (3 Dec, 19:00):**

| Item | Status |
|---|---|
| Plan, test matrix, criteria, D1–D12, option c design | Done |
| Controller phases 1–3 and 1b (telemetry, state, handover on command, measurement reports) | Done (Nov) |
| Lab base: real time, URLLC UL and DL, weaker-cell handover, QoS flows, PUCCH protection, small-grant separation in UL and DL | Done (3 Dec) |
| W5 irtt mode, W11 hoppingId, W12 URLLC delay test, W13 DL from the top | Done (3 Dec) |
| 5QI 82 target; rt limit; scope | Decided (D10, D11, D12) |
| W7 option c CU patch | Done (3 Dec, 4 patch tests) |
| W8 load pre-test | Done (3 Dec) |
| W14 capacity at real time | Done (3 Dec evening, item 16) |
| Lab: `--thread-pool N`, clean `lab-down.sh` | Done (3 Dec) |
| Baseline runner with per-run checks (rt ≥ 0.98, UE drops, logs) | Not started |
| `decide/` module, decision log, rules | Not started |

## 8. Work list (before the tests)

| # | Work | Why | Status (3 Dec, 19:00) |
|---|---|---|---|
| W1 | SMF patch (D4) | 5QI 82 needs GFBR | **Done** |
| W2 | OAI UE patch: keep all QoS rules, apply the UL packet filters | UL goes on the wrong flow | **Done** |
| W3 | `ulsch_max_frame_inactivity 0`, then repeat the capacity test | URLLC UL delay is too high | **Done** (UL 6.6 ms median, 70 % within 9 ms on 1–2 Dec; repeated 3 Dec, item 7) |
| W4 | Real-time factor and per-run CPU | Valid baseline numbers | **rt factor: logged** in `results/lab/hub.out`. **Limit 0.98 (D11)**, `--thread-pool N` on DUs and UEs (section 7.4 item 11). `tools/load-summary.py` checks rt per point. **Per-run check in the baseline runner: open.** **CPU per process: dropped**; `tools/cpu-log.sh` removed from git and from `cap-test.sh` (3 Dec). |
| W5 | URLLC delay test with irtt (`tools/urllc.sh`, UE route set automatically) | URLLC KPIs | **Done** (3 Dec) |
| W6 | Restart core + lab, repeat the GBR test (A3) | GBR flow accepted by the CU | **Done, passed (1 Dec)** |
| W7 | P1 test 1 and the option c patch with fallback (section 6.1) | One decision maker | **Done** (3 Dec, section 7.4 item 10) |
| W8 | Load pre-test: both UEs on DU1 vs. one UE per DU, at gaps 0, 3, 6 dB, 5 and 10 Mbit/s DL per UE (changed from 20 + 20 for real time) | Find out if a load move helps at all | **Done** (3 Dec, item 12): the move does not help |
| W9 | PUCCH protection and capacity re-test | Coupling fix and its cost | **Done** (UL 21.6, DL 65.4 Mbit/s; DL value below real time, item 16) |
| W10 | Idle UL small-grant collisions: verify and fix | URLLC UL delay | **Done** (DU2 from the top) |
| W11 | `hoppingId` per DU (DU2 = 41) | Different PUCCH sequences | **Done** (3 Dec, committed) |
| W12 | URLLC delay test again (irtt UE2, 300 s) with W9 + W10 | Is 5QI 82 now met in UL? | **Done** (3 Dec): idle UL 81.4 % within 9 ms; under UE1 UL load 49.7 %. Target decision: D10. |
| W13 | DL allocation from the top on DU2 | DL collisions of small packets (test C: 846 retx) | **Done** (3 Dec): test D 0 retx; committed |
| W14 | Capacity test at real time | Usable load per cell | **Done** (3 Dec evening, item 16): DL ≤ 25 Mbit/s at rt ≥ 0.98 (cell not full), UL about 21 Mbit/s (cell nearly full) |
| W15 | Clean `lab-down.sh` (one TERM to the UE, stop the controller) | Stale core sessions | **Done** (items 13, 14) |

## 9. Open items

- A1: per-flow controller inputs. The controller must know which DRB carries which 5QI. The CU log already prints it (`created new DRB n for QFI q (5QI x)`); the controller still needs it over E2 or from config.
- The controller does not read the UL buffer (BSR) yet. It cannot see the URLLC UL problem.
- **DL co-channel interference under load in the other cell:** answered by W8 (section 7.4 item 12): strong; a load move to the weaker cell does not help.
- Interference scenarios drop rt below 0.98 (item 11). LDPC iteration workaround (`--max-ldpc-iterations`, `doc/tuning_and_security.md`) only if baseline runs fail the rt check (D12).
- UL delay drift in the idle case (between about 3 and 9 ms over time). Working hypothesis: the 5 ms TDD period and the phase of the UL opportunities. Not verified. Future options: more frequent UL opportunities, or configured grants.
- Load scenario with only 2 UEs: maybe a third UE as background load (OAI `--num-ues`; hub support not checked).
- Core side (stage after the RAN controller, D12; not started in the new build): ULCL with extra QoS flows, a path difference between PSA-A and PSA-B. Not needed for the RAN controller.
- DL PRB use plateau at 73 % (measured below real time; check again if it matters).
- After RRC idle, the UE's SDAP rules are gone (upstream limit too). The lab UEs do not go idle.
- The UE namespaces have no route to the DN. `ping -I ue<n>` works; irtt needs `ip route replace 10.150.0.2/32 dev ue<n>` (lost at a UE restart). `tools/urllc.sh` sets it automatically.
- Read the controller view with `tools/cap-summary.py`, not the iperf3 summary.
- Stats path: the DU stats files are under `results/f1-smoke/du<n>/nrMAC_stats.log` in this lab setup (not `results/lab/`). Use them for retransmission counts.
- CPU per process: not measured (section 8, W4).
- Each lab start overwrites the UE, DU and CU logs. Test scripts must copy the logs per run (as the repeat series did).

## 9a. Rules for free5GC database edits (learned 1–2 Dec)

- A hand-made flow rule needs three consistent records per UE, slice and DNN: `policyData.ues.flowRule` (filter, precedence, qosRef, optional `flowDirection`), `policyData.ues.qosFlow` (qosRef, 5qi, mbr/gbr) and `policyData.ues.chargingData` (the same `filter` string as the flow rule).
- Write numbers with `Double(...)` in mongosh. The PCF reads them as float64 and panics on Int32.
- Filter format: `"<DN IP>/32 <port>-<port>"`. The port is the DN-side port.
- `flowDirection: "BIDIRECTIONAL"` (needs the PCF patch): without it the filter is DL only, and the UE sends UL on the default flow.
- The PCF reads the rules only at PDU session setup. Restart after a change (`tools/lab-down.sh all`, `tools/lab-up.sh`).
- UE1 has records for two slices (01010203 qosRef 1, 01112233 qosRef 2) and duplicate `chargingData` records from the webconsole. Harmless; an update by `ueId` + `filter` changes all of them.
- Backups: `results/qos-backup-20261130.json`, `results/qos-backup-20261202.json` (before the 2 Dec W1 change).

## 10. How we start the controller implementation

1. Git branch `phase4-rules` (pushed to origin on 3 Dec).
2. W7, the option c CU patch, with its 4 patch tests (section 6.1). **Done (3 Dec).**
3. W8 result and the per-run checks (W4). **W8 done; per-run checks go into the baseline runner.**
4. Controller skeleton: new `decide/` module with a policy interface (snapshot in, decision out), fixed order: input snapshot → QoS check → cause → target check → stability → `act_request()`. Decision log CSV. Decision interval 1 s (existing window, R10).
5. Rules one at a time, each tested before the next:
   - coverage rule (Set-5 equivalent): must match Set-5 in S1 and beat it in S2;
   - degradation rule (S4);
   - one QoS/load rule (S3, S5, S6, D12).
6. Test runner, baselines (B0, Set-1, Set-5 × S1–S6), baseline document, then the controller comparison.

## 11. Next steps (from 3 Dec, 19:00; scope D12)

The lab is frozen: no more lab tuning; its limits go into the thesis (rt ≥ 0.98 up to 10 + 10 Mbit/s DL with 2 UEs, 25 Mbit/s DL with 1 UE, about 21 Mbit/s UL; co-channel interference).

1. **`decide/` module** with a policy interface (snapshot in, decision out), decision log CSV, decision interval 1 s (existing window, R10).
2. **Coverage rule** (S1, S2): must match Set-5 in S1 and beat it in S2 (no ping-pong).
3. **Degradation rule** (S4) and **one QoS/load rule** (S3, S5, S6 at ≤ 10 Mbit/s per UE; expected result: no move to the weaker cell). UL load can fill a cell at real time (item 16), so UL load is an option for the load scenarios.
4. **Baseline runner:** per-run checks (rt ≥ 0.98 from `hub.out`, UE drops and re-establishments, logs saved per run). Baselines B0, Set-1, Set-5 run in parallel with steps 2–3 where possible.
5. **Comparison runs**, then the baseline and comparison document.
6. Then **core steering** (ULCL), then the **combination**.

Estimate for steps 1–5: about 4–6 working days.

Open items not blocking the controller work: idle UL timing drift, DL PRB plateau, BSR input, third background UE, LDPC workaround (only if needed).
