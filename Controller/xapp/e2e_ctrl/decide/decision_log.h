/* decide/decision_log.h - decision log CSV: one row per UE per window when E2E_DECIDE=1.
 *
 * Path: $E2E_DECIDE_CSV, else the main CSV path with "_decide" before ".csv".
 * Header: lines that start with "#" (policy, settings, reference report rate), then the column names.
 * Read with pandas.read_csv(path, comment="#").
 */
#ifndef E2E_CTRL_DECISION_LOG_H
#define E2E_CTRL_DECISION_LOG_H

#include <stdbool.h>
#include <stdint.h>

#include "decide/decide_cfg.h"
#include "decide/policy.h"
#include "decide/snapshot.h"

/* One row: the inputs, what the policy said, what stability did with it, what act did */
typedef struct {
  ue_snap_t snap;
  decision_t dec;        /* the policy's answer */
  char const* blocked_by; /* stability reason, NULL if not blocked (or STAY) */
  bool sent;             /* act_request() sent the CONTROL */
  char const* ho_state;  /* act_outcome_str() of the UE's last request, at the window close */
} decision_row_t;

void decision_log_open(decide_cfg_t const* cfg);
void decision_log_write(int64_t t_s, int64_t t_rel, decision_row_t const* r);
void decision_log_flush(void);
void decision_log_close(void);

#endif
