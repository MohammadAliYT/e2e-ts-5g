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
  c->load_on = LOAD_DEFAULT;
  c->load_moves = LOAD_MOVES_DEFAULT;
  c->load_buf_kb = LOAD_BUF_KB_DEFAULT;
  c->load_windows = LOAD_WINDOWS_DEFAULT;
  c->load_srv_prb = LOAD_SRV_PRB_DEFAULT;
  c->load_tgt_prb = LOAD_TGT_PRB_DEFAULT;
  c->load_max_gap_db = LOAD_MAX_GAP_DB_DEFAULT;
  c->load_verify_s = LOAD_VERIFY_S_DEFAULT;
  c->load_verify_drop = LOAD_VERIFY_DROP_DEFAULT;
  c->load_block_s = LOAD_BLOCK_S_DEFAULT;

  double reports = c->cov_reports;
  double windows = c->deg_windows;
  double load_on = c->load_on ? 1 : 0;
  double load_moves = c->load_moves ? 1 : 0;
  double load_windows = c->load_windows;
  bool const ok = read_num(get, COV_MARGIN_DB_ENV, 0, 30, false, &c->cov_margin_db, err, err_len)
                  && read_num(get, COV_MAX_AGE_S_ENV, 0.1, 10, false, &c->cov_max_age_s, err, err_len)
                  && read_num(get, COV_REPORTS_ENV, 1, 10, true, &reports, err, err_len)
                  && read_num(get, HOLD_S_ENV, 0, 300, false, &c->hold_s, err, err_len)
                  && read_num(get, FAIL_BLOCK_S_ENV, 0, 600, false, &c->fail_block_s, err, err_len)
                  && read_num(get, DEG_UL_SNR_DB_ENV, -10, 40, false, &c->deg_ul_snr_db, err, err_len)
                  && read_num(get, DEG_WINDOWS_ENV, 1, 10, true, &windows, err, err_len)
                  && read_num(get, DEG_MAX_GAP_DB_ENV, 0, 30, false, &c->deg_max_gap_db, err, err_len)
                  && read_num(get, DEG_BLOCK_S_ENV, 0, 600, false, &c->deg_block_s, err, err_len)
                  && read_num(get, LOAD_ENV, 0, 1, true, &load_on, err, err_len)
                  && read_num(get, LOAD_MOVES_ENV, 0, 1, true, &load_moves, err, err_len)
                  && read_num(get, LOAD_BUF_KB_ENV, 1, 10000, false, &c->load_buf_kb, err, err_len)
                  && read_num(get, LOAD_WINDOWS_ENV, 1, 10, true, &load_windows, err, err_len)
                  && read_num(get, LOAD_SRV_PRB_ENV, 0, 100, false, &c->load_srv_prb, err, err_len)
                  && read_num(get, LOAD_TGT_PRB_ENV, 0, 100, false, &c->load_tgt_prb, err, err_len)
                  && read_num(get, LOAD_MAX_GAP_DB_ENV, 0, 30, false, &c->load_max_gap_db, err, err_len)
                  && read_num(get, LOAD_VERIFY_S_ENV, 1, 60, false, &c->load_verify_s, err, err_len)
                  && read_num(get, LOAD_VERIFY_DROP_ENV, 0, 1, false, &c->load_verify_drop, err, err_len)
                  && read_num(get, LOAD_BLOCK_S_ENV, 0, 3600, false, &c->load_block_s, err, err_len);
  c->cov_reports = (unsigned)reports;
  c->deg_windows = (unsigned)windows;
  c->load_on = load_on != 0;
  c->load_moves = load_moves != 0;
  c->load_windows = (unsigned)load_windows;
  return ok;
}

void decide_cfg_print(decide_cfg_t const* c, char* out, size_t len)
{
  snprintf(out, len,
           "cov_margin_db=%g cov_max_age_s=%g cov_reports=%u hold_s=%g fail_block_s=%g deg_ul_snr_db=%g deg_windows=%u "
           "deg_max_gap_db=%g deg_block_s=%g load=%d load_moves=%d load_buf_kb=%g load_windows=%u load_srv_prb=%g "
           "load_tgt_prb=%g load_max_gap_db=%g load_verify_s=%g load_verify_drop=%g load_block_s=%g",
           c->cov_margin_db, c->cov_max_age_s, c->cov_reports, c->hold_s, c->fail_block_s, c->deg_ul_snr_db,
           c->deg_windows, c->deg_max_gap_db, c->deg_block_s, c->load_on ? 1 : 0, c->load_moves ? 1 : 0, c->load_buf_kb, c->load_windows,
           c->load_srv_prb, c->load_tgt_prb, c->load_max_gap_db, c->load_verify_s, c->load_verify_drop,
           c->load_block_s);
}
