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

static void test_policy_skeleton(void)
{
  decide_cfg_t c;
  env_clear();
  CHECK(load(&c));
  policy_mem_t m;
  policy_mem_init(&m);
  ue_snap_t const s = snap_strong_neighbour();
  for (int i = 0; i < 5; i++) {
    decision_t const d = policy_decide(&c, &s, &m);
    CHECK(d.action == DEC_STAY);
    CHECK(d.target_di == -1);
    CHECK(d.cause == CAUSE_NONE);
    CHECK(strcmp(d.rule, "none") == 0);
    CHECK(strchr(d.reason, ',') == NULL); /* CSV field */
  }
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
  test_policy_skeleton();
  test_stability();
  printf("%d checks, %d failed\n", g_checks, g_fails);
  return g_fails == 0 ? 0 : 1;
}
