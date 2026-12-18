# Data dictionary of a joint run

One run of `Joint/exp/joint-run.sh` = one folder `results/joint/<timeline>-<mode>-<time>/`. This file lists each saved value.

Rules:

- All times are epoch seconds of the same host clock. Thus the files can be joined by time.
- An empty value means "not known". It never means 0.
- `events.csv` and `labels.csv` hold the true cause. They are labels for machine learning. A controller or a model must not read them as an input.
- Names: UE1 is `cam` in the core files and `1` in the radio files. UE2 is `rob` and `2`. PSA-A is `a`, PSA-B is `b`. The probe is `prb`.

Abbreviations: AM = acknowledged mode, BLER = block error rate, BSR = buffer status report, CQI = channel quality indicator, CSI = channel state information, CU = central unit, DL = downlink, DN = data network, DU = distributed unit, GTP-U = GPRS tunnelling protocol, user plane, HARQ = hybrid automatic repeat request, MAC = medium access control, MCS = modulation and coding scheme, N6 = link between a PSA and the DN, N9 = link between two UPFs, PDCP = packet data convergence protocol, PDU = protocol data unit, PRB = physical resource block, PSA = PDU session anchor, PUCCH and PUSCH = physical UL control and shared channel, RLC = radio link control, RSRP = reference signal received power, rt = real-time factor of the RFsim hub, SDU = service data unit, SNR = signal-to-noise ratio, TI = traffic influence, TM = transparent mode, UE = user equipment, UL = uplink, UM = unacknowledged mode, UPF = user plane function, xApp = application on the RAN controller platform.

## 1. Events (true cause)

`events.csv`, one row per event:

| Column | Unit | Meaning |
|---|---|---|
| `t_plan` | s | time in the timeline |
| `t_real` | epoch s | time at which the runner started the event |
| `side` | | `ran` or `core` |
| `type`, `target`, `value` | | `loss` (path loss, dB), `noise` (dBFS), `n9` (N9 delay of PSA `a` or `b`, ms; `cut` = no user packets and no echo on this N9 link), `rate` (Mbit/s or off), `fault` (on, off), `cam-load` (Mbit/s or off) |
| `result` | | `ok` or `FAILED`. A failed event makes the run invalid |

`labels.csv`, one row for each value of each event type: `side`, `type`, `target`, `value`, `normal` (yes = the value at the start of the run), `t_start`, `t_end` (epoch s), `s_start`, `s_end` (s since the timeline start). Made after the run from `events.csv`.

## 2. Radio (xApp), in all modes

`ran.csv`, each second, one row per UE and DU. Columns from `Controller/xapp/e2e_ctrl/output/csv_row.c`:

| Column | Unit | Meaning | Empty if |
|---|---|---|---|
| `t_unix`, `t_rel_s` | s | end of the window; seconds since the xApp start | |
| `cu_ue_id`, `du`, `rnti` | | UE number at the CU, serving DU, radio identity | the CU ID is not known yet |
| `srv_rsrp_dbm`, `srv_age_ms` | dBm, ms | signal of the serving cell, age of the report | no report yet |
| `nb_rsrp_dbm`, `nb_age_ms` | dBm, ms | signal of the neighbour cell, age of the report | no neighbour reported |
| `pusch_snr`, `pucch_snr` | dB | UL signal quality, data and control | no report in the window |
| `dl_mcs`, `ul_mcs` | 0 to 28 | modulation and coding: higher = more bits per PRB | as above |
| `dl_bler`, `ul_bler` | 0 to 1 | share of blocks with errors | as above |
| `dl_retx_pct`, `ul_retx_pct` | % | share of repeated transmissions | no transmission |
| `dl_mbps`, `ul_mbps` | Mbit/s | rate of the UE at the MAC layer | |
| `dl_prb_n`, `ul_prb_n` | PRB | PRBs used by the UE in the window | as above |
| `cell_prb_dl`, `cell_prb_ul` | % | PRB use of the cell | no cell report |
| `ul_buf_bytes_*`, `dl_buf_bytes_*` | byte | data that waits, mean and largest value (UL: estimate of the DU from the BSR) | as above |
| `dl_hol_us_*`, `rlc_delay_dl_us` | µs | waiting time in the DL queue | as above |
| `phr_db` | dB | power headroom: power that the UE has left | as above |
| `dl_harq_err`, `ul_harq_err` | count | blocks lost after all repetitions | as above |

`ran_state.csv`, each second, one row per UE: medians of the same values and `ho_count` (handovers), `s_on_du` (s on the serving DU). `ran_decide.csv`: only in the modes `ran`, `both` and all joint modes (`joint`, `joint-new`, `joint-ml`, `joint-new-a2`, `joint-ml-a2`); input, rule, action and reason of each handover decision. In the joint modes the joint controller writes it (`Joint/ctrl/handover.py`): fewer input columns, and `t_ctrl` = time of the decision. `blocked_by` then also shows the order of the moves. `xapp.log`: commands and confirmations (`[act]` lines). Since 13 Dec 19:50, joint modes: `ran_decide.csv` also has `noise_du1`, `noise_du2` (dB), the uplink noise of each DU (`PRACH I0` of `nrL1_stats.log`, `Joint/ctrl/noise.py`; the folder keeps the last state of this file as `du1-nrL1_stats.log` and `du2-nrL1_stats.log`); empty = no value younger than 5 s.

### 2.1 Radio, each report (10 ms), only with `RAW_LOG=1`

The xApp writes each MAC and RLC report as it arrives (`E2E_RAW_DIR`, `Controller/xapp/e2e_ctrl/output/raw_csv.c`). Each DU sends one report each 10 ms (`MAC_INTERVAL`, `RLC_INTERVAL` in `config.h`). A report has one row per UE (MAC) or per radio bearer (RLC). A DU without a UE sends no rows. Thus a long gap in `du_ts` of one DU means: no UE on this DU. Cost: lab test of 15 Dec, 3 runs with and 3 without (note phase 6, section 6.2): no change of rt, 0.5 s more CPU time of the xApp in 200 s, about 15 MB per run.

Names `aggr` = sum since the UE came to this DU. Take the difference of two rows for a value per interval. A new `rnti` or a lower value means a new start (handover, new link).

`mac_raw.csv`, values from OAI `openair2/E2AP/RAN_FUNCTION/CUSTOMIZED/ran_func_mac.c`:

| Column | Unit | Meaning |
|---|---|---|
| `t_us` | epoch µs | arrival time at the xApp (host clock) |
| `du`, `rnti` | | DU (1 or 2), radio identity of the UE. Join to the CU UE ID with `ran.csv` (`du`, `rnti`) |
| `du_ts` | epoch µs | time stamp of the DU. The same for all rows of one report |
| `frame`, `slot` | | frame of the MAC. `slot` is always 0 (OAI does not fill it) |
| `dl_aggr_tbs`, `ul_aggr_tbs` | byte, aggr | bytes sent (DL) and received (UL) at the MAC. UL counts only received blocks |
| `dl_aggr_bytes_sdus`, `ul_aggr_bytes_sdus` | byte, aggr | bytes of the data bearer (logical channel 3) |
| `dl_curr_tbs`, `ul_curr_tbs`, `dl_sched_rb`, `ul_sched_rb` | byte, PRB | size and PRBs of the last block. 0 if the last slot had no block of this direction |
| `dl_aggr_prb`, `ul_aggr_prb` | PRB, aggr | PRBs used |
| `dl_aggr_retx_prb`, `ul_aggr_retx_prb` | PRB, aggr | PRBs used for repeated blocks |
| `dl_aggr_sdus`, `ul_aggr_sdus` | count, aggr | MAC SDUs |
| `dl_mcs1`, `ul_mcs1` | 0 to 28 | MCS of the link adaptation |
| `dl_bler`, `ul_bler` | 0 to 1 | BLER estimate of the link adaptation (smoothed by OAI) |
| `pusch_snr`, `pucch_snr` | dB | UL SNR, mean of the power control. Changes only when a PUSCH or PUCCH arrives. A lost link keeps its last value |
| `wb_cqi` | 0 to 15 | wideband CQI of the last CSI report |
| `bsr` | byte | UL data that waits in the UE: estimate of the DU minus the bytes already scheduled. Unsigned: a value near 4 294 967 296 is a negative difference. Read it as 0 |
| `phr` | dB | power headroom of the UE |
| `dl_harq0` to `dl_harq3`, `ul_harq0` to `ul_harq3` | count, aggr | blocks sent in HARQ round 0 to 3 (round 0 = first transmission) |
| `dl_harq4`, `ul_harq4` | count, aggr | blocks lost after all rounds |

`rlc_raw.csv`, one row per radio bearer, values from FlexRIC `src/sm/rlc_sm/ie/rlc_data_ie.h`:

| Column | Unit | Meaning |
|---|---|---|
| `t_us`, `du`, `rnti`, `du_ts` | | as in `mac_raw.csv` |
| `rbid`, `mode` | | radio bearer ID; mode 0 = AM, 1 = UM, 2 = TM |
| `txpdu_pkts`, `txpdu_bytes` | count, byte, aggr | PDUs sent (DL) |
| `txpdu_retx_pkts`, `txpdu_retx_bytes` | count, byte, aggr | PDUs sent again (AM) |
| `txpdu_dd_pkts` | count, aggr | PDUs dropped before they were sent |
| `txbuf_occ_bytes` | byte | DL data in the RLC buffer now. `txbuf_occ_pkts` is not filled (FlexRIC TODO) |
| `txsdu_pkts`, `txsdu_bytes` | count, byte, aggr | SDUs into the RLC (DL) |
| `txsdu_wt_us` | µs | waiting time of the oldest DL SDU (head of line) |
| `rxpdu_pkts`, `rxpdu_bytes`, `rxpdu_dd_pkts` | count, byte, aggr | PDUs received (UL), and dropped |
| `rxbuf_occ_bytes` | byte | UL data in the RLC receive buffer now |
| `rxsdu_pkts`, `rxsdu_bytes`, `rxsdu_dd_pkts` | count, byte, aggr | SDUs delivered to the PDCP (UL), and dropped |

## 3. Core

| File | Columns | Unit | Period |
|---|---|---|---|
| `echo.csv` | `t`, `exit` (the PSA: `a` or `b`), `rtt_ms` | ms | 1 s. GTP-U echo from the I-UPF to each PSA: the delay of N9 without the radio. It does not see a queue on N6. Empty = no answer in 0.8 s |
| `queue.csv` | `t`, `exit`, `dir`, `qdisc`, `packets`, `drops`, `backlog_bytes`, `backlog_packets` | count, byte | 1 s. Queue of the N6 link. `ul` = to the DN, `dl` = from the DN. `packets` and `drops` count from the moment when the limit was set. `qdisc` = `none`: no limit, thus no queue, and the values are empty |
| `counters.csv` | `<ue>_<ul/dl>_<a/b>` | packets since the start | 1 s. Counted at the DN |
| `counters.csv` | `cam_psa_a/b`, `rob_psa_a/b` | packets since the start | 1 s. UL packets of UE1 and UE2 into each PSA, before the queue. Difference to the DN counter = loss behind the PSA |
| `decisions.csv` | see `Core/ctrl/decision_log.py`; in the joint modes also the last echo of each PSA and its reference (`Joint/ctrl/joint_ctrl.py`) | | 1 s, one row per UE, in all modes. In the modes `none` and `ran` the action is always `STAY` (policy `stay`), and the rule counts stay 0 |
| `ctrl-ti.log` | time, request, UE, answer | | per PSA change request |

### 3.1 ML advice, only in the modes `joint-ml` and `joint-ml-a2`

`ml_advice.csv`, one row per UE and second, written by the advisor (`ML/live/shadow.py --advice`) and read by the joint controller:

| Column | Unit | Meaning |
|---|---|---|
| `sec` | epoch s | second of the forecast |
| `ue` | | 1 or 2 |
| `alarm` | 0, 1 | 1 = warning: the UE is probably bad in the next 3 s |
| `cause` | | forecast of the cause: `none`, `radio`, `core`, `both` |
| `p_a` | 0 to 1 | output of the model for the warning |
| `t_done` | epoch s | time at which the forecast was ready. The controller does not use a row that came after its decision |

`ml/ml_shadow.csv`: the same with the threshold (`thr`), the shares of the 4 causes and the computing time. `ml/ml_features.csv`: all inputs of the model. `ml.log`: start and end of the advisor.

## 4. Traffic

| File | Content |
|---|---|
| `robot-irtt.json` | UE2: UL delay (`delay.send`), DL delay (`delay.receive`) in ns and `lost` of each packet, one packet each 10 ms |
| `probe-irtt.json` | the same for the probe, each 20 ms, always through PSA-A |
| `ue1-iperf.json`, `ue1-extra-*.json` | UE1: rate per second at the sender, loss and jitter at the end. Missing if UE1 lost its link |

## 5. Results of the evaluation

`moves.csv`, one row per handover or PSA change: `t`, `s` (s since the start), `ue`, `kind` (`cell` = handover, `exit` = PSA change), `target`, `rule`, `result` (`confirmed`, `not confirmed`, `refused`), `confirm_s`, `last_event` and `s_after_event` (time since the last event of any type, not always its cause).

`kpi.txt` and `results/joint/summary.csv`: definitions and limits in the header of `Joint/exp/joint_eval.py`. `ue1_link_lost` and `ue2_link_lost` count the lost radio links (RRC re-establishments; 1 also if the UE started none, but the DU removed it and `end_ueN=none`). `ue1_end` and `ue2_end` give the DU at the end, `none` = no link. `session_kept` = same IP address and no new session at the core. `why` = the failed checks. It can also have `J6 NOTE CU fault` in a valid run: the CU never completed a handover of this UE, and after that it got no measurement report from it. `J7 NOTE command lost`, also in a valid run: the CU sent a handover command, but the UE never processed it, so the UE lost its link.

## 6. Settings and health of the run

| File | Content |
|---|---|
| `settings.txt` | timeline, mode, git revision, load, start values, CU program (`CU_BIN`, `CU_SHA256`) and its limit for SRB1 (`SRB1_LIMIT_MS`, 0 = none), UE program (`UE_BIN`, `UE_SHA256`; `UE_FIX` 1 = with oai-ue-dl-type-order.patch), `t0`, `tend`, `RAW_LOG` (1 = section 2.1 files saved), `ML_MODEL` (model folder, only `joint-ml` and `joint-ml-a2`), `xapp_cpu_s` (CPU time of the xApp, s, from its start to the end of the timeline). Runs without these lines used the CU and the UE program of the lab |
| `controller-settings.txt` | all values that both controllers really used |
| `valid.txt` | one line per check. `FAIL` or `INVALID` in a line = the run does not count |
| `rt.txt` | rt each 10 s |
| `steps.txt` | output of each event command |
| `n4.pcap` | messages between the SMF and the UPFs |
| other `.log`, `.out` | logs of the UEs, DUs, CU, hub and core functions |

The radio values each 10 ms are saved only with `RAW_LOG=1` (section 2.1). Runs before 15 Dec 11:45 do not have them.
