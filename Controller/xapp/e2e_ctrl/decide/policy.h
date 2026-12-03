/* decide/policy.h - the policy: snapshot in, decision out.
 *
 * Pure function: no E2, no lock, no clock (time comes in the snapshot), no global state.
 * Each UE has its own policy_mem_t, which the caller keeps between windows.
 * Now: rules. Rule 1 = coverage (S1, S2): move to the neighbour DU when the neighbour is at least
 * cov_margin_db stronger than the serving cell in cov_reports new measurement reports in a row, each
 * younger than cov_max_age_s. The stability check (decide/stability.h) can still block the move.
 * Later a score-based policy can replace the rules behind the same interface (D12).
 */
#ifndef E2E_CTRL_POLICY_H
#define E2E_CTRL_POLICY_H

#include <stdint.h>

#include "decide/decide_cfg.h"
#include "decide/snapshot.h"

typedef enum { DEC_STAY = 0, DEC_MOVE } dec_action_e;
typedef enum { CAUSE_NONE = 0, CAUSE_COVERAGE } dec_cause_e;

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
} policy_mem_t;

void policy_mem_init(policy_mem_t* m);

/* Name for the decision log header */
char const* policy_name(void);

decision_t policy_decide(decide_cfg_t const* cfg, ue_snap_t const* s, policy_mem_t* mem);

char const* dec_action_str(dec_action_e a);
char const* dec_cause_str(dec_cause_e c);

#endif
