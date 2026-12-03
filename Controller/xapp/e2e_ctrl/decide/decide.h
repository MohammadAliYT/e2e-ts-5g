/* decide/decide.h - phase 4: the decide step in the 1 s loop (loop/tick.c).
 *
 * Only with E2E_DECIDE=1; without it every function here does nothing.
 * Per window, for every UE that reported in the window:
 *   1. decide_window() (lock held, after act_check_pending()): use the act/ outcome in stability,
 *      copy the snapshot, run the policy, run the stability check on a MOVE
 *   2. decide_act() (lock NOT held, after the FIFO commands): act_request() for each allowed MOVE
 *      (R10: never from a report callback), then one decision log row per UE
 */
#ifndef E2E_CTRL_DECIDE_H
#define E2E_CTRL_DECIDE_H

#include <stdint.h>

#include "e2/nodes.h"

/* Reads E2E_DECIDE and the settings, opens the decision log. Call after csv_open().
 * Stops the program if a setting is not valid. */
void decide_init(void);
void decide_close(void);

void decide_window(ran_nodes_t const* ran, int64_t t_s, int64_t t_rel, int64_t now_us);
void decide_act(int64_t t_rel);

#endif
