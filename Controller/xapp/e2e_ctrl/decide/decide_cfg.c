/* decide/decide_cfg.c - settings of the decide step. See decide_cfg.h. */
#include "decide/decide_cfg.h"

#include <errno.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

#include "config.h"

/* Variable name: if set, a number in [lo, hi] (integer if want_int), else an error */
static bool read_num(decide_env_fn get, char const* name, double lo, double hi, bool want_int, double* out, char* err,
                     size_t err_len)
{
  char const* s = get(name);
  if (s == NULL || s[0] == '\0')
    return true; /* not set: keep the start value */
  char* end = NULL;
  errno = 0;
  double const v = strtod(s, &end);
  if (errno != 0 || end == s || *end != '\0' || !isfinite(v)) {
    snprintf(err, err_len, "%s=\"%s\" is not a number", name, s);
    return false;
  }
  if (v < lo || v > hi) {
    snprintf(err, err_len, "%s=%s is out of the limits [%g, %g]", name, s, lo, hi);
    return false;
  }
  if (want_int && v != floor(v)) {
    snprintf(err, err_len, "%s=%s is not an integer", name, s);
    return false;
  }
  *out = v;
  return true;
}

bool decide_cfg_load(decide_cfg_t* c, decide_env_fn get, char* err, size_t err_len)
{
  c->cov_margin_db = COV_MARGIN_DB_DEFAULT;
  c->cov_max_age_s = COV_MAX_AGE_S_DEFAULT;
  c->cov_reports = COV_REPORTS_DEFAULT;
  c->hold_s = HOLD_S_DEFAULT;
  c->fail_block_s = FAIL_BLOCK_S_DEFAULT;
  c->deg_ul_snr_db = DEG_UL_SNR_DB_DEFAULT;
  c->deg_windows = DEG_WINDOWS_DEFAULT;
  c->deg_max_gap_db = DEG_MAX_GAP_DB_DEFAULT;
  c->deg_block_s = DEG_BLOCK_S_DEFAULT;

  double reports = c->cov_reports;
  double windows = c->deg_windows;
  bool const ok = read_num(get, COV_MARGIN_DB_ENV, 0, 30, false, &c->cov_margin_db, err, err_len)
                  && read_num(get, COV_MAX_AGE_S_ENV, 0.1, 10, false, &c->cov_max_age_s, err, err_len)
                  && read_num(get, COV_REPORTS_ENV, 1, 10, true, &reports, err, err_len)
                  && read_num(get, HOLD_S_ENV, 0, 300, false, &c->hold_s, err, err_len)
                  && read_num(get, FAIL_BLOCK_S_ENV, 0, 600, false, &c->fail_block_s, err, err_len)
                  && read_num(get, DEG_UL_SNR_DB_ENV, -10, 40, false, &c->deg_ul_snr_db, err, err_len)
                  && read_num(get, DEG_WINDOWS_ENV, 1, 10, true, &windows, err, err_len)
                  && read_num(get, DEG_MAX_GAP_DB_ENV, 0, 30, false, &c->deg_max_gap_db, err, err_len)
                  && read_num(get, DEG_BLOCK_S_ENV, 0, 600, false, &c->deg_block_s, err, err_len);
  c->cov_reports = (unsigned)reports;
  c->deg_windows = (unsigned)windows;
  return ok;
}

void decide_cfg_print(decide_cfg_t const* c, char* out, size_t len)
{
  snprintf(out, len,
           "cov_margin_db=%g cov_max_age_s=%g cov_reports=%u hold_s=%g fail_block_s=%g deg_ul_snr_db=%g deg_windows=%u "
           "deg_max_gap_db=%g deg_block_s=%g",
           c->cov_margin_db, c->cov_max_age_s, c->cov_reports, c->hold_s, c->fail_block_s, c->deg_ul_snr_db,
           c->deg_windows, c->deg_max_gap_db, c->deg_block_s);
}
