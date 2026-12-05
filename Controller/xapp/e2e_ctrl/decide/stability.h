/* decide/stability.h - may this UE move now? Checked after the policy says MOVE.
 *
 * A move is blocked when:
 *   - a handover request for the UE waits for its confirmation,
 *   - the UE is on its serving DU for less than hold_s (after any change of the serving DU:
 *     our move, a CU fallback or a re-establishment; this is also the ping-pong guard, R6),
 *   - the target DU had a NOT confirmed handover of this UE less than fail_block_s ago (R3).
 * Pure module: no E2, no lock, no clock (time comes in the snapshot and in the outcome).
 */
#ifndef E2E_CTRL_STABILITY_H
#define E2E_CTRL_STABILITY_H

#include <stdbool.h>
#include <stdint.h>

#include "decide/decide_cfg.h"
#include "decide/snapshot.h"

typedef struct {
  int blocked_di;           /* target DU blocked after a failed handover, -1 = none */
  int64_t blocked_until_us;
  int64_t seen_done_us;     /* end time of the last handover outcome already used */
} stab_mem_t;

void stab_init(stab_mem_t* m);

/* Use the outcome of the last handover request of this UE (act/act.h). Each outcome is used once
 * (identified by t_done_us). A failed handover blocks its target DU for fail_block_s from t_done_us. */
void stab_note_outcome(stab_mem_t* m, decide_cfg_t const* cfg, bool failed, int to_di, int64_t t_done_us);

/* NULL if a move of the UE to target_di is allowed at s->now_us, else the reason (no commas) */
char const* stab_check(stab_mem_t const* m, decide_cfg_t const* cfg, ue_snap_t const* s, int target_di);

/* As stab_check, but without the hold: for the undo of a load move, which goes back to the DU the UE came
 * from a few seconds ago (the hold is the ping-pong guard; an undo is a planned single return). */
char const* stab_check_undo(stab_mem_t const* m, ue_snap_t const* s, int target_di);

#endif
