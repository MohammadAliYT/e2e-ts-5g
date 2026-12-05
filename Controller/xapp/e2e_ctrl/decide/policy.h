/* decide/policy.h - the policy: snapshot in, decision out.
 *
 * Pure function: no E2, no lock, no clock (time comes in the snapshot), no global state.
 * Each UE has its own policy_mem_t, which the caller keeps between windows.
 * Now: rules. Rule 1 = coverage (S1, S2): move to the neighbour DU when the neighbour is at least
 * cov_margin_db stronger than the serving cell in cov_reports new measurement reports in a row, each
 * younger than cov_max_age_s.
 * Rule 2 = degradation (S4): move when the UL SNR median of the UE on its serving DU is below deg_ul_snr_db
 * in deg_windows windows in a row and the neighbour DU is at most deg_max_gap_db weaker (DL RSRP, from a
 * report younger than cov_max_age_s). After this move the degraded DU is blocked as a target for
 * deg_block_s, also for the coverage rule: without the block the coverage rule moves the UE back at once,
 * because the degraded DU is still the stronger cell (its DL is fine).
 * Rule 3 = load (S3): move a UE that its cell does not serve (UL buffer median >= load_buf_kb in load_windows
 * windows, UL radio fine, serving cell UL PRB >= load_srv_prb) to a neighbour that has room (UL PRB <=
 * load_tgt_prb, no UE there with a full UL buffer) and is at most load_max_gap_db weaker. Then check the
 * result (SON verification with undo): after load_verify_s on the new DU, move the UE back if it is still not
 * served or if the UL total of all cells fell by more than load_verify_drop, and block load moves of this UE
 * for load_block_s. Reason: on co-channel cells the interference after the move cannot be predicted from
 * RSRP (UL pre-test 4 Dec: a load move cost up to 13 Mbit/s), only measured. While the UE stays on the new
 * DU, the coverage rule needs the gap of the load move more before it moves the UE back (a cell individual
 * offset); when the UE is idle, this offset ends.
 * load_moves false (default): the rule only reports the load problem and stays (S3 pilot 5 Dec, config.h).
 * Order: coverage first (losing the cell is the worst case), then degradation, then load.
 * The stability check (decide/stability.h) can still block the move.
 * Later a score-based policy can replace the rules behind the same interface (D12).
 */
#ifndef E2E_CTRL_POLICY_H
#define E2E_CTRL_POLICY_H

#include <stdint.h>

#include "decide/decide_cfg.h"
#include "decide/snapshot.h"

typedef enum { DEC_STAY = 0, DEC_MOVE } dec_action_e;
typedef enum { CAUSE_NONE = 0, CAUSE_COVERAGE, CAUSE_DEGRADATION, CAUSE_LOAD, CAUSE_LOAD_UNDO } dec_cause_e;

typedef struct {
  dec_action_e action;
  int target_di;      /* MOVE: target DU index (0 = DU1); STAY: -1 */
  dec_cause_e cause;
  char const* rule;   /* the rule that decided, "none" if no rule applied */
  char reason[96];    /* short text for the decision log (no commas) */
} decision_t;

/* Per-UE memory of the rules. The coverage rule (S1, S2) counts new reports in a row:
 * a report is new when nb_t_us changed since the last window (audit item 6). */
typedef struct {
  int64_t last_nb_t_us; /* nb_t_us of the last report counted */
  unsigned n_in_row;    /* new reports in a row with the condition true */
  int cand_di;          /* the target DU of that count, -1 = none */
  int last_serving_di;  /* serving DU in the last window: a change starts a new count */
  /* degradation rule (S4): windows in a row with the condition true, on deg_serving_di */
  unsigned deg_n;
  int deg_serving_di;
  /* the DU left by the last degradation move, blocked as a target until deg_block_until_us (-1 = none) */
  int deg_block_di;
  int64_t deg_block_until_us;
  /* load rule (S3): windows in a row with the condition true, for cand DU load_cand_di */
  unsigned load_n;
  int load_cand_di;
  /* the last load move: from DU, to DU (-1 = none), its RSRP gap, the UL total of all cells before it,
   * time of the decision, arrived on the new DU, result checked and kept */
  int load_from_di, load_to_di;
  double load_gap_db;
  double load_total_before;
  int64_t load_t_us;
  bool load_arrived, load_verified;
  bool load_undo;              /* the check failed: move back (repeated until the UE is back) */
  int64_t load_block_until_us; /* no load move of this UE before this time (after an undo) */
} policy_mem_t;

void policy_mem_init(policy_mem_t* m);

/* Name for the decision log header */
char const* policy_name(void);

decision_t policy_decide(decide_cfg_t const* cfg, ue_snap_t const* s, policy_mem_t* mem);

char const* dec_action_str(dec_action_e a);
char const* dec_cause_str(dec_cause_e c);

#endif
