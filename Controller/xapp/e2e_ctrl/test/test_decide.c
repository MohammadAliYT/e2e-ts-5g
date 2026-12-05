/* test/test_decide.c - unit tests of the pure decide/ modules (settings, policy, stability).
 * Prints one line per failed check and a summary; exit code 1 if a check failed.
 */
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "config.h"
#include "decide/decide_cfg.h"
#include "decide/policy.h"
#include "decide/stability.h"

static int g_checks, g_fails;

#define CHECK(cond)                                                    \
  do {                                                                 \
    g_checks++;                                                        \
    if (!(cond)) {                                                     \
      g_fails++;                                                       \
      printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);           \
    }                                                                  \
  } while (0)

/* ---- environment table for decide_cfg_load ---- */
static char const* g_env[8][2];
static size_t g_n_env;

static void env_clear(void) { g_n_env = 0; }
static void env_set(char const* name, char const* value)
{
  g_env[g_n_env][0] = name;
  g_env[g_n_env][1] = value;
  g_n_env++;
}
static char const* env_get(char const* name)
{
  for (size_t i = 0; i < g_n_env; i++)
    if (strcmp(g_env[i][0], name) == 0)
      return g_env[i][1];
  return NULL;
}

static bool load(decide_cfg_t* c)
{
  char err[160] = "";
  return decide_cfg_load(c, env_get, err, sizeof(err));
}

static void test_cfg_defaults(void)
{
  decide_cfg_t c;
  env_clear();
  CHECK(load(&c));
  CHECK(c.cov_margin_db == 3.0);
  CHECK(c.cov_max_age_s == 2.0);
  CHECK(c.cov_reports == 2);
  CHECK(c.hold_s == 10.0);
  CHECK(c.fail_block_s == 30.0);
  CHECK(c.deg_ul_snr_db == 10.0);
  CHECK(c.deg_windows == 2);
  CHECK(c.deg_max_gap_db == 6.0);
  CHECK(c.deg_block_s == 300.0);

  CHECK(c.load_on);
  CHECK(c.load_buf_kb == 50.0);
  CHECK(c.load_windows == 3);
  CHECK(c.load_max_gap_db == 4.0);

  char line[600];
  decide_cfg_print(&c, line, sizeof(line));
  CHECK(strcmp(line, "cov_margin_db=3 cov_max_age_s=2 cov_reports=2 hold_s=10 fail_block_s=30 deg_ul_snr_db=10 "
                     "deg_windows=2 deg_max_gap_db=6 deg_block_s=300 load=1 load_moves=0 load_buf_kb=50 load_windows=3 "
                     "load_srv_prb=70 load_tgt_prb=50 load_max_gap_db=4 load_verify_s=6 load_verify_drop=0.1 "
                     "load_block_s=300")
        == 0);
}

static void test_cfg_env(void)
{
  decide_cfg_t c;
  env_clear();
  env_set(COV_MARGIN_DB_ENV, "4.5");
  env_set(COV_REPORTS_ENV, "3");
  env_set(HOLD_S_ENV, ""); /* empty = not set */
  CHECK(load(&c));
  CHECK(c.cov_margin_db == 4.5);
  CHECK(c.cov_reports == 3);
  CHECK(c.hold_s == 10.0);
}

static void test_cfg_invalid(void)
{
  char const* bad[][2] = {
      {COV_MARGIN_DB_ENV, "abc"}, {COV_MARGIN_DB_ENV, "3dB"}, {COV_MARGIN_DB_ENV, "-1"},
      {COV_MAX_AGE_S_ENV, "0"},   {COV_REPORTS_ENV, "0"},     {COV_REPORTS_ENV, "2.5"},
      {HOLD_S_ENV, "nan"},        {FAIL_BLOCK_S_ENV, "1e9"},  {DEG_UL_SNR_DB_ENV, "x"},
      {DEG_WINDOWS_ENV, "0"},     {DEG_WINDOWS_ENV, "1.5"},   {DEG_MAX_GAP_DB_ENV, "-1"},
      {DEG_BLOCK_S_ENV, "700"},
  };
  for (size_t i = 0; i < sizeof(bad) / sizeof(bad[0]); i++) {
    decide_cfg_t c;
    char err[160] = "";
    env_clear();
    env_set(bad[i][0], bad[i][1]);
    bool const ok = decide_cfg_load(&c, env_get, err, sizeof(err));
    CHECK(!ok);
    CHECK(strstr(err, bad[i][0]) != NULL); /* the message names the variable */
  }
}

/* A UE on DU1 for a long time, DU2 reported 10 dB stronger 0.5 s ago */
static ue_snap_t snap_strong_neighbour(void)
{
  ue_snap_t s;
  memset(&s, 0, sizeof(s));
  s.now_us = 100 * 1000000LL;
  s.cu_ue_id = 1;
  s.serving_di = 0;
  s.s_on_du = 60;
  s.has_srv = true;
  s.srv_rsrp_dbm = -90;
  s.srv_t_us = s.now_us - 500000;
  s.has_nb = true;
  s.nb_di = 1;
  s.nb_rsrp_dbm = -80;
  s.nb_t_us = s.srv_t_us;
  s.nb_known = true;
  s.n_reports = 100;
  s.dl_mcs = s.dl_bler = s.dl_mbps = s.ul_mbps = NAN;
  s.ul_mcs = s.ul_snr_db = NAN; /* no UL data: the degradation rule stays out */
  s.n_du = 2;
  return s;
}

/* Next 1 s window. new_report: a new measurement report came 0.3 s before the window end,
 * with the neighbour at nb_rsrp (serving at -90 dBm). */
static void next_window(ue_snap_t* s, bool new_report, int nb_rsrp)
{
  s->now_us += 1000000LL;
  if (new_report) {
    s->srv_t_us = s->nb_t_us = s->now_us - 300000;
    s->srv_rsrp_dbm = -90;
    s->nb_rsrp_dbm = nb_rsrp;
    s->n_reports++;
  }
}

static decision_t decide(decide_cfg_t const* c, ue_snap_t const* s, policy_mem_t* m)
{
  decision_t const d = policy_decide(c, s, m);
  CHECK(strchr(d.reason, ',') == NULL); /* CSV field */
  CHECK(strcmp(d.rule, "coverage") == 0);
  return d;
}

static void test_coverage_move(void)
{
  decide_cfg_t c;
  env_clear();
  CHECK(load(&c));
  policy_mem_t m;
  policy_mem_init(&m);
  ue_snap_t s = snap_strong_neighbour(); /* DU2 10 dB stronger */

  decision_t d = decide(&c, &s, &m); /* report 1 of 2 */
  CHECK(d.action == DEC_STAY);
  next_window(&s, false, -80); /* same report seen again: no count */
  d = decide(&c, &s, &m);
  CHECK(d.action == DEC_STAY);
  next_window(&s, true, -80); /* report 2 of 2 */
  d = decide(&c, &s, &m);
  CHECK(d.action == DEC_MOVE);
  CHECK(d.target_di == 1);
  CHECK(d.cause == CAUSE_COVERAGE);
  next_window(&s, false, -80); /* still MOVE while the condition holds (the stability check may block it) */
  CHECK(decide(&c, &s, &m).action == DEC_MOVE);

  /* the serving DU changes (the handover happened): a new count */
  s.serving_di = 1;
  s.has_nb = true;
  s.nb_di = 0;
  next_window(&s, true, -100); /* DU1 now 10 dB weaker */
  CHECK(decide(&c, &s, &m).action == DEC_STAY);
}

static void test_coverage_margin(void)
{
  decide_cfg_t c;
  env_clear();
  CHECK(load(&c));
  policy_mem_t m;

  /* exactly 3 dB counts, 2 dB does not */
  policy_mem_init(&m);
  ue_snap_t s = snap_strong_neighbour();
  next_window(&s, true, -87);
  CHECK(decide(&c, &s, &m).action == DEC_STAY);
  next_window(&s, true, -87);
  CHECK(decide(&c, &s, &m).action == DEC_MOVE);

  policy_mem_init(&m);
  s = snap_strong_neighbour();
  for (int i = 0; i < 10; i++) {
    next_window(&s, true, -88);
    CHECK(decide(&c, &s, &m).action == DEC_STAY);
  }
}

/* S2: the UE stays near the crossing point (neighbour -1 / +1 dB): never a move */
static void test_coverage_crossing(void)
{
  decide_cfg_t c;
  env_clear();
  CHECK(load(&c));
  policy_mem_t m;
  policy_mem_init(&m);
  ue_snap_t s = snap_strong_neighbour();
  for (int i = 0; i < 40; i++) {
    next_window(&s, true, (i % 2) ? -89 : -91);
    CHECK(decide(&c, &s, &m).action == DEC_STAY);
  }
}

/* one report below the margin between two above it: the count starts again */
static void test_coverage_interrupted(void)
{
  decide_cfg_t c;
  env_clear();
  CHECK(load(&c));
  policy_mem_t m;
  policy_mem_init(&m);
  ue_snap_t s = snap_strong_neighbour();
  next_window(&s, true, -80);
  CHECK(decide(&c, &s, &m).action == DEC_STAY);
  next_window(&s, true, -89);
  CHECK(decide(&c, &s, &m).action == DEC_STAY);
  next_window(&s, true, -80);
  CHECK(decide(&c, &s, &m).action == DEC_STAY);
  next_window(&s, true, -80);
  CHECK(decide(&c, &s, &m).action == DEC_MOVE);
}

/* reports older than cov_max_age_s: no move, and the count starts again */
static void test_coverage_old_report(void)
{
  decide_cfg_t c;
  env_clear();
  CHECK(load(&c));
  policy_mem_t m;
  policy_mem_init(&m);
  ue_snap_t s = snap_strong_neighbour();
  CHECK(decide(&c, &s, &m).action == DEC_STAY); /* 1 of 2 */
  s.now_us += 2500000LL;                        /* no new report for 2.5 s */
  CHECK(decide(&c, &s, &m).action == DEC_STAY);
  next_window(&s, true, -80); /* fresh again: only 1 of 2 */
  CHECK(decide(&c, &s, &m).action == DEC_STAY);
  next_window(&s, true, -80);
  CHECK(decide(&c, &s, &m).action == DEC_MOVE);
}

static void test_coverage_no_data(void)
{
  decide_cfg_t c;
  env_clear();
  CHECK(load(&c));
  policy_mem_t m;
  policy_mem_init(&m);
  ue_snap_t s = snap_strong_neighbour();
  s.nb_known = false; /* no report yet */
  s.has_srv = false;
  for (int i = 0; i < 3; i++) {
    next_window(&s, false, -80);
    CHECK(decide(&c, &s, &m).action == DEC_STAY);
  }
  /* reports without a neighbour */
  policy_mem_init(&m);
  s = snap_strong_neighbour();
  s.has_nb = false;
  s.nb_di = -1;
  for (int i = 0; i < 5; i++) {
    next_window(&s, true, -80);
    CHECK(decide(&c, &s, &m).action == DEC_STAY);
  }
}

/* E2E_COV_REPORTS=1: the first new report above the margin is enough */
static void test_coverage_one_report(void)
{
  decide_cfg_t c;
  env_clear();
  env_set("E2E_COV_REPORTS", "1");
  CHECK(load(&c));
  policy_mem_t m;
  policy_mem_init(&m);
  ue_snap_t const s = snap_strong_neighbour();
  CHECK(decide(&c, &s, &m).action == DEC_MOVE);
}

/* ---- degradation rule (S4) ---- */

/* UE on DU1 for a long time, UL SNR 8 dB (below 10), DU2 5 dB weaker in a fresh report */
static ue_snap_t snap_degraded(void)
{
  ue_snap_t s = snap_strong_neighbour();
  s.nb_rsrp_dbm = -95;
  s.ul_snr_db = 8.0;
  s.ul_mcs = 8.0;
  return s;
}

static decision_t decide_any(decide_cfg_t const* c, ue_snap_t const* s, policy_mem_t* m)
{
  decision_t const d = policy_decide(c, s, m);
  CHECK(strchr(d.reason, ',') == NULL); /* CSV field */
  return d;
}

/* UL SNR low in 2 windows in a row, DU2 5 dB weaker: MOVE to DU2 in the 2nd window, cause degradation */
static void test_deg_move(void)
{
  decide_cfg_t c;
  env_clear();
  CHECK(load(&c));
  policy_mem_t m;
  policy_mem_init(&m);
  ue_snap_t s = snap_degraded();

  decision_t d = decide_any(&c, &s, &m);
  CHECK(d.action == DEC_STAY);
  CHECK(strcmp(d.rule, "degradation") == 0); /* the log shows the count */
  CHECK(strstr(d.reason, "1 of 2") != NULL);
  next_window(&s, true, -95);
  d = decide_any(&c, &s, &m);
  CHECK(d.action == DEC_MOVE);
  CHECK(d.target_di == 1);
  CHECK(d.cause == CAUSE_DEGRADATION);
  CHECK(strcmp(d.rule, "degradation") == 0);
}

/* UL SNR at or above the threshold: never a move (the measured "fine" range, 12.3 dB at -55 dBFS) */
static void test_deg_ul_fine(void)
{
  decide_cfg_t c;
  env_clear();
  CHECK(load(&c));
  policy_mem_t m;
  policy_mem_init(&m);
  ue_snap_t s = snap_degraded();
  s.ul_snr_db = 12.3;
  for (int i = 0; i < 20; i++) {
    decision_t const d = decide_any(&c, &s, &m);
    CHECK(d.action == DEC_STAY);
    CHECK(strcmp(d.rule, "coverage") == 0); /* the degradation rule stays out of the log */
    next_window(&s, true, -95);
  }
  s.ul_snr_db = 10.0; /* "below" is strict */
  CHECK(decide_any(&c, &s, &m).action == DEC_STAY);
  next_window(&s, true, -95);
  CHECK(decide_any(&c, &s, &m).action == DEC_STAY);
}

/* One good window between two bad ones starts the count again */
static void test_deg_interrupted(void)
{
  decide_cfg_t c;
  env_clear();
  CHECK(load(&c));
  policy_mem_t m;
  policy_mem_init(&m);
  ue_snap_t s = snap_degraded();
  CHECK(decide_any(&c, &s, &m).action == DEC_STAY); /* 1 of 2 */
  next_window(&s, true, -95);
  s.ul_snr_db = 15.0;
  CHECK(decide_any(&c, &s, &m).action == DEC_STAY); /* reset */
  next_window(&s, true, -95);
  s.ul_snr_db = 8.0;
  CHECK(decide_any(&c, &s, &m).action == DEC_STAY); /* 1 of 2 */
  next_window(&s, true, -95);
  CHECK(decide_any(&c, &s, &m).action == DEC_MOVE);
}

/* Target check: no move to a DU that is too weak (DL), without a neighbour, or with an old report */
static void test_deg_target(void)
{
  decide_cfg_t c;
  env_clear();
  CHECK(load(&c));
  policy_mem_t m;

  /* DU2 7 dB weaker > limit 6 dB: stay; 6 dB: move */
  policy_mem_init(&m);
  ue_snap_t s = snap_degraded();
  s.nb_rsrp_dbm = -97;
  for (int i = 0; i < 5; i++) {
    decision_t const d = decide_any(&c, &s, &m);
    CHECK(d.action == DEC_STAY);
    if (i >= 1)
      CHECK(strstr(d.reason, "limit") != NULL);
    next_window(&s, true, -97);
  }
  policy_mem_init(&m);
  s = snap_degraded();
  s.nb_rsrp_dbm = -96;
  CHECK(decide_any(&c, &s, &m).action == DEC_STAY);
  next_window(&s, true, -96);
  CHECK(decide_any(&c, &s, &m).action == DEC_MOVE);

  /* no neighbour in the report */
  policy_mem_init(&m);
  s = snap_degraded();
  s.has_nb = false;
  s.nb_di = -1;
  for (int i = 0; i < 4; i++) {
    CHECK(decide_any(&c, &s, &m).action == DEC_STAY);
    s.now_us += 1000000LL;
    s.nb_t_us = s.srv_t_us = s.now_us - 300000;
  }

  /* last report older than cov_max_age_s (2 s) */
  policy_mem_init(&m);
  s = snap_degraded();
  s.nb_t_us = s.srv_t_us = s.now_us - 3000000;
  CHECK(decide_any(&c, &s, &m).action == DEC_STAY);
  s.now_us += 1000000LL;
  decision_t const d = decide_any(&c, &s, &m);
  CHECK(d.action == DEC_STAY);
  CHECK(strstr(d.reason, "too old") != NULL);
}

/* Coverage first: neighbour 10 dB stronger and UL SNR low -> the move has cause coverage */
static void test_deg_coverage_first(void)
{
  decide_cfg_t c;
  env_clear();
  CHECK(load(&c));
  policy_mem_t m;
  policy_mem_init(&m);
  ue_snap_t s = snap_strong_neighbour(); /* DU2 -80 dBm, 10 dB stronger */
  s.ul_snr_db = 5.0;
  CHECK(decide_any(&c, &s, &m).action == DEC_STAY);
  next_window(&s, true, -80);
  decision_t const d = decide_any(&c, &s, &m);
  CHECK(d.action == DEC_MOVE);
  CHECK(d.cause == CAUSE_COVERAGE);
}

/* After a degradation move DU1 -> DU2: DU1 is 5 dB stronger, but the coverage rule must not move the UE back
 * for deg_block_s (300 s). Bad UL on DU2 too: no move back to DU1 either. After 300 s: coverage moves back. */
static void test_deg_block(void)
{
  decide_cfg_t c;
  env_clear();
  CHECK(load(&c));
  policy_mem_t m;
  policy_mem_init(&m);
  ue_snap_t s = snap_degraded();
  CHECK(decide_any(&c, &s, &m).action == DEC_STAY);
  next_window(&s, true, -95);
  CHECK(decide_any(&c, &s, &m).action == DEC_MOVE);
  int64_t const t_move = s.now_us;

  /* the handover is done: on DU2, DU1 is the neighbour, 5 dB stronger; no UL data on DU2 yet */
  s.serving_di = 1;
  s.s_on_du = 0;
  s.nb_di = 0;
  s.ul_snr_db = s.ul_mcs = NAN;
  for (int i = 0; i < 50; i++) {
    next_window(&s, true, -85); /* serving -90, DU1 -85: +5 dB */
    s.s_on_du++;
    decision_t const d = decide_any(&c, &s, &m);
    CHECK(d.action == DEC_STAY);
    if (i >= 2)
      CHECK(strstr(d.reason, "degraded") != NULL);
  }
  /* bad UL on DU2 as well: the degradation rule must not send the UE back to the blocked DU1 */
  s.ul_snr_db = 7.0;
  for (int i = 0; i < 3; i++) {
    next_window(&s, true, -85);
    CHECK(decide_any(&c, &s, &m).action == DEC_STAY);
  }
  s.ul_snr_db = NAN;
  /* block over (300 s after the move): the coverage rule moves the UE back */
  while (s.now_us < t_move + 300 * 1000000LL) {
    next_window(&s, true, -85);
    CHECK(decide_any(&c, &s, &m).action == DEC_STAY || s.now_us >= t_move + 300 * 1000000LL);
  }
  decision_t const d = decide_any(&c, &s, &m);
  CHECK(d.action == DEC_MOVE);
  CHECK(d.cause == CAUSE_COVERAGE);
  CHECK(d.target_di == 0);
}

static void test_stability(void)
{
  decide_cfg_t c;
  env_clear();
  CHECK(load(&c));
  stab_mem_t m;
  stab_init(&m);
  ue_snap_t s = snap_strong_neighbour();

  CHECK(stab_check(&m, &c, &s, 1) == NULL);

  s.ho_pending = true;
  CHECK(stab_check(&m, &c, &s, 1) != NULL);
  s.ho_pending = false;

  s.s_on_du = 9; /* hold 10 s */
  CHECK(stab_check(&m, &c, &s, 1) != NULL);
  s.s_on_du = 10;
  CHECK(stab_check(&m, &c, &s, 1) == NULL);

  /* a confirmed handover blocks nothing */
  stab_note_outcome(&m, &c, false, 1, s.now_us - 5000000);
  CHECK(stab_check(&m, &c, &s, 1) == NULL);

  /* a NOT confirmed handover to DU2 blocks DU2 for 30 s from its end, not DU1 */
  int64_t const t_fail = s.now_us;
  stab_note_outcome(&m, &c, true, 1, t_fail);
  CHECK(stab_check(&m, &c, &s, 1) != NULL);
  CHECK(stab_check(&m, &c, &s, 0) == NULL);
  s.now_us = t_fail + 29 * 1000000LL;
  CHECK(stab_check(&m, &c, &s, 1) != NULL);
  s.now_us = t_fail + 30 * 1000000LL;
  CHECK(stab_check(&m, &c, &s, 1) == NULL);

  /* the same outcome seen again (every window until the next request) does not block again */
  stab_note_outcome(&m, &c, true, 1, t_fail);
  CHECK(stab_check(&m, &c, &s, 1) == NULL);
}

/* ---- load rule (S3) ---- */

/* UE2 on DU1 (full: 90 % UL PRB), UL buffer 120 kB, UL radio fine; DU2 4 dB weaker and empty */
static ue_snap_t snap_loaded(void)
{
  ue_snap_t s = snap_strong_neighbour();
  s.nb_rsrp_dbm = -94; /* serving -90: DU2 4 dB weaker, no coverage move */
  s.active = true;
  s.ul_snr_db = 20.0;
  s.ul_mcs = 16.0;
  s.ul_buf_kb = 120.0;
  s.cell[0].prb_ul = 90.0;
  s.cell[0].ul_mbps = 20.0;
  s.cell[1].prb_ul = 5.0;
  s.cell[1].ul_mbps = 0.0;
  return s;
}

/* Next window with a new report: DU2 4 dB weaker (or as nb) */
static void next_loaded(ue_snap_t* s) { next_window(s, true, s->nb_rsrp_dbm); }

/* Settings with load moves on (mode mlb) */
static void load_mlb(decide_cfg_t* c)
{
  env_clear();
  env_set(LOAD_MOVES_ENV, "1");
  CHECK(load(c));
  CHECK(c->load_moves);
  env_clear();
}

/* Run the rule until it moves; returns the window count (0 = no move in 10 windows) */
static int windows_to_move(decide_cfg_t const* c, ue_snap_t* s, policy_mem_t* m, decision_t* d)
{
  for (int w = 1; w <= 10; w++) {
    *d = decide_any(c, s, m);
    if (d->action == DEC_MOVE)
      return w;
    next_loaded(s);
  }
  return 0;
}

static void test_load_move(void)
{
  decide_cfg_t c;
  load_mlb(&c);
  policy_mem_t m;
  policy_mem_init(&m);
  ue_snap_t s = snap_loaded();
  decision_t d;
  CHECK(windows_to_move(&c, &s, &m, &d) == 3);
  CHECK(d.target_di == 1);
  CHECK(d.cause == CAUSE_LOAD);
  CHECK(strcmp(d.rule, "load") == 0);
  CHECK(m.load_from_di == 0 && m.load_to_di == 1);
  CHECK(m.load_gap_db == 4.0);
  CHECK(m.load_total_before == 20.0);
}

/* Each missing condition: no load move */
static void test_load_conditions(void)
{
  decide_cfg_t c;
  load_mlb(&c);
  for (int k = 0; k < 7; k++) {
    policy_mem_t m;
    policy_mem_init(&m);
    ue_snap_t s = snap_loaded();
    switch (k) {
    case 0: s.ul_buf_kb = 30.0; break;        /* served (cal3: <= about 30 kB on a full cell) */
    case 1: s.ul_snr_db = 8.0; break;         /* radio problem: degradation rule, not load */
    case 2: s.cell[0].prb_ul = 50.0; break;   /* serving cell not full */
    case 3: s.nb_rsrp_dbm = -96; break;       /* neighbour 6 dB weaker (limit 4) */
    case 4: s.cell[1].prb_ul = 60.0; break;   /* neighbour busy */
    case 5: s.cell[1].ul_buf_kb_max = 80.0; break; /* a UE on the neighbour is not served */
    case 6: s.has_nb = false; break;          /* no neighbour reported */
    }
    decision_t d;
    int const w = windows_to_move(&c, &s, &m, &d);
    CHECK(w == 0 || d.cause != CAUSE_LOAD);  /* case 1: the degradation rule moves, not the load rule */
    CHECK(k != 1 || (w > 0 && d.cause == CAUSE_DEGRADATION));
  }
  /* load rule off (mode decide-base): no move */
  env_set(LOAD_ENV, "0");
  CHECK(load(&c));
  CHECK(!c.load_on);
  policy_mem_t m;
  policy_mem_init(&m);
  ue_snap_t s = snap_loaded();
  decision_t d;
  CHECK(windows_to_move(&c, &s, &m, &d) == 0);
  env_clear();
}

/* After the move: on DU2 from the next windows on. now DU1 is 4 dB stronger. */
static void arrive(ue_snap_t* s)
{
  s->serving_di = 1;
  s->nb_di = 0;
  s->s_on_du = 1;
  s->srv_rsrp_dbm = -94;
  s->nb_rsrp_dbm = -90;
  s->ul_buf_kb = NAN; /* cleared after the handover */
}

static void next_on_du2(ue_snap_t* s)
{
  s->now_us += 1000000LL;
  s->srv_t_us = s->nb_t_us = s->now_us - 300000;
  s->srv_rsrp_dbm = -94;
  s->nb_rsrp_dbm = -90;
  s->s_on_du++;
}

/* Good result: kept; the coverage rule does not move the UE back at +4 dB (offset 4 + margin 3 = 7) */
static void test_load_keep(void)
{
  decide_cfg_t c;
  load_mlb(&c);
  policy_mem_t m;
  policy_mem_init(&m);
  ue_snap_t s = snap_loaded();
  decision_t d;
  CHECK(windows_to_move(&c, &s, &m, &d) == 3);
  arrive(&s);
  s.ul_buf_kb = 10.0;
  s.cell[0].ul_mbps = 12.0;
  s.cell[1].ul_mbps = 10.0; /* total 22 >= 20 */
  for (int w = 0; w < 30; w++) {
    d = decide_any(&c, &s, &m);
    CHECK(d.action == DEC_STAY);
    next_on_du2(&s);
  }
  CHECK(m.load_verified);
  /* DU1 7 dB stronger: now the coverage rule moves the UE back */
  for (int w = 0; w < 3; w++) {
    s.now_us += 1000000LL;
    s.srv_t_us = s.nb_t_us = s.now_us - 300000;
    s.nb_rsrp_dbm = -87;
    d = decide_any(&c, &s, &m);
  }
  CHECK(d.action == DEC_MOVE && d.cause == CAUSE_COVERAGE && d.target_di == 0);
}

/* Bad result (UL total fell): undo after load_verify_s, repeated until back, then load moves blocked */
static void test_load_undo(void)
{
  decide_cfg_t c;
  load_mlb(&c);
  policy_mem_t m;
  policy_mem_init(&m);
  ue_snap_t s = snap_loaded();
  decision_t d;
  CHECK(windows_to_move(&c, &s, &m, &d) == 3);
  arrive(&s);
  s.ul_buf_kb = 10.0;
  s.cell[0].ul_mbps = 10.0;
  s.cell[1].ul_mbps = 4.0; /* total 14 < 20 * 0.9 */
  int undo_at = 0;
  for (int w = 1; w <= 10 && undo_at == 0; w++) {
    d = decide_any(&c, &s, &m);
    if (d.action == DEC_MOVE)
      undo_at = (int)s.s_on_du;
    else
      next_on_du2(&s);
  }
  CHECK(undo_at == 6);
  CHECK(d.cause == CAUSE_LOAD_UNDO && d.target_di == 0);
  /* the undo waits for the handover: repeated in the next window */
  next_on_du2(&s);
  d = decide_any(&c, &s, &m);
  CHECK(d.action == DEC_MOVE && d.cause == CAUSE_LOAD_UNDO);
  /* back on DU1, still not served: no new load move for load_block_s */
  ue_snap_t b = snap_loaded();
  b.now_us = s.now_us + 1000000LL;
  b.srv_t_us = b.nb_t_us = b.now_us - 300000;
  for (int w = 0; w < 20; w++) {
    d = decide_any(&c, &b, &m);
    CHECK(d.action == DEC_STAY);
    next_loaded(&b);
  }
  CHECK(strstr(d.reason, "blocked") != NULL);
  b.now_us += 300 * 1000000LL;
  b.srv_t_us = b.nb_t_us = b.now_us - 300000;
  CHECK(windows_to_move(&c, &b, &m, &d) == 3);
}

/* Undo also when the UE is still not served on the new DU */
static void test_load_undo_not_served(void)
{
  decide_cfg_t c;
  load_mlb(&c);
  policy_mem_t m;
  policy_mem_init(&m);
  ue_snap_t s = snap_loaded();
  decision_t d;
  CHECK(windows_to_move(&c, &s, &m, &d) == 3);
  arrive(&s);
  s.ul_buf_kb = 200.0;
  s.cell[0].ul_mbps = 15.0;
  s.cell[1].ul_mbps = 8.0;
  for (int w = 0; w < 6; w++) {
    d = decide_any(&c, &s, &m);
    next_on_du2(&s);
  }
  CHECK(d.action == DEC_MOVE && d.cause == CAUSE_LOAD_UNDO);
}

/* The handover of a load move does not happen: after hold_s the rule forgets it and may try again */
static void test_load_no_handover(void)
{
  decide_cfg_t c;
  load_mlb(&c);
  policy_mem_t m;
  policy_mem_init(&m);
  ue_snap_t s = snap_loaded();
  decision_t d;
  CHECK(windows_to_move(&c, &s, &m, &d) == 3);
  next_loaded(&s);
  d = decide_any(&c, &s, &m);
  CHECK(d.action == DEC_STAY && strstr(d.reason, "waiting") != NULL);
  for (int w = 0; w < 12; w++)
    next_loaded(&s);
  CHECK(windows_to_move(&c, &s, &m, &d) == 3);
}

/* Default (load moves off): the load problem is reported, never a move */
static void test_load_report_only(void)
{
  decide_cfg_t c;
  env_clear();
  CHECK(load(&c));
  CHECK(!c.load_moves);
  policy_mem_t m;
  policy_mem_init(&m);
  ue_snap_t s = snap_loaded();
  decision_t d;
  CHECK(windows_to_move(&c, &s, &m, &d) == 0);
  CHECK(strcmp(d.rule, "load") == 0);
  CHECK(strstr(d.reason, "no co-channel load move") != NULL);
}

/* The undo ignores the hold, but not a pending handover */
static void test_stab_undo(void)
{
  stab_mem_t m;
  stab_init(&m);
  ue_snap_t s = snap_loaded();
  s.s_on_du = 6;
  decide_cfg_t c;
  env_clear();
  CHECK(load(&c));
  CHECK(stab_check(&m, &c, &s, 0) != NULL); /* hold 10 s */
  CHECK(stab_check_undo(&m, &s, 0) == NULL);
  s.ho_pending = true;
  CHECK(stab_check_undo(&m, &s, 0) != NULL);
}

int main(void)
{
  test_cfg_defaults();
  test_cfg_env();
  test_cfg_invalid();
  test_coverage_move();
  test_coverage_margin();
  test_coverage_crossing();
  test_coverage_interrupted();
  test_coverage_old_report();
  test_coverage_no_data();
  test_coverage_one_report();
  test_deg_move();
  test_deg_ul_fine();
  test_deg_interrupted();
  test_deg_target();
  test_deg_coverage_first();
  test_deg_block();
  test_stability();
  test_load_move();
  test_load_conditions();
  test_load_keep();
  test_load_undo();
  test_load_undo_not_served();
  test_load_no_handover();
  test_stab_undo();
  test_load_report_only();
  printf("%d checks, %d failed\n", g_checks, g_fails);
  return g_fails == 0 ? 0 : 1;
}
