/* decide/policy.c - the policy. See policy.h.
 * Rule 1: coverage (S1, S2). Rule 2: degradation (S4). */
#include "decide/policy.h"

#include <math.h>
#include <stdio.h>

void policy_mem_init(policy_mem_t* m)
{
  m->last_nb_t_us = 0;
  m->n_in_row = 0;
  m->cand_di = -1;
  m->last_serving_di = -1;
  m->deg_n = 0;
  m->deg_serving_di = -1;
  m->deg_block_di = -1;
  m->deg_block_until_us = 0;
  m->load_n = 0;
  m->load_cand_di = -1;
  m->load_from_di = m->load_to_di = -1;
  m->load_gap_db = 0;
  m->load_total_before = 0;
  m->load_t_us = 0;
  m->load_arrived = m->load_verified = m->load_undo = false;
  m->load_block_until_us = 0;
}

/* Extra coverage margin toward DU di: the gap of a load move away from di, while the UE is on the DU of
 * that move (a cell individual offset) */
static double load_offset_db(policy_mem_t const* m, ue_snap_t const* s, int di)
{
  return m->load_from_di >= 0 && di == m->load_from_di && s->serving_di == m->load_to_di ? m->load_gap_db : 0;
}

char const* policy_name(void) { return "rules: coverage (S1 S2) then degradation (S4) then load (S3)"; }

/* Seconds that DU di stays blocked after a degradation move (0 = not blocked) */
static double deg_block_left_s(policy_mem_t const* m, ue_snap_t const* s, int di)
{
  if (di < 0 || di != m->deg_block_di || s->now_us >= m->deg_block_until_us)
    return 0;
  return (double)(m->deg_block_until_us - s->now_us) / 1e6;
}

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
                      && (double)(s->nb_rsrp_dbm - s->srv_rsrp_dbm)
                             >= cfg->cov_margin_db + load_offset_db(m, s, s->nb_di);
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
    double const left = deg_block_left_s(m, s, m->cand_di);
    if (left > 0) { /* do not undo a degradation move */
      snprintf(r, sizeof(r), "DU%d %+d dB but DU%d degraded (block %.0f s)", m->cand_di + 1,
               s->has_nb ? s->nb_rsrp_dbm - s->srv_rsrp_dbm : 0, m->cand_di + 1, left);
      return stay("coverage", r);
    }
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

/* Degradation rule (S4): the UL of the serving DU is bad while its DL is fine, for example an interferer
 * near the DU receiver. A3 does not see it: A3 compares DL RSRP only.
 * Signal: UL SNR (PUSCH). Not UL BLER: link adaptation keeps it at about 0.1 until the link breaks
 * (tools/ul-noise-test.sh, 4 Dec). *active is true when the UL SNR is below the threshold: then this rule's
 * STAY reason goes into the decision log. */
static decision_t degradation(decide_cfg_t const* cfg, ue_snap_t const* s, policy_mem_t* m, bool* active)
{
  *active = false;
  if (s->serving_di != m->deg_serving_di) { /* a new serving DU starts a new count */
    m->deg_serving_di = s->serving_di;
    m->deg_n = 0;
  }
  if (!isfinite(s->ul_snr_db) || s->ul_snr_db >= cfg->deg_ul_snr_db) {
    m->deg_n = 0;
    return stay("degradation", "UL fine or no UL data");
  }
  *active = true;
  m->deg_n++;

  char r[96];
  if (m->deg_n < cfg->deg_windows) {
    snprintf(r, sizeof(r), "UL SNR %.1f dB (%u of %u windows)", s->ul_snr_db, m->deg_n, cfg->deg_windows);
    return stay("degradation", r);
  }
  if (!s->has_nb || !s->nb_known) {
    snprintf(r, sizeof(r), "UL SNR %.1f dB but no neighbour reported", s->ul_snr_db);
    return stay("degradation", r);
  }
  double const age_s = (double)(s->now_us - s->nb_t_us) / 1e6;
  if (age_s > cfg->cov_max_age_s) {
    snprintf(r, sizeof(r), "UL SNR %.1f dB but last report too old (%.1f s)", s->ul_snr_db, age_s);
    return stay("degradation", r);
  }
  int const gap = s->nb_rsrp_dbm - s->srv_rsrp_dbm;
  if (-gap > cfg->deg_max_gap_db) {
    snprintf(r, sizeof(r), "UL SNR %.1f dB but DU%d %+d dB (limit -%g)", s->ul_snr_db, s->nb_di + 1, gap,
             cfg->deg_max_gap_db);
    return stay("degradation", r);
  }
  double const left = deg_block_left_s(m, s, s->nb_di);
  if (left > 0) {
    snprintf(r, sizeof(r), "UL SNR %.1f dB but DU%d degraded (block %.0f s)", s->ul_snr_db, s->nb_di + 1, left);
    return stay("degradation", r);
  }

  decision_t d = {.action = DEC_MOVE, .target_di = s->nb_di, .cause = CAUSE_DEGRADATION, .rule = "degradation"};
  snprintf(d.reason, sizeof(d.reason), "UL SNR %.1f dB MCS %.0f in %u windows; DU%d %+d dB", s->ul_snr_db,
           s->ul_mcs, m->deg_n, s->nb_di + 1, gap);
  /* block the degraded DU as a target; renewed in every window with a MOVE until the handover is done */
  m->deg_block_di = s->serving_di;
  m->deg_block_until_us = s->now_us + (int64_t)(cfg->deg_block_s * 1e6);
  return d;
}

/* UL Mbit/s of all cells (sum of the UE medians) */
static double ul_total(ue_snap_t const* s)
{
  double t = 0;
  for (size_t di = 0; di < s->n_du; di++)
    t += s->cell[di].ul_mbps;
  return t;
}

static void load_forget(policy_mem_t* m)
{
  m->load_from_di = m->load_to_di = -1;
  m->load_arrived = m->load_verified = m->load_undo = false;
}

static decision_t load_undo_move(policy_mem_t const* m, char const* why)
{
  decision_t d = {.action = DEC_MOVE, .target_di = m->load_from_di, .cause = CAUSE_LOAD_UNDO, .rule = "load"};
  snprintf(d.reason, sizeof(d.reason), "%s", why);
  return d;
}

/* The last load move: wait for it, check its result, undo it if it made things worse. *done is false if
 * there is no load move to follow (then the rule looks for a new one). */
static decision_t load_follow(decide_cfg_t const* cfg, ue_snap_t const* s, policy_mem_t* m, bool* done)
{
  char r[96];
  *done = true;
  if (s->serving_di == m->load_to_di) {
    m->load_arrived = true;
    if (m->load_undo)
      return load_undo_move(m, "undo (repeated until the UE is back)");
    if (m->load_verified) {
      if (!s->active) { /* load over: the offset ends, the coverage rule takes over again */
        load_forget(m);
        return stay("load", "load move ended (UE idle)");
      }
      return stay("load", "load move kept");
    }
    if ((double)s->s_on_du < cfg->load_verify_s) {
      snprintf(r, sizeof(r), "load move: check in %.0f s", cfg->load_verify_s - (double)s->s_on_du);
      return stay("load", r);
    }
    double const total = ul_total(s);
    bool const not_served = isfinite(s->ul_buf_kb) && s->ul_buf_kb >= cfg->load_buf_kb;
    bool const worse = total < m->load_total_before * (1.0 - cfg->load_verify_drop);
    if (!not_served && !worse) {
      m->load_verified = true;
      snprintf(r, sizeof(r), "load move kept: UL total %.1f (before %.1f) buffer %.0f kB", total,
               m->load_total_before, s->ul_buf_kb);
      return stay("load", r);
    }
    snprintf(r, sizeof(r), "undo: UL total %.1f (before %.1f) buffer %.0f kB", total, m->load_total_before,
             s->ul_buf_kb);
    m->load_undo = true;
    m->load_block_until_us = s->now_us + (int64_t)(cfg->load_block_s * 1e6);
    return load_undo_move(m, r);
  }
  if (s->serving_di == m->load_from_di && !m->load_arrived
      && (double)(s->now_us - m->load_t_us) / 1e6 < cfg->hold_s) {
    return stay("load", "load move: waiting for the handover");
  }
  /* the handover did not happen, or the UE left the new DU by another way (CU fallback, coverage) */
  load_forget(m);
  *done = false;
  return stay("load", "");
}

/* Load rule (S3). See policy.h. *active is true when this rule has something to report. */
static decision_t load(decide_cfg_t const* cfg, ue_snap_t const* s, policy_mem_t* m, bool* active)
{
  char r[96];
  *active = false;
  if (m->load_from_di >= 0) {
    bool done;
    decision_t const d = load_follow(cfg, s, m, &done);
    if (done) {
      *active = true;
      return d;
    }
  }
  bool const not_served = isfinite(s->ul_buf_kb) && s->ul_buf_kb >= cfg->load_buf_kb;
  if (!not_served) {
    m->load_n = 0;
    return stay("load", "UE served");
  }
  *active = true;
  if (s->now_us < m->load_block_until_us) {
    snprintf(r, sizeof(r), "buffer %.0f kB but load moves blocked %.0f s after an undo", s->ul_buf_kb,
             (double)(m->load_block_until_us - s->now_us) / 1e6);
    m->load_n = 0;
    return stay("load", r);
  }
  /* a radio problem is not a load problem (the degradation rule handles a bad UL) */
  char const* why = NULL;
  int const gap = s->has_nb ? s->srv_rsrp_dbm - s->nb_rsrp_dbm : 0;
  cell_snap_t const* srv = &s->cell[s->serving_di];
  cell_snap_t const* tgt = s->has_nb ? &s->cell[s->nb_di] : NULL;
  if (!isfinite(s->ul_snr_db) || s->ul_snr_db < cfg->deg_ul_snr_db)
    why = "UL radio bad";
  else if (!isfinite(srv->prb_ul) || srv->prb_ul < cfg->load_srv_prb)
    why = "serving cell not full";
  else if (!s->has_nb || !s->nb_known || (double)(s->now_us - s->nb_t_us) / 1e6 > cfg->cov_max_age_s)
    why = "no recent neighbour";
  else if ((double)gap > cfg->load_max_gap_db)
    why = "neighbour too weak";
  else if (!isfinite(tgt->prb_ul) || tgt->prb_ul > cfg->load_tgt_prb)
    why = "neighbour cell busy";
  else if (tgt->ul_buf_kb_max >= cfg->load_buf_kb)
    why = "neighbour has a UE not served";
  if (why != NULL) {
    m->load_n = 0;
    snprintf(r, sizeof(r), "buffer %.0f kB but %s", s->ul_buf_kb, why);
    return stay("load", r);
  }
  if (m->load_cand_di != s->nb_di) {
    m->load_cand_di = s->nb_di;
    m->load_n = 0;
  }
  m->load_n++;
  if (m->load_n < cfg->load_windows) {
    snprintf(r, sizeof(r), "buffer %.0f kB PRB %.0f%% DU%d %.0f%% (%u of %u windows)", s->ul_buf_kb, srv->prb_ul,
             s->nb_di + 1, tgt->prb_ul, m->load_n, cfg->load_windows);
    return stay("load", r);
  }
  if (!cfg->load_moves) { /* report only: no load move to a co-channel cell (config.h LOAD_MOVES) */
    snprintf(r, sizeof(r), "not served: buffer %.0f kB PRB %.0f%%; DU%d %.0f%% but no co-channel load move",
             s->ul_buf_kb, srv->prb_ul, s->nb_di + 1, tgt->prb_ul);
    return stay("load", r);
  }
  decision_t d = {.action = DEC_MOVE, .target_di = s->nb_di, .cause = CAUSE_LOAD, .rule = "load"};
  snprintf(d.reason, sizeof(d.reason), "buffer %.0f kB PRB %.0f%%; DU%d %.0f%% %+d dB", s->ul_buf_kb, srv->prb_ul,
           s->nb_di + 1, tgt->prb_ul, -gap);
  m->load_n = 0;
  m->load_from_di = s->serving_di;
  m->load_to_di = s->nb_di;
  m->load_gap_db = gap > 0 ? gap : 0;
  m->load_total_before = ul_total(s);
  m->load_t_us = s->now_us;
  m->load_arrived = m->load_verified = false;
  return d;
}

decision_t policy_decide(decide_cfg_t const* cfg, ue_snap_t const* s, policy_mem_t* mem)
{
  /* coverage first: losing the cell is the worst case. The degradation rule runs only if the coverage
   * rule does not move the UE (it then cannot block a DU that the UE leaves for coverage). */
  decision_t const cov = coverage(cfg, s, mem);
  if (cov.action == DEC_MOVE)
    return cov;
  bool deg_active = false;
  decision_t const deg = degradation(cfg, s, mem, &deg_active);
  if (deg.action == DEC_MOVE || deg_active || !cfg->load_on)
    return deg.action == DEC_MOVE || deg_active ? deg : cov;
  bool load_active = false;
  decision_t const ld = load(cfg, s, mem, &load_active);
  return ld.action == DEC_MOVE || load_active ? ld : cov;
}

char const* dec_action_str(dec_action_e a) { return a == DEC_MOVE ? "MOVE" : "STAY"; }

char const* dec_cause_str(dec_cause_e c)
{
  switch (c) {
  case CAUSE_COVERAGE:
    return "coverage";
  case CAUSE_DEGRADATION:
    return "degradation";
  case CAUSE_LOAD:
    return "load";
  case CAUSE_LOAD_UNDO:
    return "load-undo";
  default:
    return "none";
  }
}
