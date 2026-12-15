/* output/raw_csv.c - the MAC and RLC reports as they arrive. See raw_csv.h. */
#include "output/raw_csv.h"

#include <inttypes.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>

#include "config.h"

#define RAW_BUF_BYTES (1u << 20)

static pthread_mutex_t g_mtx = PTHREAD_MUTEX_INITIALIZER;
static FILE* g_mac;
static FILE* g_rlc;

static FILE* open_one(char const* dir, char const* name, char const* header)
{
  char path[512];
  snprintf(path, sizeof(path), "%s/%s", dir, name);
  FILE* f = fopen(path, "w");
  if (f == NULL) {
    perror(path);
    exit(EXIT_FAILURE);
  }
  setvbuf(f, NULL, _IOFBF, RAW_BUF_BYTES);
  fputs(header, f);
  printf("[e2e_ctrl] raw reports: %s\n", path);
  return f;
}

void raw_open(void)
{
  char const* dir = getenv(RAW_DIR_ENV);
  if (dir == NULL || dir[0] == '\0')
    return;
  g_mac = open_one(dir, "mac_raw.csv",
                   "t_us,du,rnti,du_ts,frame,slot,dl_aggr_tbs,ul_aggr_tbs,dl_aggr_bytes_sdus,ul_aggr_bytes_sdus,"
                   "dl_curr_tbs,ul_curr_tbs,dl_sched_rb,ul_sched_rb,dl_aggr_prb,ul_aggr_prb,dl_aggr_retx_prb,"
                   "ul_aggr_retx_prb,dl_aggr_sdus,ul_aggr_sdus,dl_mcs1,ul_mcs1,dl_bler,ul_bler,pusch_snr,pucch_snr,"
                   "wb_cqi,bsr,phr,dl_harq0,dl_harq1,dl_harq2,dl_harq3,dl_harq4,ul_harq0,ul_harq1,ul_harq2,ul_harq3,"
                   "ul_harq4\n");
  g_rlc = open_one(dir, "rlc_raw.csv",
                   "t_us,du,rnti,rbid,mode,du_ts,txpdu_pkts,txpdu_bytes,txpdu_retx_pkts,txpdu_retx_bytes,"
                   "txpdu_dd_pkts,txbuf_occ_bytes,txbuf_occ_pkts,txsdu_pkts,txsdu_bytes,txsdu_wt_us,rxpdu_pkts,"
                   "rxpdu_bytes,rxpdu_dd_pkts,rxbuf_occ_bytes,rxsdu_pkts,rxsdu_bytes,rxsdu_dd_pkts\n");
}

void raw_mac(size_t di, int64_t t_us, int64_t du_ts, mac_ue_stats_impl_t const* s)
{
  pthread_mutex_lock(&g_mtx);
  if (g_mac == NULL) {
    pthread_mutex_unlock(&g_mtx);
    return;
  }
  fprintf(g_mac,
          "%" PRId64 ",%zu,%" PRIu32 ",%" PRId64 ",%u,%u,%" PRIu64 ",%" PRIu64 ",%" PRIu64 ",%" PRIu64 ",%" PRIu64
          ",%" PRIu64 ",%" PRIu64 ",%" PRIu64 ",%" PRIu32 ",%" PRIu32 ",%" PRIu32 ",%" PRIu32 ",%" PRIu32 ",%" PRIu32
          ",%u,%u,%.4f,%.4f,%.2f,%.2f,%u,%" PRIu32 ",%d",
          t_us, di + 1, s->rnti, du_ts, (unsigned)s->frame, (unsigned)s->slot, s->dl_aggr_tbs, s->ul_aggr_tbs,
          s->dl_aggr_bytes_sdus, s->ul_aggr_bytes_sdus, s->dl_curr_tbs, s->ul_curr_tbs, s->dl_sched_rb,
          s->ul_sched_rb, s->dl_aggr_prb, s->ul_aggr_prb, s->dl_aggr_retx_prb, s->ul_aggr_retx_prb,
          s->dl_aggr_sdus, s->ul_aggr_sdus, (unsigned)s->dl_mcs1, (unsigned)s->ul_mcs1, s->dl_bler, s->ul_bler,
          s->pusch_snr, s->pucch_snr, (unsigned)s->wb_cqi, s->bsr, (int)s->phr);
  for (int k = 0; k < 5; k++)
    fprintf(g_mac, ",%" PRIu32, s->dl_harq[k]);
  for (int k = 0; k < 5; k++)
    fprintf(g_mac, ",%" PRIu32, s->ul_harq[k]);
  fputc('\n', g_mac);
  pthread_mutex_unlock(&g_mtx);
}

void raw_rlc(size_t di, int64_t t_us, int64_t du_ts, rlc_radio_bearer_stats_t const* rb)
{
  pthread_mutex_lock(&g_mtx);
  if (g_rlc == NULL) {
    pthread_mutex_unlock(&g_mtx);
    return;
  }
  fprintf(g_rlc,
          "%" PRId64 ",%zu,%" PRIu32 ",%u,%u,%" PRId64 ",%" PRIu32 ",%" PRIu32 ",%" PRIu32 ",%" PRIu32 ",%" PRIu32
          ",%" PRIu32 ",%" PRIu32 ",%" PRIu32 ",%" PRIu64 ",%" PRIu32 ",%" PRIu32 ",%" PRIu32 ",%" PRIu32
          ",%" PRIu32 ",%" PRIu32 ",%" PRIu64 ",%" PRIu32 "\n",
          t_us, di + 1, rb->rnti, (unsigned)rb->rbid, (unsigned)rb->mode, du_ts, rb->txpdu_pkts, rb->txpdu_bytes,
          rb->txpdu_retx_pkts, rb->txpdu_retx_bytes, rb->txpdu_dd_pkts, rb->txbuf_occ_bytes, rb->txbuf_occ_pkts,
          rb->txsdu_pkts, rb->txsdu_bytes, rb->txsdu_wt_us, rb->rxpdu_pkts, rb->rxpdu_bytes, rb->rxpdu_dd_pkts,
          rb->rxbuf_occ_bytes, rb->rxsdu_pkts, rb->rxsdu_bytes, rb->rxsdu_dd_pkts);
  pthread_mutex_unlock(&g_mtx);
}

void raw_flush(void)
{
  pthread_mutex_lock(&g_mtx);
  if (g_mac != NULL) {
    fflush(g_mac);
    fflush(g_rlc);
  }
  pthread_mutex_unlock(&g_mtx);
}

void raw_close(void)
{
  pthread_mutex_lock(&g_mtx);
  if (g_mac != NULL)
    fclose(g_mac);
  if (g_rlc != NULL)
    fclose(g_rlc);
  g_mac = g_rlc = NULL;
  pthread_mutex_unlock(&g_mtx);
}
