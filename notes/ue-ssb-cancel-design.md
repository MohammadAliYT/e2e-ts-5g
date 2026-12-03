# Design: serving-cell SSB cancellation for UE handover sync (OAI UE patch)

Status: **built and tested (23 Nov 2026)**. Offline: target PBCH decodes up to +9 dB. Lab: 20/20 handovers PASS at 0, 3 and 6 dB, with and without load.
**Update 2 Dec 2026:** the same method in RRC_CONNECTED, after the handover (section 8). Without it, a UE on a co-channel cell 3 or 6 dB weaker declares radio link failure after about 2.2 s.
Patch: `Controller/patches/oai-ue-ho-ssb-cancel.patch` (5 files). Test harness: `Controller/patches/oai-pbchsim-2cell.patch`. Link fix for `nr_pbchsim`: `Controller/patches/oai-ue-ssb-arfcn-in-phy.patch`. RRC_CONNECTED: `Controller/patches/oai-ue-conn-ssb-cancel.patch` (section 8).
Lab tools: `tools/hub-ho-test.sh` (options `HO_GAP`, `HO_LOAD`, `HO_DWELL`), `tools/ho-gap-table.sh`.
Base: OAI w46, commit cb98db5. Style: ASD-STE100. Abbreviations are spelled out at first use in each section.

## 1. Problem

A handover to a weaker cell failed in the hub lab (21 Nov 2026):
- UE2 on DU1 (PCI 0), target DU2 (PCI 1) 3 dB or 6 dB weaker, with and without load.
- UE log: `Starting re-sync detection for target Nid_cell 1` → `Initial sync: pbch not decoded` (many times) → `Timer T304 expired` → RRC (radio resource control) re-establishment on DU1.
- A handover at 0 dB (equal cells) passed (`tools/hub-ho-test.sh`, 4/4 PASS).

Both DUs are synchronous and use the same SSB (synchronization signal block) position. The SSB of DU1 lies on top of the SSB of DU2 and is stronger.

**Cause, as found in the offline test (section 5.1).** The first design assumed that the PSS/SSS (primary/secondary synchronization signal) search for PCI 1 works and only the PBCH (physical broadcast channel) decode fails. The test showed that the block is earlier:
1. The PSS search is limited to the target group (PCI mod 3), so it finds DU2. This step works.
2. The SSS search (`rx_sss_nr()`) was called with no target limit (`-1`) and tests all 336 groups. It takes the channel phase of each subcarrier from the received PSS, with the amplitude scaled out (`pss_ch_est_nr()`). The PSS of DU1 is on the same 127 subcarriers. When DU1 is stronger (gap > 0 dB), the measured phase is the phase of DU1, so the SSS terms of DU2 add with random signs. Result: a wrong PCI (logged: 703, 154) or, with the search limited to PCI 1, an SSS metric of 0.
3. The PBCH is then decoded for a wrong PCI, which gives `pbch not decoded`.
4. The PBCH DM-RS (demodulation reference signal) offset v = PCI mod 4 (TS 38.211 clause 7.4.3.1) puts the DM-RS of DU2 on the PBCH data of DU1. This also blocks the PBCH decode, but only after the SSS step.

## 2. Requirement

- The UE decodes the PBCH of a known target PCI when a stronger synchronous cell on the same frequency covers it.
- No change of behaviour when there is no target PCI (normal initial sync, neighbour search), or when the cancellation cannot run.
- Code in one module (one job per file). Comments in ASD-STE100.
- Proof: offline with OAI's own simulator, then in the lab.

## 3. Facts from the OAI source (w46, cb98db5)

| # | Fact | Source |
|---|---|---|
| F1 | Handover sync runs the full initial sync with `UE->target_Nid_cell` set. | `executables/nr-ue.c:529`, `:1093` ("SSB position provided") |
| F2 | The PBCH is decoded once, from one SSB, in `nr_pbch_detection()`. No combining, no interference handling. | `openair1/PHY/NR_UE_TRANSPORT/nr_initial_sync.c:40-133` |
| F3 | `fp->Nid_cell` changes only after a successful sync. During the target search it still holds the serving PCI. | `nr_initial_sync.c:452` |
| F4 | The UE PHY does not keep the serving MIB. | `nr_initial_sync.c`, `nr-ue.c` |
| F5 | The gNB PBCH generator `nr_generate_pbch()` uses from `PHY_VARS_gNB` only `nr_pbch_interleaver` (set by the public `nr_init_pbch_interleaver()`) and `TX_AMP`; from the nFAPI config only the PCI and `ssb_subcarrier_offset`; plus MIB bytes, SFN, half-frame bit, SSB index. DM-RS: `nr_generate_pbch_dmrs()`. | `openair1/PHY/NR_TRANSPORT/nr_pbch.c:26`, `:198-330` |
| F6 | `nr-uesoftmodem` links the gNB PHY library `PHY_NR`, so F5 is available in the UE. | `CMakeLists.txt` |
| F7 | Byte order: UE `decoded_output[i]` = byte i of the gNB `bchPayload` (little-endian). | `openair1/SIMULATION/NR_PHY/pbchsim.c` payload check |
| F8 | `nr_pbchsim` runs the real gNB SSB generation, a channel, AWGN and `nr_initial_sync()`. One cell only (two cells with our harness patch). | `pbchsim.c` |
| F9 | `pss_search_time_nr()` limits the PSS search to `target_Nid_cell % 3`. `rx_sss_nr()` has a `target_Nid_cell` parameter (limits the search to one group), but `nr_search_ssb_common()` calls it with `-1`. | `pss_nr.c`, `sss_nr.c`, `nr_initial_sync.c` |
| F10 | `nr_search_ssb_common()` has 3 callers: `nr_scan_ssb()` (initial and handover sync, target = `ue->target_Nid_cell`), the neighbour search `nr_ue_measurements.c:398` (target `-1`), `executables/ue_low_phy/sync.c:89` (target = expected PCI, not used in the lab). All use designated initializers. | lab tree |
| F11 | `NR_N_SYMBOLS_SSB` is in `PHY/NR_REFSIG/ss_pbch_nr.h`; `PHY/defs_nr_UE.h` does not include it. The search struct `nr_ssb_search_params_t` is in `PHY/defs_nr_UE.h`. | source |
| F12 | OAI log levels: error 0, warn 1, analysis 2, info 3, debug 4. `nr_pbchsim -L <n>` sets the level. | `common/utils/LOG/log.h` |

## 4. Design (as built)

### 4.1 Changes

1. **SSS search limited to the target PCI** (`nr_search_ssb_common()`): `rx_sss_nr(..., params->target_nid_cell, ...)` instead of `-1`. The PSS search already uses the target. In a handover the target PCI comes from `reconfigurationWithSync` (TS 38.331), so the UE does not have to guess it. With `-1` (initial sync, neighbour search) nothing changes.
2. **Hook before the SSS step**: new fields `pre_sss` (function) and `pre_sss_ctx` in `nr_ssb_search_params_t` (`defs_nr_UE.h`). `nr_search_ssb_common()` calls the hook after the FFT of the 4 SSB symbols and before the SSS detection. Callers that do not set it get `NULL` (no call).
3. **Serving-SSB cancellation** (`nr_scan_ssb()` sets the hook): condition `target_Nid_cell >= 0` and `target_Nid_cell != fp->Nid_cell` (handover to another PCI).

### 4.2 Cancellation steps (`nr_ue_ssb_cancel.c`)

1. Decode the serving PBCH in the same SSB symbols: `nr_pbch_detection(..., fp->Nid_cell, ...)`. The serving cell is the stronger cell, so the decode passes. Result: MIB bytes, extra byte, half-frame bit, SSB index.
2. If step 1 fails: stop; the SSB symbols do not change.
3. Rebuild the serving SSB with the gNB generators (F5, F6):
   - PSS: `nr_generate_pss()`; SSS: `nr_generate_sss()` (the gNB function; the SSS helper of our other patches did not move);
   - PBCH DM-RS: `nr_gold_pbch()` + `nr_generate_pbch_dmrs()` (half-frame bit only when Lmax = 4, as in the gNB);
   - PBCH data: `nr_generate_pbch()` with a static stub `PHY_VARS_gNB` (interleaver, `TX_AMP` = 1024). SFN 4 LSBs: bits 0–3 of the extra byte, reversed. k_SSB MSB: bit 5 of the extra byte.
4. Estimate the serving channel per subcarrier from PBCH symbols 1 and 3 (all 240 subcarriers): least squares z = r·conj(x)/|x|², mean of both symbols, timing ramp removed, mean over 2 × 7 + 1 subcarriers, ramp put back.
5. Subtract on all 4 SSB symbols: out = in − h·x. Write the result back into the SSB symbols (in place).
6. Use the result only if the rebuilt SSB explains at least 25 % of the power on symbols 1 and 3.

The SSS detection and the target PBCH decode then run on the cleaned symbols. The RSRP of the found cell is also measured on the cleaned SSS symbol (target only).

### 4.3 Log line

One line per handover sync (level info):
`[e2e-ts ssb-cancel] target PCI 1, SSS PCI 1, tried 1; serving PCI 0: decoded 1, explained 0.69, removed 4.9 dB, used 1; PBCH decoded`

### 4.4 Files in the patch

| File | Change |
|---|---|
| `openair1/PHY/NR_UE_TRANSPORT/nr_ue_ssb_cancel.h` | new: result and context types, `nr_ue_ssb_cancel_serving()`, `nr_ue_ssb_cancel_hook()` |
| `openair1/PHY/NR_UE_TRANSPORT/nr_ue_ssb_cancel.c` | new: rebuild, channel estimate, subtract, hook |
| `openair1/PHY/defs_nr_UE.h` | `pre_sss`, `pre_sss_ctx` in `nr_ssb_search_params_t` |
| `openair1/PHY/NR_UE_TRANSPORT/nr_initial_sync.c` | SSS target limit, hook call, hook setup in `nr_scan_ssb()`, log line |
| `CMakeLists.txt` | `nr_ue_ssb_cancel.c` in `PHY_NR_UE_SRC` |

### 4.5 Differences from the first design

| First design | As built | Reason |
|---|---|---|
| Cancel before the PBCH decode | Cancel before the SSS step | Offline test: the SSS step fails first (section 1). |
| SSS search unchanged | SSS search limited to the target PCI | The SSS found wrong PCIs (703, 154). |
| Move our SSS helper into the module | Use the gNB `nr_generate_sss()` | No change to the other patches. |

## 5. Tests and results

### 5.1 Offline (`nr_pbchsim`, patch `oai-pbchsim-2cell.patch`)

Harness options: `-Q` second-cell PCI, `-T` its gain in dB relative to the `-N` cell, `-J` its frame number, `-D` delay in samples, `-H` 0 = serving + target PCI set in the UE (handover sync). A sync to the wrong PCI counts as a failure.

Harness check before the patch (it matches the lab): -100 to 0 dB → 0/20 failed; +3 and +6 dB → 20/20 failed.

Command: `nr_pbchsim -I -m 1 -R 106 -N 1 -Q 0 -H 0 -J 5 -T <gap> -n 20 -s 20 -S 20.1`

| Gap (DU1 stronger by) | Before | Cancel before PBCH only | SSS limit only | Full patch | explained (expected) | removed (expected) |
|---|---|---|---|---|---|---|
| one cell | 0/20 | 0/20 | 0/20 | 0/20 | – | – |
| −6 dB | 0/20 | 0/20 | 0/20 | 0/20 | – | – |
| 0 dB | 0/20 | 0/20 | 0/20 | 0/20 | 0.54 (0.50) | 3.2 dB (3.0) |
| +3 dB | 20/20 | 20/20 | 20/20 | **0/20** | 0.69 (0.67) | 4.9 dB (4.8) |
| +6 dB | 20/20 | 20/20 | 20/20 | **0/20** | – | – |
| +9 dB | – | 20/20 | 14/20 | **0/20** | 0.89 (0.89) | 9.7 dB (9.5) |
| +12 dB | – | – | 20/20 | 20/20 | – | – |

"Expected" is the power share of DU1: g/(1+g) and 10·log10(1+g), g = gap as a linear value. The measured values agree within about 0.2 dB, so the rebuild is correct (closes O1 and F7 check).

### 5.2 Lab (23 Nov 2026, `tools/ho-gap-table.sh`)

Each case restarts the lab and runs `tools/hub-ho-test.sh` (4 handovers: UE1 DU1→DU2→DU1, UE2 DU2→DU1→DU2). `HO_GAP`: the target is still that much weaker when the handover is sent. `HO_LOAD`: 10 Mbit/s DL UDP to the moving UE during the move. Handover through E2 (`tools/ho.sh`).

| Gap | Load | Handovers | Cancel used | Target PBCH decoded | T304 expiry | Re-establishment | Ping loss |
|---|---|---|---|---|---|---|---|
| 0 dB | none | 4/4 PASS | 4 | 4 | 0 | 0 | 0 % |
| 3 dB | none | 4/4 PASS | 4 | 4 | 0 | 0 | 0 % |
| 6 dB | none | 4/4 PASS | 4 | 4 | 0 | 0 | 0 % |
| 3 dB | 10 Mbit/s DL | 4/4 PASS | 4 | 4 | 0 | 0 | 0 % |
| 6 dB | 10 Mbit/s DL | 4/4 PASS | 4 | 4 | 0 | 0 | 0 % |

Total: 20/20 PASS. Before the patch, every 3 dB and 6 dB case ended in T304 expiry and re-establishment. Handover time (`ho.sh` call): 5.1–6.1 s in every case, with and without the patch.
UE logs: `results/hub-ho/table-20261123-152422/`.
**Note (2 Dec):** these runs were below real time (rt < 1). The handover sync result stays valid, but the time on the weak cell after the handover was too short (in radio time) to show the RRC_CONNECTED problem of section 8.

## 6. Limits (state in the thesis)

- Offline limit: between +9 and +12 dB. Cause not checked yet. The lab tested only up to 6 dB.
- The patch removes only the SSB of the serving cell. It does not remove the data signal of a loaded serving cell (PDSCH/PDCCH). In the lab, 10 Mbit/s DL load did not cause a failure; higher load is not tested.
- It needs synchronous cells with the same SSB position (true in the hub lab, typical in a single-carrier TDD campus network).
- It is a UE receiver improvement (implementation choice). It does not change any 3GPP procedure. The target PCI comes from the handover command (`reconfigurationWithSync`, TS 38.331).
- The hub lab has a flat channel (no fading). A real channel makes the channel estimate (step 4) less exact, so the limit is lower.

## 7. Open items

- O1: DM-RS amplitude of the rebuild. **Closed**: the gNB writes PSS, SSS, DM-RS and PBCH with `TX_AMP`; offline "explained" values match theory.
- O2: PSS amplitude relative to the PBCH. **Closed**: the channel estimate from symbols 1 and 3 also removes the PSS (symbol 0) correctly in the offline test.
- O3: `get_softmodem_params()` in `nr_generate_pbch()` in the UE binary. **Closed**: works in `nr_pbchsim` and `nr-uesoftmodem` (lab).
- O4 (new): cause of the +12 dB limit.
- O5 (2 Dec): a lab test above 6 dB in RRC_CONNECTED (for example `HO_GAP=9 HO_DWELL=10`). Partly answered 3 Dec: in report mode the UE stayed in sync up to 7 dB weaker (4 s per step) before the 8 dB margin fallback.

## 8. RRC_CONNECTED: neighbour SSB cancellation before the serving PBCH decode (2 Dec 2026)

Status: **built and tested (2 Dec 2026)**. Patch: `Controller/patches/oai-ue-conn-ssb-cancel.patch` (new module `nr_ue_ssb_cancel_conn.c/.h`; uses `nr_ue_ssb_cancel_serving()` of section 4 without change). Apply after `oai-ue-ho-ssb-cancel.patch`. Lab tool: `tools/hub-ho-test.sh` option `HO_DWELL` (extra seconds on the weaker target).

### 8.1 Problem

With the lab at real time (rt 1.000, 2 Dec), `HO_GAP=6 tools/hub-ho-test.sh` failed: ue1 DU1→DU2 FAIL (2 re-establishments), ue2 DU2→DU1 FAIL. At half speed the same test passed. The 23 Nov results of section 5.2 ran below real time, so they did not show this.

UE log (`results/ho-debug/1345/ue1.log`): the handover itself passed (`CFRA: RAR successfully received` at frame 792). After it, 109 × `Error decoding PBCH!` and no decoded PBCH, then `Timer T310 expired` and re-establishment on the old cell. In the same 2.2 s the UE received a TA command (frame 892) and sent 4 measurement reports, so PDCCH, PDSCH and PUSCH worked.

### 8.2 Cause (OAI w46)

| # | Fact | Source |
|---|---|---|
| G1 | The UE in-sync / out-of-sync indication is the serving PBCH CRC result, one per SSB (marked "TODO to be removed from here"). 3GPP evaluates a hypothetical PDCCH error rate (Qout / Qin) on the RLM reference signal instead. | `phy_procedures_nr_ue.c:118, 126-129`; TS 38.133 clause 8.1, TS 38.213 clause 5 |
| G2 | 10 out-of-sync in a row start T310; 1 in-sync stops it. Our config does not set the timers, so the defaults apply: T310 2000 ms, N310 10, N311 1. | `rrc_timers_and_constants.c`; `gnb_paramdef.h` |
| G3 | Timing and frequency tracking run only after a decoded PBCH. | `phy_procedures_nr_ue.c`, `pbch_process()` |
| G4 | Section 4 cancels only during the handover sync. After the handover, the normal PBCH decode runs without cancellation, and it fails 20/20 at +3 and +6 dB (column "SSS limit only" in section 5.1). | section 4.1, 5.1 |
| G5 | All 4 SSB symbols are in one slot, and the whole slot is in `common_vars.rxdata` when `pbch_processing()` runs. | `phy_procedures_nr_ue.c` |
| G6 | The UE knows the neighbour PCIs, their SSB frequency and their measured RSRP. | `meas_config.nr_neighboring_cell[]`, `measurements.neighboring_cell_info[]` |

Result: on a cell more than about 0 dB weaker, every SSB gives out-of-sync. After about 0.2 s + 2 s (10 × 20 ms SSB period + T310), the UE declares RLF. 109 counted failures ≈ 110 expected. In the test, `ho.sh` waits 3 s (wall clock) after the handover; at rt 1 this is 3 s of radio time (> 2.2 s → FAIL), at half speed 1.5 s (< 2.2 s → PASS).

### 8.3 Design (as built)

1. In `nr_process_pbch_symbol()`, at the first PBCH symbol of the serving SSB: `nr_ue_ssb_cancel_conn_prepare()` FFTs the 4 SSB symbols and calls `nr_ue_ssb_cancel_serving()` with the PCI of a known neighbour on the serving SSB frequency.
2. Neighbour order: measured neighbours first, strongest RSRP first, then the others. The first neighbour whose SSB is removed is used in that SSB.
3. Only the PBCH channel estimate and the LLRs use the clean symbols, so the decode, the link indication, the timing and the frequency tracking. The RSRP and noise measurements use the received symbols (A3 and controller inputs do not change).
4. If no neighbour decodes, or the rebuild explains less than 25 % of the power: the received symbols are used (as without the patch).
5. Mode (environment variable `E2E_SSB_CANCEL_CONN`, passed by `tools/lab-up.sh` and `UE/run-ue.sh`):
   - `fail` (default): start after a failed serving PBCH decode; continue while the cancellation is used or the decode fails; stop when the PBCH decodes without help. Normal UE behaviour when nothing fails, so the A3 baselines are not affected.
   - `always`: try on every serving SSB when a co-channel neighbour is known.
   - `off`: as without the patch.
6. State per UE in `PHY_VARS_NR_UE.e2e_ssb_cancel_conn` (used only by the UE RX thread, one slot after the other).
7. Log: mode at start; `start` / `stop`; `removed SSB of PCI x (explained, removed dB); PBCH decoded|not decoded` at the first use and first failure per period; one summary line per 10 s when something happened.

| File | Change |
|---|---|
| `openair1/PHY/NR_UE_TRANSPORT/nr_ue_ssb_cancel_conn.h/.c` | new module |
| `openair1/SCHED_NR_UE/phy_procedures_nr_ue.c` | include; clean symbols for estimate and LLRs; result call after the decode |
| `openair1/PHY/defs_nr_UE.h` | `void *e2e_ssb_cancel_conn` |
| `CMakeLists.txt` | new source |

### 8.4 Lab results (2 Dec 2026, rt 1.000)

| Case | Mode | Handovers | `Error decoding PBCH` | T310 | explained / removed (expected) |
|---|---|---|---|---|---|
| HO_GAP 6 | off | 2 FAIL, 1 skipped | 282 + 396 | 3 | – |
| HO_GAP 6 | fail | 4/4 PASS | about 1 per start | 0 | – |
| HO_GAP 6, HO_DWELL 10 | fail | 4/4 PASS | about 1 per start | 0 | 0.80 / 7.0 dB (0.80 / 7.0 dB) |
| HO_GAP 3, HO_DWELL 10 | fail | 4/4 PASS | 3 + 5 | 0 | 0.68 / 4.8 dB (0.67 / 4.8 dB) |
| crossing point (0 dB) | fail | in all runs | – | 0 | 0.51 / 3.0 dB (0.50 / 3.0 dB) |

- With clean symbols, the PBCH decoded every time: 0 failures in more than 2,300 cancelled SSBs.
- rt stayed at 1.000 (no visible CPU cost).
- At the crossing point (0 dB) the serving PBCH also fails sometimes without help (`received 234/1`); `fail` mode handles it.
- Logs: `results/ho-debug/conn-off-1530`, `results/ho-debug/conn-fail-1532`; run tables `results/hub-ho/run-20261202-*.txt`.

### 8.5 Limits (state in the thesis)

- It is a UE receiver improvement. It does not make OAI's link indication conform to TS 38.133 (G1). Whether a 3GPP-conformant UE stays in sync on a co-channel cell 6 dB weaker depends on its RLM receiver; this is not tested here. The "how much weaker" limit stays a controller rule parameter.
- Same limits as section 6: synchronous cells, same SSB position, flat channel, offline limit between +9 and +12 dB.
- Only one neighbour SSB is removed per SSB (the lab has one neighbour).

## Sources

- OAI w46 (cb98db5): files listed in sections 3 and 8.2.
- 3GPP TS 38.211 clause 7.4.2 (PSS, SSS), 7.4.3.1 (SS/PBCH block structure, DM-RS offset v = PCI mod 4).
- 3GPP TS 38.331 (`reconfigurationWithSync`, target `physCellId`; N310, T310, N311).
- 3GPP TS 38.133 clause 8.1 (radio link monitoring, Qout / Qin), TS 38.213 clause 5 (radio link monitoring indications).
- Lab logs 21 Nov 2026: `results/f1-smoke/ue2/ue2.log`, `results/f1-smoke/du2/du2.log`. Lab logs 23 Nov 2026: `results/hub-ho/table-20261123-152422/`. Lab logs 2 Dec 2026: `results/ho-debug/1345/`, `results/ho-debug/conn-off-1530/`, `results/ho-debug/conn-fail-1532/`.
