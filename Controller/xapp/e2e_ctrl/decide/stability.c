/* decide/stability.c - may this UE move now? See stability.h. */
#include "decide/stability.h"

void stab_init(stab_mem_t* m)
{
  m->blocked_di = -1;
  m->blocked_until_us = 0;
  m->seen_done_us = 0;
}

void stab_note_outcome(stab_mem_t* m, decide_cfg_t const* cfg, bool failed, int to_di, int64_t t_done_us)
{
  if (t_done_us <= m->seen_done_us)
    return; /* already used */
  m->seen_done_us = t_done_us;
  if (!failed)
    return;
  m->blocked_di = to_di;
  m->blocked_until_us = t_done_us + (int64_t)(cfg->fail_block_s * 1e6);
}

char const* stab_check(stab_mem_t const* m, decide_cfg_t const* cfg, ue_snap_t const* s, int target_di)
{
  if (s->ho_pending)
    return "handover pending";
  if ((double)s->s_on_du < cfg->hold_s)
    return "hold after serving DU change";
  if (target_di == m->blocked_di && s->now_us < m->blocked_until_us)
    return "target blocked after failed handover";
  return NULL;
}

char const* stab_check_undo(stab_mem_t const* m, ue_snap_t const* s, int target_di)
{
  if (s->ho_pending)
    return "handover pending";
  if (target_di == m->blocked_di && s->now_us < m->blocked_until_us)
    return "target blocked after failed handover";
  return NULL;
}
