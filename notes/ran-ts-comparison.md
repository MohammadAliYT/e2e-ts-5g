# RAN traffic steering: controller and baselines, results of 5–6 Dec 2026

Status: 6 Dec 2026, 16:00. Section 8 has the URLLC (ultra-reliable low-latency communication) results with irtt (batch 6dec-irtt).
Abbreviations: UE = user equipment, DU = distributed unit, CU = central unit, UL/DL = uplink/downlink, SNR = signal-to-noise ratio, RLC = radio link control, RLF = radio link failure, HO = handover, rt = real-time factor of the RFsim hub.

## 1. Data set

- Lab: OAI w46 (cb98db5) with the patches in `Controller/patches/`, 2 DUs and 1 CU, co-channel, 2 UEs, RFsim hub (`tools/rfsim-hub`). The lab setup did not change (decision D12).
- Runner: `tools/scenario.sh`, one fresh lab start per run. One line per run in `results/scenario/summary.csv`; the logs of each run are in `results/scenario/<scenario>-<mode>-<time>/`.
- Build: all runs of S1, S2, S4, S4b, S5 and S6 use git c03a064 (5 Dec, 13:24 and later). S3 uses c2bc6c2 (5 Dec, 12:13 and later). All these runs (162 and 10) have "+ uncommitted changes" in `settings.txt`, so git does not prove their exact code. Older runs (pilots) are not in the tables.
- Modes:
  - `decide`: the UE sends A3 reports to the CU, the CU does not hand over, the controller rules decide (coverage, degradation, load report).
  - `decide-base`: as `decide`, load rule off (`E2E_LOAD=0`).
  - `mlb`: as `decide`, the load rule moves the UE (`E2E_LOAD_MOVES=1`). S3 only.
  - `set1`, `set5`: the CU hands over on A3 (3GPP TR 36.839 parameter sets 1 and 5).
  - `none` (B0): no A3 report configuration, no handover.
- Valid run (D11, item 27 of the test plan): the lab start passed, both UEs reported their neighbour cell within 20 s (not in `none`), 3 E2 setups at the RIC, and hub rt ≥ 0.98. Only the rt values whose 10 s interval ends at or before the timeline end count (rule of 6 Dec, set before the new numbers were looked at). This rule changes only S3 `decide` (2 → 4 valid runs of 7, section 4). `summary.csv` still shows the old flag for these 2 runs.
- Target: 5 valid runs per scenario and mode. Some groups have 4 or 6 (rt drops, neighbour not reported).
- Values come from `tools/batch-summary.py` (`python3 -I tools/batch-summary.py 20261205-1324`, for S3 `20261205-1213 s3`). The script has a start time but no end time. Since the batch of section 8, the first command also counts the runs of 6 Dec, 12:15 and later, in S1, S2 and S4b. The tables below do not have these runs. Gap = longest time without a ping reply (ping every 0.2 s), about the interruption time. Drops = "Initiating RRC re-establishment" lines in the UE log (one lost UE gives many attempts).
- Statistics: two-sided Fisher exact test on "UE kept its link to the end" (yes/no per run). With N = 5 per group, 4/5 against 0/5 gives p = 0.048 and 5/5 against 0/5 gives p = 0.008.

## 2. Summary

| Scenario | Question | Controller (`decide`) | Best baseline | Result |
|---|---|---|---|---|
| S1 coverage | at least as good as A3? | 5/5 PASS, 1 HO per UE, gap 0.2–0.3 s | Set-1: 5/5 PASS, gap 0.2–0.5 s | Same as Set-1. Set-5: 23 HOs per UE (ping-pong). B0: RLF. |
| S2 ping-pong | avoids ping-pong? | 5/5 PASS, 0 HO | Set-1: 0 HO | Same as Set-1. Set-5: 20 HOs for UE1. |
| S3 load only | does steering help? | detects, reports only, 15.4 Mbit/s UL in total | – | Limit of co-channel RAN steering: a load move cuts the UL total (`mlb`: 4.9–11.9 Mbit/s, UEs lost). |
| S4 UL degradation at DU1 | detects it and moves? | 4/5 PASS (1 FAIL: RLC failure in OAI, section 5) | none: 0/15 keep UE1 | Controller better: p = 0.001 against all baselines. |
| S4b UL degradation at DU2 | as S4, UE2 | 5/5 PASS | none: 0/15 keep UE2 | Controller better: p < 0.001. |
| S5 degradation + load | no cascade? | 5/5 PASS | none: 0/13 keep UE1 | Controller better: p < 0.001. `decide-base` 4/5 (1 HO execution failure). |
| S6 mobility + load | better than A3? | 5/5 PASS | Set-1: 5/5 PASS | Same as Set-1. Set-5: 23 HOs. B0: 1 RLF per run. |

A3 compares DL RSRP only. In S4, S4b and S5 the DL does not change (D14), so Set-1, Set-5 and B0 never hand over and the UE on the disturbed DU is lost in every valid run.

## 3. Results per scenario

Handovers, drops and gap: UE1 / UE2, one value per valid run. End = serving DU at the end (UE1-UE2; none = UE lost).

### S1 coverage (UE1 moves to DU2, then UE2 moves to DU1)

| Mode | Valid/tried | Result | HOs | Drops | Gap s | End |
|---|---|---|---|---|---|---|
| decide | 5/5 | 5 PASS | 1 / 1 | 0 / 0 | 0.2–0.3 / 0.2–0.3 | du2-du1 |
| set1 | 5/6 | 5 PASS | 1 / 1 | 0 / 0 | 0.3–0.5 / 0.2–0.3 | du2-du1 |
| set5 | 5/5 | 5 FAIL | 23 / 23 | 0 / 0 | 0.2–0.3 / 0.2–1.2 | du2-du1 |
| none | 5/5 | – | 0 / 0 | 1 / 0–1 | 1.0–1.9 / 0.7–4.4 | du2 (re-established), UE2 du1 or du2 |

The controller reaches the result of Set-1. Its reaction is slower than A3 (about 2 s of reports + about 1 s HO, D13), but the gap is the same or shorter. Set-5 ping-pongs at the crossing point: with offset −1 dB and hysteresis 0 the A3 condition is true in both directions while the two cells are equal (`RAN/run-node.sh` lines 69–76; test plan, section 7.5).

### S2 ping-pong (UE1 stays near the cell border, ±1 dB)

| Mode | Valid/tried | Result | HOs | Gap s |
|---|---|---|---|---|
| decide | 5/5 | 5 PASS | 0 / 0 | 0.2–0.8 / 0.2–0.3 |
| set1 | 5/5 | 5 PASS | 0 / 0 | 0.2–0.6 / 0.2 |
| set5 | 5/7 | – | 20 / 0 | 0.3–0.5 / 0.2 |

The coverage rule (3 dB margin, 2 reports in a row) does not move UE1. Set-1 also does not move it. Set-5 moves it 20 times.

### S3 load only (DU1 with UL noise −57 dBFS, both UEs on DU1, 14 + 10 Mbit/s UL)

| Mode | Valid/tried | HOs | Drops | UL Mbit/s UE1 + UE2 = total | End |
|---|---|---|---|---|---|
| decide (old rt rule) | 2/7 | 0 / 1 | 0 / 0 | 7.8 + 7.6 = 15.4 | du1-du1 |
| decide (new rt rule) | 4/7 | 0 / 1 | 0 / 0 | 7.8 + 7.6–7.7 = 15.4 (all 4 runs) | du1-du1 |
| mlb | 3/3 | 0 / 3 | 262–263 / 238–241 | 1.3–2.2 + 2.8–10.0 = 4.9–11.9 | none-none |

The UE2 HO at 0 s is part of the timeline (UE2 moves near DU1; the coverage rule moves it). In `decide` the load rule detects the full cell and only reports it. In `mlb` the move to the co-channel DU2 cuts the UL total and both UEs are lost. Decided by Ali on 5 Dec: S3 is a limit of intra-frequency RAN steering, not a controller failure. Cause of the limit: both cells use the same channel; the OAI UE measures only intra-frequency neighbours (`check_neighboring_cells_task`, `phy_procedures_nr_ue.c` 820–833) and has no measurement gaps (measGapConfig only stored, `rrc_UE.c` 1373, 2889). No new S3 runs (Ali, 6 Dec). The 3 remaining rt drops of `decide` are inside the timeline (about 100–110 s, the end of the traffic).

### S4 UL degradation at DU1 (UE1 on DU1, 5 Mbit/s UL per UE)

| Mode | Valid/tried | Result | UE1 kept | HOs | Drops | Gap s UE1 | End |
|---|---|---|---|---|---|---|---|
| decide | 5/5 | 4 PASS, 1 FAIL | 4/5 | 1 (FAIL run: 0) / 0 | 0 (FAIL run: 317) / 0 | 0.2–0.3 (FAIL run: 107.3) | du2-du2 |
| set1 | 5/7 | – | 0/5 | 0 / 0 | 132–133 / 0 | 45.4–46.1 | none-du2 |
| set5 | 5/6 | – | 0/5 | 0 / 0 | 126–133 / 0 | 44.4–45.9 | none-du2 |
| none | 5/5 | – | 0/5 | 0 / 0 | 120–133 / 0 | 41.7–46.1 | none-du2 |

Fisher: 4/5 against 0/5 (each baseline) p = 0.048; against all baselines (0/15) p = 0.001.

### S4b UL degradation at DU2 (UE2, the UE with the 5QI 82 flow, on DU2)

| Mode | Valid/tried | Result | UE2 kept | HOs | Drops UE2 | Gap s UE2 | End |
|---|---|---|---|---|---|---|---|
| decide | 5/5 | 5 PASS | 5/5 | 0 / 1 | 0 | 0.9–1.4 | du1-du1 |
| set1 | 5/5 | – | 0/5 | 0 / 0 | 122–132 | 46.0–46.3 | du1-none |
| set5 | 5/5 | – | 0/5 | 0 / 0 | 118–134 | 45.9–46.3 | du1-none |
| none | 5/6 | – | 0/5 | 0 / 0 | 117–134 | 46.0–46.3 | du1-none |

Fisher: 5/5 against 0/5 p = 0.008; against 0/15 p < 0.001.

### S5 UL degradation at DU1 + load (UE2 loads DU2 with about 10.6 Mbit/s UL)

| Mode | Valid/tried | Result | UE1 kept | HOs UE1 | Drops UE1 | Gap s UE1 | UL Mbit/s UE1 / UE2 |
|---|---|---|---|---|---|---|---|
| decide | 5/5 | 5 PASS | 5/5 | 1 | 0 | 0.2–0.3 | 5.2 / 10.7 |
| decide-base | 5/5 | 4 PASS, 1 FAIL | 4/5 | 1 | 0 (FAIL run: 218) | 0.2–0.3 (FAIL run: 76.4) | 4.6 / 10.7 |
| set1 | 4/16 | – | 0/4 | 0 | 129–132 | 44.2–45.8 | 3.2 / 10.6 |
| set5 | 5/6 | – | 0/5 | 0 | 123–132 | 42.7–46.1 | 3.2 / 10.5 |
| none | 4/16 | – | 0/4 | 0 | 126–176 | 44.4–60.0 | 3.1 / 10.6 |

Fisher: `decide` 5/5 against 0/13 p < 0.001. The move to the loaded DU2 does not cause a cascade: UE2 keeps about 10.6 Mbit/s in all modes. `decide` and `decide-base` give the same result; the load rule does not change the decision here. The `decide-base` FAIL (`s5-decide-base-20261205-133057`): the controller sent the HO at t = 64 s; the UE got reconfigurationWithSync, then "RAR reception failed" at DU2 (`ue1.log` line 708 and after) and the HO was not confirmed after 10 s (`ctrl.log`). This is an HO execution failure (random access at the target), not a wrong decision.
Many S5 baseline runs were invalid (rt < 0.98, 5 Dec evening). Hypothesis: the core had run 33 h (UPF session-report timeouts from 23:03, `core.out` 7.4 GB); a fresh core gave valid runs again. Not proven.

### S6 mobility + load (UE1 moves toward the loaded DU2)

| Mode | Valid/tried | Result | HOs UE1 | Drops UE1 | Gap s UE1 | End |
|---|---|---|---|---|---|---|
| decide | 5/9 | 5 PASS | 1 | 0 | 0.2–0.7 | du2-du2 |
| decide-base | 5/5 | 5 PASS | 1 | 0 | 0.3 | du2-du2 |
| set1 | 5/7 | 5 PASS | 1 | 0 | 0.3 | du2-du2 |
| set5 | 5/6 | – | 23 | 0 | 0.2–0.6 | du2-du2 |
| none | 5/5 | – | 0 | 1 | 1.9–2.3 | du2-du2 (re-established) |

The controller reaches the result of Set-1. In the lab, DU2 can carry the extra load, so the move to the loaded cell is the right decision and no baseline fails because of load.

## 4. Change of the rt rule (test plan item 27)

Old rule: all hub rt values from the timeline start until after the stop of pings and controller. New rule: only rt values written at or before the timeline end. Applied to all 179 runs of 5–6 Dec: 2 runs change from invalid to valid, both S3 `decide` (`s3-decide-20261205-121618`: rt_min 0.954 → 0.983; `-123026`: 0.953 → 0.983); 0 runs change from valid to invalid. `tools/scenario.sh` uses the new rule from 6 Dec.

## 5. S4 FAIL: RLC failure in OAI

Run `s4-decide-20261206-005744`: FAIL. Cause: RLC failure in OAI (invalid ACK_SN → max RETX → RLF), independent of the controller decision. The run stays in the statistics (1 of 30 controller runs of batch 6dec).

- Until t = 33 s UE1 had a healthy UL: gNB PUSCH SNR 13.6–14.4 dB, UL 5.0–5.2 Mbit/s, MCS 12–14 (`ctrl.csv`). The passing runs had the same values at this time.
- From t ≈ 31 s the UE discarded every RLC STATUS PDU: "ack_sn (80750) not valid (tx_next_ack 118 tx_next 118), discard control PDU" (56 lines, `ue1.log` line 468 and after; OAI `nr_rlc_entity_am.c` 349–356). The gNB acknowledged sequence numbers that the UE had not sent.
- At t ≈ 33 s: "max RETX reached on DRB 1" (`nr_rlc_oai_api.c` 571), then "Initiating RRC re-establishment (cause=otherFailure)". 317 re-establishment attempts followed; gap 107 s.
- Only after this did the gNB SNR fall to 8.4 and then 5.3 dB (MCS 0): the UE no longer sent on this RNTI.
- The degradation rule did not change (decided by Ali, 6 Dec): an earlier trigger (a higher SNR threshold, or "UL silence") would not prevent an RLC failure on a healthy link.
- The root cause in OAI is not known. No OAI issue was found.

## 6. Frequency of the RLC chain (all saved UE logs of 3–6 Dec, read only)

265 run folders, 2 UE logs each (530 logs; corrected on 18 Dec, the text had 146 folders). Classes per UE log:
- A: invalid ACK_SN discards start before the first "max RETX reached" (the chain of section 5).
- B: "max RETX reached" without a discard before it (the usual RLF of a lost UL).
- C: discards, no max RETX.

| Scenario / mode | A | B | C |
|---|---|---|---|
| s1 none | 3 | 10 | 2 |
| s1 set1 | 0 | 1 | 0 |
| s2 decide / set5 | 0 | 2 / 3 | 0 |
| s3 mlb | 0 | 3 | 0 |
| s4 decide | 1 | 0 | 1 |
| s4 set1 / set5 / none | 0 / 2 / 0 | 9 / 7 / 8 | 1 / 0 / 0 |
| s4b decide / set1 / set5 / none | 0 / 0 / 0 / 1 | 0 / 10 / 8 / 8 | 3 / 1 / 2 / 2 |
| s5 set1 / set5 / none | 0 / 0 / 3 | 12 / 7 / 13 | 0 |
| s6 decide / set1 / set5 / none | 0 / 0 / 0 / 1 | 1 / 1 / 0 / 4 | 3 / 0 / 1 / 0 |

All other groups have 0 in all classes (s1 decide, s1 set5, s2 set1, s3 decide, s5 decide, s5 decide-base, s6 decide-base, cal3, ulcap).

- Class A occurs in 11 UE logs. In 9 of them (with time stamps) the gNB UL SNR was 5.0–8.7 dB in the 6 s before max RETX: the link was already bad (baseline runs without HO). One log (`s1-none-20261204-110819`) has no time stamps. Only the S4 `decide` run had the chain on a healthy link (13.6–14.1 dB).
- Class C (discards without failure) occurs in all modes, also in `decide`; mostly 1 line per log.
- The S2 drops of 3 Dec (`s2-decide-20261203-214218`, `-215504`; `s2-set5-20261203-220540`, `-234009`, `-234217`) are class B: "max RETX reached on SRB 1" without a discard before it. They are not the chain of section 5.
- Script: `tools/analysis/rlc_class2.py 20261206-120700` (read only).

## 7. Limits

- N = 5 per group: only large differences are significant (sections 1 and 3).
- Co-channel lab: S3 cannot pass with RAN steering only (section 3, S3).
- Real time: rt ≥ 0.98, so rates and delays can be up to 2 % pessimistic (D11), about the same for all modes.
- The controller decides once per second (D13). It is slower than A3 but has the same or a shorter gap in S1.
- HO execution in OAI can fail (S5 `decide-base`: RAR at the target; S4 `decide`: RLC). These failures count in the statistics.

## 8. URLLC flow of UE2 (irtt, batch 6dec-irtt)

Data: batch `tools/batches/6dec-irtt.txt` (6 Dec, 12:21–14:55, `IRTT=ue2`) and 5 single runs (6 Dec, 15:09–15:29). Build: 50 of the 52 runs have git fdb230f, which is 833ca4d (rt rule of item 27, irtt in the runner) and one commit of notes; 5 of them have uncommitted changes. 2 runs have c03a064 with uncommitted changes; the S1 none run of 15:09 and the S4b set1 runs of 15:16–15:29 use the fix `--wait=3s` (next point).
- Flow: irtt from UE2 to the DN, 227-byte payload every 10 ms in both directions on port 2112, the 5QI 82 flow of D2 (CU: "UE 2: created new DRB 2 for QFI 2 (5QI 82)"). It runs during the whole timeline: about 17 000 packets per S1 run, 13 000 per S4b run, 7 500 per S2 run.
- Miss = lost packet or one-way delay > 9 ms (the RAN part of the 10 ms PDB of 5QI 82; `tools/irtt-summary.py`). p99 = 99th percentile of the one-way delay of all sent packets ("lost" when more than 1 % of the packets are lost).
- Pooled per scenario and mode over the valid runs (read-only script `tools/analysis/irtt_pool.py`).

| Scenario / mode | Valid runs with irtt | Packets | Lost | UL miss | UL p99 | DL miss | DL p99 |
|---|---|---|---|---|---|---|---|
| S1 decide | 5 | 84 928 | 0 % | 14.2 % | 16.7 ms | 0.3 % | 5.3 ms |
| S1 set1 | 5 | 84 893 | 0 % | 13.2 % | 16.6 ms | 0.4 % | 5.4 ms |
| S1 set5 | 5 | 84 909 | 0.21 % | 17.3 % | 145.3 ms | 2.7 % | 95.9 ms |
| S1 none | 5 | 84 920 | 2.61 % | 23.7 % | lost | 8.6 % | lost |
| S4b decide | 5 | 64 854 | 0 % | 9.9 % | 21.5 ms | 1.1 % | 10.5 ms |
| S4b set1 + set5 + none | 2 (14 runs, see below) | 181 656 | 34.43 % | 44.2 % | lost | 35.4 % | lost |
| S2 decide | 6 | 44 952 | 0 % | 11.5 % | 22.1 ms | 0.3 % | 5.3 ms |

- S1: the controller and Set-1 give the same URLLC result. Set-5 (23 handovers per walk) loses packets and raises the UL p99 from about 17 ms to 145 ms. B0 (RLF and re-establishment) loses 2.6 % of the packets.
- S4b: the controller moves UE2 before its UL breaks and keeps the flow (0 lost). In all baselines UE2 is lost and about one third of the packets are lost.
- In all modes 10–14 % of the UL packets miss 9 ms, also without a handover (S2: 11.5 %). This is the UL delay limit of the lab (W12, 3 Dec: 81.4 % within 9 ms in idle UL), not an effect of the steering. The DL meets 9 ms for ≥ 99 % of the packets when no handover fails.

S4b baselines with irtt and the rt limit (D11):
- Only 2 of the 14 baseline runs with irtt are valid (rt_min of the 14 runs 0.956–0.981, mean 0.976). Without irtt the same runs are valid: 17 of 18 (5 Dec and 6 Dec, rt_min 0.979–0.986, mean 0.984).
- Check of 6 Dec, S4b set1 alternately without and with irtt: 0.985 / 0.972 / 0.986 / 0.981. So the irtt flow lowers the rt in S4b by about 0.008. In S1 and S2 (no UL load) the rt does not change.
- Cause: not known. More UL HARQ work at DU2 is ruled out (UE2 UL HARQ errors per run 372–747 with irtt, 342–768 without, `ctrl.csv` `ul_harq_err`). Hypothesis: the per-packet work of the 100 packets/s flow in UE2, DU2 or the hub; check: CPU per process (`pidstat -u 1`) in one S4b run with and one without irtt.
- Handling: the radio KPIs of the S4b baselines come from the valid runs without irtt (section 3). The URLLC values of the S4b baselines come from all 14 irtt runs and are indicative only (rt below the D11 limit). The result is the same in each run: 34.3–34.6 % lost, also in the 2 valid runs.

irtt end wait (runner fix of 6 Dec): in 2 S1 none runs of the batch the irtt result was missing. After an RLF the RTT reached 7–11 s, so the default end wait of irtt ("3x4s" = 3 × the largest RTT) was 20.5–23 s. The runner stopped the client after 20 s with SIGINT, and in this wait phase irtt 0.9.0 exits with code 1 and writes no JSON (`client.go` `wait()` returns the context error; `irtt_client.go` `runClientCLI` calls `exitOnError` before `writeResultJSON`). Fix: `--wait=3s` (a fixed wait). A reply later than 3 s counts as lost, which is a miss anyway, so the values do not change. Test: S1 none run of 15:09, valid, irtt.json written, "wait 3s".
