/* decide/decision_log.c - decision log CSV. See decision_log.h. */
#include "decide/decision_log.h"

#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "config.h"
#include "output/csv.h"

static FILE* g_f;

static const char COLUMNS[] =
    "t_unix,t_rel_s,cu_ue_id,du,s_on_du,active,"
    "srv_rsrp_dbm,srv_age_ms,nb_du,nb_rsrp_dbm,nb_age_ms,n_reports,"
    "dl_mcs_med,dl_bler_med,dl_mbps_med,ul_mbps_med,ul_mcs_med,ul_snr_med,"
    "srv_prb_dl_med,srv_prb_ul_med,nb_prb_dl_med,nb_prb_ul_med,"
    "ho_pending,policy,target_du,cause,rule,reason,blocked_by,action,sent,ho_state,"
    /* phase 4 load signals: this UE (medians), then the serving and the neighbour cell */
    "ul_buf_kb_med,phr_db_med,dl_retx_pct_med,ul_retx_pct_med,dl_hol_ms_med,dl_buf_kb_med,rlc_delay_ms_med,"
    "srv_dl_mbps,srv_ul_mbps,srv_ul_buf_kb_max,srv_ul_retx_pct_max,srv_dl_hol_ms_max,"
    "nb_dl_mbps,nb_ul_mbps,nb_ul_buf_kb_max,nb_ul_retx_pct_max,nb_dl_hol_ms_max\n";

/* Main CSV path "x.csv" -> "x_decide.csv"; without ".csv" -> append "_decide.csv" */
static void derive_path(char* out, size_t len)
{
  const char* env = getenv(DECIDE_CSV_PATH_ENV);
  if (env != NULL && env[0] != '\0') {
    snprintf(out, len, "%s", env);
    return;
  }
  const char* main_path = csv_path();
  size_t n = strlen(main_path);
  if (n >= 4 && strcmp(main_path + n - 4, ".csv") == 0)
    n -= 4;
  snprintf(out, len, "%.*s_decide.csv", (int)n, main_path);
}

void decision_log_open(decide_cfg_t const* cfg)
{
  char path[300];
  derive_path(path, sizeof(path));
  g_f = fopen(path, "w");
  if (g_f == NULL) {
    perror(path);
    exit(EXIT_FAILURE);
  }
  char line[200];
  decide_cfg_print(cfg, line, sizeof(line));
  fprintf(g_f, "# e2e_ctrl decision log\n# policy: %s\n# settings: %s\n# meas_rate_ref: %s\n", policy_name(), line,
          MEAS_RATE_REF);
  fputs(COLUMNS, g_f);
  fflush(g_f);
  printf("[e2e_ctrl] decision log: %s\n", path);
}

/* ",value" or just "," when there is no value */
static void num(FILE* f, double v, int decimals)
{
  fputc(',', f);
  if (isfinite(v))
    fprintf(f, "%.*f", decimals, v);
}

/* Load columns of one cell (empty if !ok) */
static void cell_cols(FILE* f, cell_snap_t const* c, bool ok)
{
  num(f, ok ? c->dl_mbps : NAN, 3);
  num(f, ok ? c->ul_mbps : NAN, 3);
  num(f, ok ? c->ul_buf_kb_max : NAN, 1);
  num(f, ok ? c->ul_retx_pct_max : NAN, 1);
  num(f, ok ? c->dl_hol_ms_max : NAN, 1);
}

static int64_t age_ms(int64_t now_us, int64_t t_us) { return (now_us - t_us) / 1000; }

void decision_log_write(int64_t t_s, int64_t t_rel, decision_row_t const* r)
{
  ue_snap_t const* s = &r->snap;
  decision_t const* d = &r->dec;
  FILE* f = g_f;

  fprintf(f, "%" PRId64 ",%" PRId64 ",%u,%d,%u,%d", t_s, t_rel, s->cu_ue_id, s->serving_di + 1, s->s_on_du,
          s->active ? 1 : 0);

  if (s->has_srv)
    fprintf(f, ",%d,%" PRId64, s->srv_rsrp_dbm, age_ms(s->now_us, s->srv_t_us));
  else
    fputs(",,", f);
  if (s->has_nb)
    fprintf(f, ",%d,%d", s->nb_di + 1, s->nb_rsrp_dbm);
  else
    fputs(",,", f);
  if (s->nb_known)
    fprintf(f, ",%" PRId64, age_ms(s->now_us, s->nb_t_us));
  else
    fputc(',', f);
  fprintf(f, ",%u", s->n_reports);

  num(f, s->dl_mcs, 1);
  num(f, s->dl_bler, 4);
  num(f, s->dl_mbps, 3);
  num(f, s->ul_mbps, 3);
  num(f, s->ul_mcs, 1);
  num(f, s->ul_snr_db, 1);
  num(f, s->cell[s->serving_di].prb_dl, 0);
  num(f, s->cell[s->serving_di].prb_ul, 0);
  num(f, s->has_nb ? s->cell[s->nb_di].prb_dl : NAN, 0);
  num(f, s->has_nb ? s->cell[s->nb_di].prb_ul : NAN, 0);

  bool const move = d->action == DEC_MOVE && r->blocked_by == NULL;
  fprintf(f, ",%d,%s,", s->ho_pending ? 1 : 0, dec_action_str(d->action));
  if (d->action == DEC_MOVE)
    fprintf(f, "%d", d->target_di + 1);
  fprintf(f, ",%s,%s,%s,%s,%s,%d,%s", dec_cause_str(d->cause), d->rule, d->reason,
          r->blocked_by != NULL ? r->blocked_by : "", move ? "MOVE" : "STAY", r->sent ? 1 : 0, r->ho_state);

  num(f, s->ul_buf_kb, 1);
  num(f, s->phr_db, 1);
  num(f, s->dl_retx_pct, 1);
  num(f, s->ul_retx_pct, 1);
  num(f, s->dl_hol_ms, 1);
  num(f, s->dl_buf_kb, 1);
  num(f, s->rlc_delay_ms, 1);
  cell_cols(f, &s->cell[s->serving_di], true);
  cell_cols(f, s->has_nb ? &s->cell[s->nb_di] : NULL, s->has_nb);
  fputc('\n', f);
}

void decision_log_flush(void)
{
  if (g_f != NULL)
    fflush(g_f);
}

void decision_log_close(void)
{
  if (g_f != NULL)
    fclose(g_f);
  g_f = NULL;
}
