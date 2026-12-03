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

  char line[200];
  decide_cfg_print(&c, line, sizeof(line));
  CHECK(strcmp(line, "cov_margin_db=3 cov_max_age_s=2 cov_reports=2 hold_s=10 fail_block_s=30") == 0);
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
      {HOLD_S_ENV, "nan"},        {FAIL_BLOCK_S_ENV, "1e9"},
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
  test_stability();
  printf("%d checks, %d failed\n", g_checks, g_fails);
  return g_fails == 0 ? 0 : 1;
}
