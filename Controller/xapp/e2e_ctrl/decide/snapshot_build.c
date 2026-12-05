/* decide/snapshot_build.c - fill a snapshot from the state modules. See snapshot_build.h. */
#include "decide/snapshot_build.h"

#include <math.h>
#include <string.h>

#include "act/act.h"
#include "state/cell_view.h"
#include "state/cu_table.h"
#include "state/median.h"

static double med_or_nan(med_t const* m)
{
  double v;
  return med_get(m, &v) ? v : NAN;
}

/* DU index of the cell with this PCI, or -1 */
static int du_of_pci(ran_nodes_t const* ran, uint16_t pci)
{
  for (size_t di = 0; di < ran->n_du; di++)
    if (ran->du[di].has_cell && ran->du[di].pci == pci)
      return (int)di;
  return -1;
}

/* Measurement part: serving RSRP and the strongest neighbour that is the cell of another known DU */
static void meas(ue_snap_t* s, ran_nodes_t const* ran, cu_meas_t const* m)
{
  s->has_srv = m->has_srv;
  s->srv_rsrp_dbm = m->srv.rsrp_dbm;
  s->srv_t_us = m->srv_t_us;
  s->nb_known = m->nb_known;
  s->nb_t_us = m->nb_t_us;
  s->n_reports = m->n_reports;
  s->has_nb = false;
  s->nb_di = -1;
  for (size_t i = 0; i < m->n_nb; i++) { /* strongest first */
    int const di = du_of_pci(ran, m->nb[i].pci);
    if (di >= 0 && di != s->serving_di) {
      s->has_nb = true;
      s->nb_di = di;
      s->nb_rsrp_dbm = m->nb[i].rsrp_dbm;
      break;
    }
  }
}

static void add_max(double* to, med_t const* m)
{
  double const v = med_or_nan(m);
  if (isfinite(v) && v > *to)
    *to = v;
}

/* Load signals per cell from all UEs in the view that are served by that DU */
static void cell_load(ue_snap_t* s)
{
  for (size_t i = 0; i < MAX_UE; i++) {
    ue_view_t const* u = ue_view_slot(i);
    if (!u->used || u->serving_di < 0 || (size_t)u->serving_di >= s->n_du)
      continue;
    cell_snap_t* c = &s->cell[u->serving_di];
    double const dl = med_or_nan(&u->dl_mbps), ul = med_or_nan(&u->ul_mbps);
    if (isfinite(dl))
      c->dl_mbps += dl;
    if (isfinite(ul))
      c->ul_mbps += ul;
    add_max(&c->ul_buf_kb_max, &u->ul_buf_kb);
    add_max(&c->ul_retx_pct_max, &u->ul_retx_pct);
    add_max(&c->dl_hol_ms_max, &u->dl_hol_ms);
  }
}

void snapshot_build(ue_snap_t* s, ran_nodes_t const* ran, ue_view_t const* v, int64_t now_us)
{
  memset(s, 0, sizeof(*s));
  s->now_us = now_us;
  s->cu_ue_id = v->cu_ue_id;
  s->serving_di = v->serving_di;
  s->s_on_du = v->win_on_du;
  s->active = v->active;
  s->ho_pending = act_status(v->cu_ue_id).outcome == ACT_PENDING;

  s->nb_di = -1;
  cu_ue_t const* cu = cu_table_find(v->cu_ue_id);
  if (cu != NULL)
    meas(s, ran, &cu->meas);

  s->dl_mcs = med_or_nan(&v->dl_mcs);
  s->dl_bler = med_or_nan(&v->dl_bler);
  s->dl_mbps = med_or_nan(&v->dl_mbps);
  s->ul_mbps = med_or_nan(&v->ul_mbps);
  s->ul_mcs = med_or_nan(&v->ul_mcs);
  s->ul_snr_db = med_or_nan(&v->ul_snr);
  s->ul_buf_kb = med_or_nan(&v->ul_buf_kb);
  s->phr_db = med_or_nan(&v->phr_db);
  s->dl_retx_pct = med_or_nan(&v->dl_retx_pct);
  s->ul_retx_pct = med_or_nan(&v->ul_retx_pct);
  s->dl_hol_ms = med_or_nan(&v->dl_hol_ms);
  s->dl_buf_kb = med_or_nan(&v->dl_buf_kb);
  s->rlc_delay_ms = med_or_nan(&v->rlc_delay_ms);

  s->n_du = ran->n_du;
  for (size_t di = 0; di < ran->n_du; di++) {
    cell_t const* c = cell_view_get(di);
    s->cell[di].prb_dl = med_or_nan(&c->prb_dl);
    s->cell[di].prb_ul = med_or_nan(&c->prb_ul);
    s->cell[di].n_ue = c->n_ue;
  }
  cell_load(s);
}
