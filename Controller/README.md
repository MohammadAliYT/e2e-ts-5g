# Controller

The E2E (end-to-end) traffic steering controller of the thesis. It runs as an **xApp**
on FlexRIC's near-RT RIC (RAN Intelligent Controller). It does not talk to the free5GC
core: the core controller is in `Core/ctrl/`. The joint controller (`Joint/ctrl/`) decides for
both parts and uses this xApp only to read the radio values and to send the handovers.

State: **phase 4 "Decide", three rules: coverage, degradation and load** (the load rule only
reports by default). The xApp reads MAC (Medium Access Control),
RLC (Radio Link Control) and KPM (Key Performance Measurement) reports from both DUs
(Distributed Units) and KPM from the CU (Central Unit). Every second it writes one CSV
row per DU entry (DU, RNTI). It also keeps one entry per UE (User Equipment), keyed by
the CU UE ID: serving DU, current RNTI (Radio Network Temporary Identifier), handovers,
active/idle and medians. It writes this view to a second CSV (state CSV).
It also reads a copy of every UE MeasurementReport from the CU (RC REPORT style 1): serving
and neighbour RSRP per CU UE ID.
On a manual command (FIFO, see "Commands") it sends an RC (RAN Control) handover to the
CU with an explicit target cell, and confirms it from the UE view. With `E2E_DECIDE=1` a
policy decides per UE every second and writes a decision log (see "Decide"). The policy has three
rules: coverage (S1, S2), degradation (S4) and load (S3).

**Never subscribe GTP (148) or PDCP (144) on the CU**: GTP crashed the CU on 19 Nov
(`read_gtp_sm` asserts one QoS flow per PDU session; the lab has 2 DRBs).
`e2/subscribe_cu.c` stops the controller if anyone tries.

## Folder layout

```
Controller/
  README.md                this file
  patches/                 changes to FlexRIC / OAI, kept as git diffs; apply order in patches/series
  xapp/e2e_ctrl/           the controller xApp (C)
    main.c                 start -> find DUs -> subscribe -> write CSV -> stop
    config.h               every fixed setting (intervals, slice, DRB numbers, table sizes)
    CMakeLists.txt         build as part of FlexRIC
    e2/                    talking to the RAN over E2
      nodes.c/.h           list E2 nodes, keep the DUs, sort by nb_id (DU1 = 3584, DU2 = 3585)
      f1_setup.c/.h        F1 Setup Request (from the E2 node config) -> NR Cell ID
      ran_func.c/.h        find a RAN function (service model) in a node's list
      kpm_sub.c/.h         KPM REPORT style 4 subscription (per UE, slice filter), DU and CU
      subscribe_du.c/.h    MAC + RLC + KPM per DU, callbacks -> collect/
      subscribe_cu.c/.h    KPM on the CU, with the GTP/PDCP guard
      rc_handover.c/.h     RC CONTROL style 3 Handover Control to the CU (explicit target NR CGI)
      rc_meas_sub.c/.h     RC REPORT style 1 on the CU: a copy of every UE MeasurementReport
    collect/               one file per report type: E2 report -> state
      mac.c/.h             MCS, BLER, PUSCH/PUCCH SNR
      rlc.c/.h             byte counters -> DL and UL bytes, DL queue (over all DRBs of the UE)
      kpm_values.c/.h      walks the (name, value) pairs of one KPM report
      kpm_du.c/.h          RNTI <-> CU UE ID, DRB.UEThpDl/Ul, RRU.PrbTotDl/Ul, DRB.RlcSduDelayDl
      kpm_cu.c/.h          per CU UE ID: DRB.PdcpSduVolumeDL/UL, amf_ue_ngap_id
      cu_ue_id.c/.h        the CU UE ID inside a gNB-type E2SM UE ID
      rc_meas.c/.h         RC REPORT style 1 indications -> state/cu_table (MeasurementReports)
      meas_report_dec.c/.h decode one MeasurementReport (UPER): serving and neighbour SSB RSRP
    state/
      ue_table.c/.h        DU side: per DU and RNTI, 1 s windows, owns the one lock
      cu_table.c/.h        CU side: per CU UE ID (same lock)
      cu_meas.c/.h         per CU UE ID: latest serving RSRP and neighbour list (strongest first)
      median.c/.h          median of the last MED_WINDOWS windows
      cell_view.c/.h       per DU: cell PRB use DL/UL (medians), UEs on the DU
      ue_view.c/.h         per CU UE ID: serving DU, RNTI re-map, handovers, active/idle, medians
    act/
      cmd_fifo.c/.h        command FIFO reader ("ho <CU UE ID> <DU number>", "show")
      act.c/.h             handover requests: check, send (lock released), confirm; act_status()
    decide/                phase 4, only with E2E_DECIDE=1
      decide.c/.h          the decide step in the 1 s loop: part 1 under the lock, part 2 after it
      snapshot.h           what the policy sees of one UE (pure data)
      snapshot_build.c/.h  fill the snapshot from state/ and act/ (lock held)
      policy.c/.h          snapshot in, decision out (pure: no E2, no lock, no clock)
      stability.c/.h       hold after a serving-DU change, pending handover, failed target (pure)
      decide_cfg.c/.h      settings from config.h and environment variables (pure)
      decision_log.c/.h    decision log CSV
    loop/
      tick.c/.h            the 1 s control loop
    output/
      csv.c/.h             main CSV file (one row per DU entry)
      csv_row.c/.h         the main CSV columns; joins the CU entry to the DU row by CU UE ID
      state_csv.c/.h       state CSV (one row per CU UE ID)
      raw_csv.c/.h         each MAC and RLC report (10 ms), only with $E2E_RAW_DIR
    test/                  unit tests of the pure decide/ modules (own CMake project, no FlexRIC)
```

## Data flow

```
 DU1 / DU2 --E2--> near-RT RIC --E42--> e2/subscribe_du.c     e2/subscribe_cu.c <-- CU
                                            |                       |
                     collect/mac.c  rlc.c  kpm_du.c          collect/kpm_cu.c
                                            |                       |
                                  state/ue_table.c (RNTI)   state/cu_table.c (CU UE ID)
                                            |                       |
                                            +--- loop/tick.c (every full second) ---+
                                            |                       |               |
                                   output/csv.c          state/ue_view.c    state/cell_view.c
                                            |                       |               |
                             e2e_ctrl_<date>.csv          output/state_csv.c -------+
                                                                    |
                                                      e2e_ctrl_<date>_state.csv
```

Rule of thumb: `e2/` knows E2, `collect/` knows the report formats, `state/` knows
UEs and cells, `loop/` knows the clock, `output/` knows the files. A module only includes the headers of the modules
below it in this picture.

## Build (on the lab PC)

```bash
cd ~/e2e-ts-5g
cmake --build upstream/oai/openair2/E2AP/flexric/build --target e2e_ctrl -j4
```

The folder `Controller/xapp/e2e_ctrl` is symlinked into
`upstream/oai/openair2/E2AP/flexric/examples/xApp/c/e2e_ctrl`, and
`patches/flexric-add-e2e-ctrl.patch` adds `add_subdirectory(e2e_ctrl)` there.
After adding or renaming a `.c` file, list it in `CMakeLists.txt`.

## Run

```bash
cd ~/e2e-ts-5g
sudo ip netns exec e2e-ran env E2E_CSV=<file> XAPP_DURATION=<s> \
  upstream/oai/openair2/E2AP/flexric/build/examples/xApp/c/e2e_ctrl/e2e_ctrl
```

Stops with Ctrl+C or after `XAPP_DURATION` seconds. CSV path: `$E2E_CSV`, else
`e2e_ctrl_<date>_<time>.csv` in the current folder (so always set it). `sudo` drops the
variables, so give them after `env` inside the namespace command as shown.

## CSV columns

| Column | Source | Meaning |
|---|---|---|
| `t_unix`, `t_rel_s` | clock | end of the 1 s window; seconds since start |
| `du`, `nb_id`, `nr_cell_id` | E2 node, F1 Setup | which DU / cell |
| `rnti`, `cu_ue_id` | MAC/RLC, KPM | the DU's and the CU's UE identity |
| `dl_mbps`, `ul_mbps` | RLC | change of `txpdu_bytes` / `rxpdu_bytes` over DU time, sum over all DRBs of the UE |
| `dl_mcs`, `ul_mcs`, `dl_bler`, `ul_bler`, `pusch_snr`, `pucch_snr` | MAC | mean of the ~100 reports in the window |
| `kpm_dl_thp_kbps`, `kpm_ul_thp_kbps`, `kpm_prb_dl`, `kpm_prb_ul` | KPM | last report in the window (UL throughput is known wrong, don't use) |
| `cell_prb_dl`, `cell_prb_ul` | KPM | sum of the UEs' PRB values on that DU |
| `n_mac`, `n_rlc`, `n_kpm`, `rlc_resets` | - | reports in the window; RLC counter resets |
| `rlc_delay_dl_us` | DU KPM | `DRB.RlcSduDelayDl`: mean time a DL packet waits in the RLC buffer (DRB 1) |
| `amf_ue_ngap_id` | CU KPM | the core's (AMF's) ID of this UE |
| `cu_pdcp_dl_mbit`, `cu_pdcp_ul_mbit` | CU KPM | `DRB.PdcpSduVolumeDL/UL`, whole Mbit per 1 s report, DRB 1 only (OAI) |
| `n_kpm_cu` | - | CU KPM reports in the window |
| `dl_hol_us_mean`, `dl_hol_us_max` | RLC | head-of-line delay (`txsdu_wt_us`, largest value over the DRBs): how long the oldest queued DL packet has waited; mean / max of ~100 samples |
| `dl_buf_bytes_mean`, `dl_buf_bytes_max` | RLC | queued DL bytes (`txbuf_occ_bytes`, sum over the DRBs) |
| `srv_pci`, `srv_rsrp_dbm`, `srv_age_ms` | CU RC REPORT | serving cell of the last MeasurementReport: cell ID, RSRP, age of the report |
| `nb_pci`, `nb_rsrp_dbm`, `nb_age_ms`, `n_nb` | CU RC REPORT | the same for the strongest neighbour; number of neighbours in the report |
| `n_meas_cu` | - | MeasurementReports in the window |
| `ul_buf_bytes_mean`, `ul_buf_bytes_max` | MAC | UL data that waits in the UE (estimate of the DU) |
| `phr_db` | MAC | power headroom of the UE (dB), mean |
| `dl_prb_n`, `ul_prb_n` | MAC | PRBs of first transmissions in the window |
| `dl_retx_pct`, `ul_retx_pct` | MAC | share of the PRBs used for retransmissions (%) |
| `dl_harq_err`, `ul_harq_err` | MAC | blocks lost after all HARQ rounds |

Note on `rlc_delay_dl_us`: OAI resets the RLC delay average every time RLC stats are read
(`read_rlc_sm` -> `active_avg_to_tx` -> `time_average_reset`). With the RLC subscription at 10 ms
it only covers the last <=10 ms and is mostly 0. Use `dl_hol_us_*` instead.

## State CSV (phase 2)

Path: `$E2E_STATE_CSV`, else the main CSV path with `_state` before `.csv`.
One row per CU UE ID per second. Medians use the last `MED_WINDOWS` (5) windows.

| Column | Meaning |
|---|---|
| `t_unix`, `t_rel_s` | end of the 1 s window; seconds since start |
| `cu_ue_id`, `du`, `rnti` | the UE, its serving DU and its RNTI on that DU |
| `active` | 1 = RLC DL + UL >= `ACTIVE_MBPS`; 0 after `IDLE_WINDOWS` windows below |
| `ho_count`, `s_on_du` | serving-DU changes seen; seconds on the current DU |
| `dl_mbps_med`, `ul_mbps_med`, `kpm_dl_kbps_med` | UE traffic medians (kept after a handover) |
| `dl_mcs_med`, `ul_mcs_med`, `dl_bler_med`, `ul_bler_med`, `n_radio` | radio medians on the serving DU, only from windows with traffic; cleared after a handover; `n_radio` = windows used |
| `srv_prb_dl_med`, `srv_prb_ul_med`, `srv_n_ue` | serving cell: PRB use medians, UEs on the DU |
| `alt_du`, `alt_prb_ul_med`, `alt_n_ue` | other DU with the lowest UL PRB median |

How the view finds the serving DU: a DU entry is mapped to a UE by the CU UE ID in its
DU KPM report (needs `oai-kpm-du-rnti.patch`). After a handover the new RNTI is mapped
when its first KPM report arrives (up to 1 s). If two DU entries report the same CU UE
ID in one window, the entry with the newest report wins.

## Commands (phase 3)

The controller creates a FIFO (named pipe): `$E2E_CMD`, else `/tmp/e2e_ctrl.cmd`
(mode 0666, removed at stop). One command per line:

```bash
echo 'ho 1 2' > /tmp/e2e_ctrl.cmd    # hand CU UE ID 1 over to DU2
echo 'show'   > /tmp/e2e_ctrl.cmd    # print the UE view on stderr
```

A handover request is refused (one `[act] ... REFUSED: <reason>` line) when: the CU has
no RC handover control; the target DU is unknown; the UE is not known or did not report
in the last window; the UE is already on the target DU; a request for the UE is pending;
the last request is less than `HO_COOLDOWN_S` (5 s) old; there is no CU KPM report for
the UE yet. Otherwise the controller sends the CONTROL **without holding the UE table
lock** (FlexRIC waits for the CU's answer on the event loop that also delivers the
reports) and prints the answer time. The request is "confirmed" when the UE view shows
the target DU, or "NOT confirmed" after `HO_CONFIRM_S` (10 s).

`tools/ho-ctrl.sh <CU UE ID>` writes the command for "the other DU" and waits until the
UE is in-sync there. `HO_TOOL=tools/ho-ctrl.sh tools/hub-ho-test.sh --no-start` runs the
hub handover test through the controller instead of `xapp_rc_handover`.

## Decide (phase 4)

Rule 1, coverage (S1, S2): MOVE to the neighbour DU when the neighbour is at least
`E2E_COV_MARGIN_DB` stronger than the serving cell in `E2E_COV_REPORTS` new measurement reports
in a row (new = `nb_t_us` changed), each younger than `E2E_COV_MAX_AGE_S`. A report below the
margin, a report that is too old, or a change of the serving DU starts the count again. The
stability check can still block the MOVE (`blocked_by` in the decision log): handover pending,
hold after a serving-DU change, or target blocked after a NOT confirmed handover.

Rule 2, degradation (S4): the UL of the serving DU is bad while its DL is fine (for example an
interferer near the DU receiver; A3 does not see it, because A3 compares DL RSRP only). MOVE when
the UE's UL SNR median (PUSCH SNR, only windows with traffic, cleared after a serving-DU change) is
below `E2E_DEG_UL_SNR_DB` in `E2E_DEG_WINDOWS` windows in a row, and the neighbour DU from a report
younger than `E2E_COV_MAX_AGE_S` is at most `E2E_DEG_MAX_GAP_DB` weaker (DL RSRP). The rule uses
the UL SNR, not the UL BLER: link adaptation keeps the UL BLER at about 0.1 until the link breaks.
Start values from the S4 pre-measurement (`tools/ul-noise-test.sh`, 4 Dec): UL SNR 8.4 dB still
carried 5 Mbit/s; 5 dB more noise at the DU receiver broke the link. After a degradation move the
degraded DU is blocked as a target for `E2E_DEG_BLOCK_S`, also for the coverage rule. Without the
block the coverage rule moves the UE back at once: the degraded DU is still the stronger cell.
Keep `E2E_DEG_MAX_GAP_DB` below the CU fallback margin (`A3_MARGIN`, 8 dB), else the CU moves the
UE back by itself.

Rule 3, load (S3): the UE is not served although its radio is good. The UL buffer median is at least
`E2E_LOAD_BUF_KB` and the UL PRB use of the serving cell at least `E2E_LOAD_SRV_PRB`, in
`E2E_LOAD_WINDOWS` windows in a row, and the neighbour cell has room (`E2E_LOAD_TGT_PRB`,
`E2E_LOAD_MAX_GAP_DB`). By default the rule only writes this into the decision log. With
`E2E_LOAD_MOVES=1` it moves the UE, checks the UL total after `E2E_LOAD_VERIFY_S`, and undoes the
move if the total fell. It is off by default because both cells use the same channel: in the pilot of
5 Dec the move cut the UL total from 15.4 to 2.7 Mbit/s (`config.h`, `LOAD_MOVES`).

Order: coverage first (losing the cell is the worst case), then degradation, then load. A rule
runs only if the rule before it does not act.

Switch: `E2E_DECIDE=1` (put it after `env` in the run command). Without it the controller does
the same as in phase 3 and writes no decision log.

Every 1 s window, for every UE that reported in the window (`loop/tick.c`):
1. under the lock, after the pending handovers are checked: use the act/ outcome of the UE's last
   handover request (a NOT confirmed handover blocks its target DU), copy the snapshot, run the
   policy, and on a MOVE run the stability check;
2. after the lock and after the FIFO commands: `act_request()` for each allowed MOVE (the same
   checks as a manual command), then one decision log row per UE.

Settings (start values in `config.h`; the decision log header shows the values used; a value that
is not valid stops the controller at start):

| Variable | Start value | Meaning |
|---|---|---|
| `E2E_COV_MARGIN_DB` | 3 | coverage: neighbour at least this much stronger than the serving cell (dB) |
| `E2E_COV_MAX_AGE_S` | 2 | coverage: use only measurement reports younger than this (s) |
| `E2E_COV_REPORTS` | 2 | coverage: condition true in this many new reports in a row (new = `nb_t_us` changed) |
| `E2E_HOLD_S` | 10 | no move until the UE is this long on its serving DU (after any serving-DU change) |
| `E2E_FAIL_BLOCK_S` | 30 | a target DU is blocked this long after a NOT confirmed handover of the UE |
| `E2E_DEG_UL_SNR_DB` | 10 | degradation: UL SNR median below this (dB) |
| `E2E_DEG_WINDOWS` | 2 | degradation: condition true in this many windows in a row |
| `E2E_DEG_MAX_GAP_DB` | 6 | degradation: target at most this much weaker than the serving cell (DL RSRP, dB) |
| `E2E_DEG_BLOCK_S` | 300 | after a degradation move: no move back to the degraded DU for this long (s); long, because the controller cannot see when the UL of that DU is good again |
| `E2E_LOAD` | 1 | load rule on (1) or off (0, mode `decide-base` of `tools/scenario.sh`) |
| `E2E_LOAD_MOVES` | 0 | load: 1 = the rule moves the UE (mode `mlb`), 0 = it only reports |
| `E2E_LOAD_BUF_KB` | 50 | load: UE not served = UL buffer median at least this (kB) |
| `E2E_LOAD_WINDOWS` | 3 | load: condition true in this many windows in a row |
| `E2E_LOAD_SRV_PRB` | 70 | load: UL PRB use of the serving cell at least this (%) |
| `E2E_LOAD_TGT_PRB` | 50 | load: UL PRB use of the target cell at most this (%) |
| `E2E_LOAD_MAX_GAP_DB` | 4 | load: target at most this much weaker (DL RSRP, dB) |
| `E2E_LOAD_VERIFY_S` | 6 | load: check of the move after this time (s) |
| `E2E_LOAD_VERIFY_DROP` | 0.1 | load: undo if the UL total of all cells fell by more than this share |
| `E2E_LOAD_BLOCK_S` | 300 | load: no load move of this UE for this long after an undo (s) |

`E2E_RAW_DIR` (default: not set = off) names a folder for the raw MAC and RLC reports, one row per
report (`mac_raw.csv`, `rlc_raw.csv`; columns: `Joint/exp/DATA.md`, section 2.1).

Report rate: the CU configures one periodical report per measurement object (2 in the lab), every
1024 ms; both arrive in the same window. Measured on 3 Dec: 1.90–2.00 reports/s per UE. The 1 s
tick sees at most one new `nb_t_us` per window, so "new reports in a row" counts report periods.

Decision log: `$E2E_DECIDE_CSV`, else the main CSV path with `_decide` before `.csv`. Lines that
start with `#` (policy, settings, reference report rate) come before the column names; read it
with `pandas.read_csv(path, comment="#")`.

| Column | Meaning |
|---|---|
| `t_unix`, `t_rel_s`, `cu_ue_id`, `du`, `s_on_du`, `active` | window, UE, serving DU, windows on it, activity |
| `srv_rsrp_dbm`, `srv_age_ms`, `nb_du`, `nb_rsrp_dbm`, `nb_age_ms`, `n_reports` | latest report: serving RSRP, strongest neighbour that is a known DU, ages, reports since start |
| `dl_mcs_med`, `dl_bler_med`, `dl_mbps_med`, `ul_mbps_med`, `ul_mcs_med`, `ul_snr_med` | UE medians (state CSV; UL SNR = PUSCH SNR) |
| `srv_prb_dl_med` … `nb_prb_ul_med` | PRB use medians of the serving and the neighbour cell |
| `ho_pending` | a handover request of the UE waits for its confirmation |
| `policy`, `target_du`, `cause`, `rule`, `reason` | what the policy said |
| `blocked_by` | stability reason when a MOVE was blocked |
| `action`, `sent` | final action; 1 if the handover CONTROL was sent |
| `ho_state` | outcome of the UE's last handover request: none, pending, confirmed, not_confirmed |
| `ul_buf_kb_med`, `phr_db_med`, `dl_retx_pct_med`, `ul_retx_pct_med`, `dl_hol_ms_med`, `dl_buf_kb_med`, `rlc_delay_ms_med` | load signals of the UE, medians |
| `srv_dl_mbps`, `srv_ul_mbps`, `srv_ul_buf_kb_max`, `srv_ul_retx_pct_max`, `srv_dl_hol_ms_max` | serving cell: total rates, worst UE |
| `nb_dl_mbps`, `nb_ul_mbps`, `nb_ul_buf_kb_max`, `nb_ul_retx_pct_max`, `nb_dl_hol_ms_max` | the same for the neighbour cell |

Unit tests (no FlexRIC, no lab):

```bash
cd ~/e2e-ts-5g
cmake -S Controller/xapp/e2e_ctrl/test -B build/e2e_ctrl_test
cmake --build build/e2e_ctrl_test
ctest --test-dir build/e2e_ctrl_test --output-on-failure
```

