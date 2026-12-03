/* decide/policy.c - the policy. See policy.h.
 * Rule 1: coverage (S1, S2). */
#include "decide/policy.h"

#include <stdio.h>

void policy_mem_init(policy_mem_t* m)
{
  m->last_nb_t_us = 0;
  m->n_in_row = 0;
  m->cand_di = -1;
  m->last_serving_di = -1;
}

char const* policy_name(void) { return "rules: coverage (S1 S2)"; }

static void count_reset(policy_mem_t* m)
{
  m->n_in_row = 0;
  m->cand_di = -1;
}

static decision_t stay(char const* rule, char const* reason)
{
  decision_t d = {.action = DEC_STAY, .target_di = -1, .cause = CAUSE_NONE, .rule = rule};
  snprintf(d.reason, sizeof(d.reason), "%s", reason);
  return d;
}

/* Coverage rule (S1, S2). Counts new reports (a change of nb_t_us), not windows: the 1 s window can
 * see the same report twice. The count belongs to one target DU and one serving DU. */
static decision_t coverage(decide_cfg_t const* cfg, ue_snap_t const* s, policy_mem_t* m)
{
  /* a change of the serving DU (our move, a CU fallback, a re-establishment) starts a new count */
  if (s->serving_di != m->last_serving_di) {
    m->last_serving_di = s->serving_di;
    count_reset(m);
  }
  if (!s->nb_known || !s->has_srv)
    return stay("coverage", "no measurement report yet");

  double const age_s = (double)(s->now_us - s->nb_t_us) / 1e6;
  if (age_s > cfg->cov_max_age_s) {
    count_reset(m);
    char r[96];
    snprintf(r, sizeof(r), "last report too old (%.1f s)", age_s);
    return stay("coverage", r);
  }

  if (s->nb_t_us != m->last_nb_t_us) { /* a new report: update the count */
    m->last_nb_t_us = s->nb_t_us;
    bool const cond = s->has_nb && s->nb_di >= 0 && s->nb_di != s->serving_di
                      && (double)(s->nb_rsrp_dbm - s->srv_rsrp_dbm) >= cfg->cov_margin_db;
    if (!cond) {
      count_reset(m);
    } else if (m->cand_di == s->nb_di) {
      m->n_in_row++;
    } else {
      m->cand_di = s->nb_di;
      m->n_in_row = 1;
    }
  }

  char r[96];
  if (m->cand_di >= 0 && m->n_in_row >= cfg->cov_reports) {
    decision_t d = {.action = DEC_MOVE, .target_di = m->cand_di, .cause = CAUSE_COVERAGE, .rule = "coverage"};
    snprintf(d.reason, sizeof(d.reason), "DU%d %+d dB in %u new reports", m->cand_di + 1,
             s->has_nb ? s->nb_rsrp_dbm - s->srv_rsrp_dbm : 0, m->n_in_row);
    return d;
  }
  if (!s->has_nb)
    return stay("coverage", "no neighbour in the last report");
  snprintf(r, sizeof(r), "DU%d %+d dB (%u of %u reports)", s->nb_di + 1, s->nb_rsrp_dbm - s->srv_rsrp_dbm,
           m->n_in_row, cfg->cov_reports);
  return stay("coverage", r);
}

decision_t policy_decide(decide_cfg_t const* cfg, ue_snap_t const* s, policy_mem_t* mem)
{
  return coverage(cfg, s, mem);
}

char const* dec_action_str(dec_action_e a) { return a == DEC_MOVE ? "MOVE" : "STAY"; }

char const* dec_cause_str(dec_cause_e c) { return c == CAUSE_COVERAGE ? "coverage" : "none"; }
