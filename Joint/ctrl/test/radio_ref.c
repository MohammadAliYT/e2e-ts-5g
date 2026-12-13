/* Reference for radio_fuzz.py: the original rules of the xApp (Controller/xapp/e2e_ctrl/decide/policy.c and stability.c,
 * not changed), driven by snapshots from stdin. Output: one line per snapshot. The load rule is off.
 * Input line:  "R"  = new UE (clear both memories), or
 *   t serving s_on_du srv_rsrp|x nb_du|x nb_rsrp|x nb_age|x nb_t|x ul_snr|x ul_mcs|x pending fail_to|x fail_t
 * (du = 0 or 1; x = not known; fail_to and fail_t: a handover to this DU failed at this time) */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "decide/policy.h"
#include "decide/stability.h"

static double val(char const* s) { return strcmp(s, "x") == 0 ? NAN : atof(s); }

int main(void)
{
  decide_cfg_t cfg;
  char err[160], ln[512], f[13][32];
  if (!decide_cfg_load(&cfg, (decide_env_fn)getenv, err, sizeof(err)))
    return 1;
  cfg.load_on = false;
  policy_mem_t pol;
  stab_mem_t stab;
  policy_mem_init(&pol);
  stab_init(&stab);
  while (fgets(ln, sizeof(ln), stdin) != NULL) {
    if (ln[0] == 'R') {
      policy_mem_init(&pol);
      stab_init(&stab);
      continue;
    }
    if (sscanf(ln, "%31s %31s %31s %31s %31s %31s %31s %31s %31s %31s %31s %31s %31s", f[0], f[1], f[2], f[3], f[4], f[5],
               f[6], f[7], f[8], f[9], f[10], f[11], f[12]) != 13)
      return 2;
    ue_snap_t s;
    memset(&s, 0, sizeof(s));
    s.now_us = llround(atof(f[0]) * 1e6);
    s.serving_di = atoi(f[1]);
    s.s_on_du = (uint32_t)atoi(f[2]);
    s.has_srv = strcmp(f[3], "x") != 0;
    s.srv_rsrp_dbm = atoi(f[3]);
    s.has_nb = strcmp(f[4], "x") != 0;
    s.nb_di = s.has_nb ? atoi(f[4]) : -1;
    s.nb_rsrp_dbm = atoi(f[5]);
    s.nb_known = strcmp(f[7], "x") != 0;
    s.nb_t_us = s.nb_known ? llround(atof(f[7]) * 1e6) : 0;
    s.ul_snr_db = val(f[8]);
    s.ul_mcs = val(f[9]);
    s.ho_pending = atoi(f[10]) != 0;
    s.n_du = 2;
    if (strcmp(f[11], "x") != 0)
      stab_note_outcome(&stab, &cfg, true, atoi(f[11]), llround(atof(f[12]) * 1e6));
    decision_t const d = policy_decide(&cfg, &s, &pol);
    char const* why = d.action == DEC_MOVE ? stab_check(&stab, &cfg, &s, d.target_di) : NULL;
    printf("%s|%d|%s|%s|%s|%s\n", dec_action_str(d.action), d.target_di + 1, dec_cause_str(d.cause), d.rule, d.reason,
           why != NULL ? why : "");
  }
  return 0;
}
