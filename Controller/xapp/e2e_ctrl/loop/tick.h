/* loop/tick.h - the 1 s control loop of the controller.
 *
 * At every full wall-clock second the loop takes the lock and:
 *   1. closes the window of every DU entry (main CSV row, cell load, UE view),
 *   2. closes the CU window,
 *   3. updates the UE view (serving DU, handovers, activity, medians),
 *   4. confirms or times out pending handovers (act/act.h),
 *   5. decide, part 1: snapshot, policy, stability check (decide/decide.h, only with E2E_DECIDE=1),
 *   6. writes the state CSV,
 *   7. releases the lock and runs the FIFO commands (handover CONTROL, "show"),
 *   8. decide, part 2: handover requests for the allowed MOVEs, decision log (lock NOT held, R10).
 */
#ifndef E2E_CTRL_TICK_H
#define E2E_CTRL_TICK_H

#include "e2/nodes.h"

/* Starts the loop thread. ran must stay valid until tick_stop(). */
void tick_start(ran_nodes_t const* ran);

/* Stops the loop thread (waits for the current window to finish). */
void tick_stop(void);

#endif
