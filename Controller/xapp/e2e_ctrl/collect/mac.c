/* collect/mac.c - MAC service model reports -> UE table. See mac.h. */
#include "collect/mac.h"

#include <stdint.h>

#include "output/raw_csv.h"
#include "state/ue_table.h"
#include "util/time_now_us.h"

/* Change of a cumulative counter. A smaller value means a reset (new MAC entity): no change counted. */
static uint32_t delta(uint32_t now, uint32_t last) { return now >= last ? now - last : 0; }

/* OAI w46 ran_func_mac.c: bsr = estimated_ul_buffer - sched_ul_bytes as uint32_t. When more bytes are
 * scheduled than estimated, the difference wraps to a value near 2^32 (seen: 4294966816 = -480).
 * Such a value means "nothing waits": 0. */
static uint32_t ul_buf_bytes(uint32_t bsr) { return bsr > (uint32_t)INT32_MAX ? 0 : bsr; }

/* HARQ counters: PRBs, PRBs of retransmissions, errors (index 4 = errors, ran_func_mac.c) */
static void harq(ue_t* u, mac_ue_stats_impl_t const* s)
{
  uint32_t const dl_err = s->dl_harq[4], ul_err = s->ul_harq[4];
  if (u->mac_init) {
    u->w_dl_prb += delta(s->dl_aggr_prb, u->last_dl_prb);
    u->w_ul_prb += delta(s->ul_aggr_prb, u->last_ul_prb);
    u->w_dl_retx_prb += delta(s->dl_aggr_retx_prb, u->last_dl_retx_prb);
    u->w_ul_retx_prb += delta(s->ul_aggr_retx_prb, u->last_ul_retx_prb);
    u->w_dl_err += delta(dl_err, u->last_dl_err);
    u->w_ul_err += delta(ul_err, u->last_ul_err);
  }
  u->mac_init = true;
  u->last_dl_prb = s->dl_aggr_prb;
  u->last_ul_prb = s->ul_aggr_prb;
  u->last_dl_retx_prb = s->dl_aggr_retx_prb;
  u->last_ul_retx_prb = s->ul_aggr_retx_prb;
  u->last_dl_err = dl_err;
  u->last_ul_err = ul_err;
}

void collect_mac(size_t di, sm_ag_if_rd_t const* rd)
{
  if (rd->type != INDICATION_MSG_AGENT_IF_ANS_V0 || rd->ind.type != MAC_STATS_V0)
    return;

  mac_ind_msg_t const* m = &rd->ind.mac.msg;
  int64_t const now = time_now_us();

  ue_table_lock();
  for (uint32_t i = 0; i < m->len_ue_stats; i++) {
    mac_ue_stats_impl_t const* s = &m->ue_stats[i];
    raw_mac(di, now, m->tstamp, s);
    ue_t* u = ue_table_get(di, (uint16_t)s->rnti);
    if (u == NULL)
      continue;
    u->last_seen_us = now;
    u->w_dl_mcs += s->dl_mcs1;
    u->w_ul_mcs += s->ul_mcs1;
    u->w_dl_bler += s->dl_bler;
    u->w_ul_bler += s->ul_bler;
    u->w_pusch_snr += s->pusch_snr;
    u->w_pucch_snr += s->pucch_snr;
    uint32_t const buf = ul_buf_bytes(s->bsr);
    u->w_ul_buf_bytes_sum += buf;
    if (buf > u->w_ul_buf_bytes_max)
      u->w_ul_buf_bytes_max = buf;
    u->w_phr_sum += s->phr;
    harq(u, s);
    u->w_n_mac++;
  }
  ue_table_unlock();
}
