/* decide/policy.c - the policy. See policy.h.
 * Skeleton: no rule yet, so the answer is always STAY. The coverage rule (S1, S2) comes next. */
#include "decide/policy.h"

#include <stdio.h>

void policy_mem_init(policy_mem_t* m)
{
  m->last_nb_t_us = 0;
  m->n_in_row = 0;
  m->cand_di = -1;
}

char const* policy_name(void) { return "skeleton (no rule: always STAY)"; }

static decision_t stay(char const* rule, char const* reason)
{
  decision_t d = {.action = DEC_STAY, .target_di = -1, .cause = CAUSE_NONE, .rule = rule};
  snprintf(d.reason, sizeof(d.reason), "%s", reason);
  return d;
}

decision_t policy_decide(decide_cfg_t const* cfg, ue_snap_t const* s, policy_mem_t* mem)
{
  (void)cfg;
  (void)s;
  (void)mem;
  return stay("none", "no rule yet");
}

char const* dec_action_str(dec_action_e a) { return a == DEC_MOVE ? "MOVE" : "STAY"; }

char const* dec_cause_str(dec_cause_e c) { return c == CAUSE_COVERAGE ? "coverage" : "none"; }
