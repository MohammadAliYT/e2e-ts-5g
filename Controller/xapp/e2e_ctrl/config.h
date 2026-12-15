/* config.h - every fixed setting of the controller in one place.
 *
 * Change values here, not in the modules. Later phases replace some of these
 * with a config file (phase 9).
 */
#ifndef E2E_CTRL_CONFIG_H
#define E2E_CTRL_CONFIG_H

#if !defined(E2AP_V2) && !defined(E2AP_V3)
#error "e2e_ctrl needs E2AP v2 or v3 (E2 Node Component Config carries the F1 Setup Request)"
#endif

/* RAN function IDs (service models):
 * src/sm/mac_sm/mac_sm_id.h, rlc_sm/rlc_sm_id.h, kpm_sm/kpm_sm_v02.03/kpm_sm_id.h */
enum { RF_MAC = 142, RF_RLC = 143, RF_KPM = 2, RF_RC = 3 };

/* NEVER subscribe these on the CU: GTP (148) crashed the CU on 19 Nov (read_gtp_sm asserts one
 * QoS flow per PDU session, the lab has 2 DRBs); PDCP (144) not checked for the same problem.
 * e2/subscribe_cu.c refuses them. */
enum { RF_PDCP = 144, RF_GTP = 148 };

/* Report periods. MAC/RLC accept only "1_ms", "2_ms", "5_ms", "10_ms" (mac_sm_ric.c, rlc_sm_ric.c) */
#define MAC_INTERVAL "10_ms"
#define RLC_INTERVAL "10_ms"
#define KPM_PERIOD_MS 1000u

/* Lab S-NSSAI (slice): SST 1, SD 0x010203 (same filter as the patched xapp_kpm_moni) */
#define SNSSAI_SST 1
#define SNSSAI_SD_INIT {0x01, 0x02, 0x03}

/* RLC: OAI reports DRB rb_id 1..5. The lab has 2 DRBs per PDU session, and which one carries the DL or UL
 * data is not fixed (it changed after a re-establishment, 23 Nov), so collect/rlc.c sums all DRBs. */
enum { MAX_RB = 6 };

/* Start-up guard: wait until the RIC lists this many DUs (from $E2E_DUS, else DUS_DEFAULT) and a CU,
 * at most NODES_WAIT_S seconds; else stop. The node list is read only once, so a controller started
 * before every E2 setup would run without the missing nodes (20 Nov 20:09: no DU2). */
#define DUS_ENV "E2E_DUS"
enum { DUS_DEFAULT = 2, NODES_WAIT_S = 30 };

/* Table sizes */
enum { MAX_DU = 4, MAX_UE = 32 };

/* Drop a (DU, RNTI) entry after this long without any report */
#define UE_TIMEOUT_US (5 * 1000000LL)

/* CSV output: path from this environment variable, else e2e_ctrl_<date>_<time>.csv */
#define CSV_PATH_ENV "E2E_CSV"

/* Raw MAC and RLC reports (each 10 ms) into this folder; not set = off (output/raw_csv.h) */
#define RAW_DIR_ENV "E2E_RAW_DIR"

/* ---- phase 2: state ---- */
/* Medians use the last MED_WINDOWS windows (1 s each) */
#define MED_WINDOWS 5
/* A UE has traffic in a window when RLC DL + UL >= ACTIVE_MBPS (Mbit/s).
 * 0.1 Mbit/s: a ping every second (~0.001 Mbit/s) is idle; iperf3 at 1 Mbit/s is active. */
#define ACTIVE_MBPS 0.1
/* An active UE becomes idle after IDLE_WINDOWS windows in a row without traffic */
#define IDLE_WINDOWS 3
/* State CSV: path from this environment variable, else the main CSV path with "_state" */
#define STATE_CSV_PATH_ENV "E2E_STATE_CSV"

/* ---- phase 3: act on command ---- */
/* Command FIFO: path from this environment variable, else CMD_FIFO_DEFAULT */
#define CMD_FIFO_ENV "E2E_CMD"
#define CMD_FIFO_DEFAULT "/tmp/e2e_ctrl.cmd"
/* No new handover request for a UE until this long after the last one (no ping-pong) */
#define HO_COOLDOWN_S 5
/* A handover is "NOT confirmed" when the UE view does not show the target DU after this long */
#define HO_CONFIRM_S 10

/* ---- phase 1b: RRC measurements (RC REPORT style 1 = a copy of every UE MeasurementReport) ---- */
/* E2SM-RC REPORT style 1 "Message Copy"; RAN parameters 3 "RRC Message" and 4 "UE ID" (rc_data_ie.h).
 * The CU adds the UE ID only with Controller/patches/oai-cu-rc-msg-copy-ueid.patch. */
enum { RC_REPORT_STYLE_MSG_COPY = 1 };
/* UL-DCCH message ID of a MeasurementReport: the CU compares c1->present (rrc_gNB.c:2391), i.e.
 * NR_UL_DCCH_MessageType__c1_PR_measurementReport (checked by a static assert in collect/meas_report_dec.c) */
enum { RRC_MSG_ID_MEAS_REPORT = 1 };
/* Event Trigger Condition ID of that trigger (any value; the CU sends it back in the indication header) */
enum { RC_MEAS_COND_ID = 1 };
/* Neighbours kept per UE, strongest first; the CSV shows the strongest */
enum { MAX_NB = 4 };
/* RSRP-Range index n -> dBm: -157 + n <= RSRP < -156 + n, so dBm = n - 157 is the lower edge of the
 * 1 dB bin = the UE's value (oai-ue-rrc-rsrp-report.patch: index = RSRP + 157).
 * The CU's nrRRC_stats.log prints n - 156 (upper edge), i.e. 1 dB more. */
#define RSRP_INDEX_TO_DBM 157

/* ---- phase 4: decide (decide/) ---- */
/* Switch: the controller decides only with E2E_DECIDE=1. Without it, it does the same as in phase 3. */
#define DECIDE_ENV "E2E_DECIDE"
/* Decision log: path from this environment variable, else the main CSV path with "_decide" */
#define DECIDE_CSV_PATH_ENV "E2E_DECIDE_CSV"
/* Start values (Ali, 3 Dec). Each one can be changed with its environment variable; the decision log
 * header shows the values used. Limits: decide/decide_cfg.c. */
#define COV_MARGIN_DB_ENV "E2E_COV_MARGIN_DB" /* coverage: neighbour at least this much stronger (dB) */
#define COV_MARGIN_DB_DEFAULT 3.0
#define COV_MAX_AGE_S_ENV "E2E_COV_MAX_AGE_S" /* coverage: use only reports younger than this (s) */
#define COV_MAX_AGE_S_DEFAULT 2.0
#define COV_REPORTS_ENV "E2E_COV_REPORTS"     /* coverage: condition true in this many new reports in a row */
#define COV_REPORTS_DEFAULT 2
#define HOLD_S_ENV "E2E_HOLD_S"               /* no move until the UE is this long on its serving DU (s) */
#define HOLD_S_DEFAULT 10.0
#define FAIL_BLOCK_S_ENV "E2E_FAIL_BLOCK_S"   /* a target DU is blocked this long after a NOT confirmed handover (s) */
#define FAIL_BLOCK_S_DEFAULT 30.0
/* Degradation rule (S4). Start values from the S4 pre-measurement (tools/ul-noise-test.sh, 4 Dec): UL SNR
 * 8.4 dB still carried 5 Mbit/s, 5 dB more noise at the DU receiver broke the link. */
#define DEG_UL_SNR_DB_ENV "E2E_DEG_UL_SNR_DB"   /* degradation: UL SNR median below this (dB) */
#define DEG_UL_SNR_DB_DEFAULT 10.0
#define DEG_WINDOWS_ENV "E2E_DEG_WINDOWS"       /* degradation: condition true in this many windows in a row */
#define DEG_WINDOWS_DEFAULT 2
/* degradation: the target may be at most this much weaker (DL RSRP, dB). Keep it below the CU fallback
 * margin (A3_MARGIN, 8 dB, oai-cu-a3-report-only.patch), else the CU moves the UE back at once. */
#define DEG_MAX_GAP_DB_ENV "E2E_DEG_MAX_GAP_DB"
#define DEG_MAX_GAP_DB_DEFAULT 6.0
/* degradation: after a degradation move, no move back to that DU for this long (s). Long, because the
 * controller cannot see when the UL of the left DU is good again (no UE of ours on it); a coverage
 * emergency is still handled by the CU fallback. */
#define DEG_BLOCK_S_ENV "E2E_DEG_BLOCK_S"
#define DEG_BLOCK_S_DEFAULT 300.0
/* Load rule (S3). Start values from the calibration run cal3 (5 Dec, results/scenario/cal3-decide-base-*): one
 * cell served 14 + 14 Mbit/s UL at 85 % UL PRB with UL buffer medians <= about 30 kB; a UE that is not served
 * (S5 pilot, UL SNR < 10 dB) had 61-300 kB. Sources of the method: SON verification with undo (Nokia Bell Labs,
 * IFIP CNSM 2016) and a target load check (Alhabo and Zhang, IEEE Access 2018). */
#define LOAD_ENV "E2E_LOAD"                     /* 1 = load rule on (default), 0 = off (mode decide-base) */
#define LOAD_DEFAULT 1
/* 1 = the load rule moves (try, check, undo); 0 = it only reports the load problem (default). S3 pilot 5 Dec
 * (results/scenario/s3-decide-20261205-113627): the move to the co-channel cell cut the UL total from 15.4 to
 * 2.7 Mbit/s (both UEs MCS 0-2), the check found it and undid the move, but the return handover failed (no RAR
 * from the full cell) and UE2 was lost. With the UL pre-test of 4 Dec (A - B up to -13 Mbit/s): no load moves
 * to a co-channel cell. Mode mlb of tools/scenario.sh sets 1 to show this. */
#define LOAD_MOVES_ENV "E2E_LOAD_MOVES"
#define LOAD_MOVES_DEFAULT 0
#define LOAD_BUF_KB_ENV "E2E_LOAD_BUF_KB"       /* UE not served: UL buffer median at least this (kB) */
#define LOAD_BUF_KB_DEFAULT 50.0
#define LOAD_WINDOWS_ENV "E2E_LOAD_WINDOWS"     /* condition true in this many windows in a row */
#define LOAD_WINDOWS_DEFAULT 3
#define LOAD_SRV_PRB_ENV "E2E_LOAD_SRV_PRB"     /* serving cell UL PRB median at least this (%): a load problem */
#define LOAD_SRV_PRB_DEFAULT 70.0
#define LOAD_TGT_PRB_ENV "E2E_LOAD_TGT_PRB"     /* target cell UL PRB median at most this (%) */
#define LOAD_TGT_PRB_DEFAULT 50.0
/* target at most this much weaker (DL RSRP, dB). After the move the coverage rule needs this gap more before
 * it moves the UE back (a cell individual offset); keep gap + COV margin below the CU fallback margin (8 dB). */
#define LOAD_MAX_GAP_DB_ENV "E2E_LOAD_MAX_GAP_DB"
#define LOAD_MAX_GAP_DB_DEFAULT 4.0
/* check after the move: windows on the new DU (> MED_WINDOWS, so the medians hold only windows after the move) */
#define LOAD_VERIFY_S_ENV "E2E_LOAD_VERIFY_S"
#define LOAD_VERIFY_S_DEFAULT 6.0
#define LOAD_VERIFY_DROP_ENV "E2E_LOAD_VERIFY_DROP" /* undo if the UL total of all cells fell by more than this share */
#define LOAD_VERIFY_DROP_DEFAULT 0.1
#define LOAD_BLOCK_S_ENV "E2E_LOAD_BLOCK_S"     /* after an undo: no load move of this UE for this long (s) */
#define LOAD_BLOCK_S_DEFAULT 300.0
/* MeasurementReport rate per UE, measured on 3 Dec (written into the decision log header).
 * The CU configures one periodical measId per measObject (MESSAGES/asn1_msg.c:1254), report interval
 * 1024 ms (rrc_gNB.c:753): 2 reports per period that arrive in the same 1 s window. The 1 s tick sees at most
 * one change of nb_t_us per window, so "new report" counts periods (about 1 per s), not the 2 reports. */
#define MEAS_RATE_REF "1.90-2.00 reports/s per UE in pairs every 1.024 s (3 Dec: 9 runs; windows with 2 reports 92-96 %, with 0 3-5 %)"

#endif
