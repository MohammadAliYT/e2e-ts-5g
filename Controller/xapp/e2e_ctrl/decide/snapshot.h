/* decide/snapshot.h - what the policy sees of one UE in one window: a copy, made under the lock.
 *
 * Pure data: the policy and the stability check read only this (no E2, no lock, no clock).
 * decide/snapshot_build.c fills it from the state modules. A value that is not known is NAN
 * (doubles) or has its has_ flag false.
 */
#ifndef E2E_CTRL_SNAPSHOT_H
#define E2E_CTRL_SNAPSHOT_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "config.h"

typedef struct {
  double prb_dl, prb_ul; /* median cell PRB use, % (state/cell_view.h) */
  uint32_t n_ue;         /* UEs that reported on this DU in the last window */
} cell_snap_t;

typedef struct {
  int64_t now_us;   /* time of the window close: the policy's only clock */
  uint32_t cu_ue_id;

  /* where the UE is (state/ue_view.h) */
  int serving_di;     /* 0 = DU1 */
  uint32_t s_on_du;   /* windows (about s) on the serving DU */
  bool active;
  bool ho_pending;    /* a handover request for this UE waits for its confirmation (act/act.h) */

  /* latest RRC measurement (state/cu_meas.h) */
  bool has_srv;
  int srv_rsrp_dbm;
  int64_t srv_t_us;
  bool has_nb;        /* the strongest reported neighbour that is the cell of a known DU */
  int nb_di;          /* -1 if !has_nb */
  int nb_rsrp_dbm;
  int64_t nb_t_us;    /* time of the report that set the neighbour list (also when it has no neighbour) */
  bool nb_known;      /* at least one report came (nb_t_us is valid) */
  uint32_t n_reports; /* reports used since start (state/cu_meas.h) */

  /* medians of the last MED_WINDOWS windows (state/ue_view.h) */
  double dl_mcs, dl_bler, dl_mbps, ul_mbps;
  double ul_mcs, ul_snr_db; /* UL radio on the serving DU (PUSCH SNR); NAN without UL traffic data */

  size_t n_du;
  cell_snap_t cell[MAX_DU];
} ue_snap_t;

#endif
