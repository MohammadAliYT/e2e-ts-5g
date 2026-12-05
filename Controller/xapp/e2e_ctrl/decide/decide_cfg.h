/* decide/decide_cfg.h - the settings of the decide step (phase 4).
 *
 * Start values in config.h; each one can be changed with its environment variable.
 * Pure module: no E2, no lock, no clock. The caller gives the function that reads a variable
 * (getenv in the controller, a table in the unit tests).
 */
#ifndef E2E_CTRL_DECIDE_CFG_H
#define E2E_CTRL_DECIDE_CFG_H

#include <stdbool.h>
#include <stddef.h>

typedef struct {
  double cov_margin_db;  /* neighbour at least this much stronger than the serving cell */
  double cov_max_age_s;  /* use only measurement reports younger than this */
  unsigned cov_reports;  /* condition true in this many new reports in a row */
  double hold_s;         /* no move until the UE is this long on its serving DU */
  double fail_block_s;   /* a target DU is blocked this long after a NOT confirmed handover */
  double deg_ul_snr_db;  /* degradation: UL SNR median below this */
  unsigned deg_windows;  /* degradation: condition true in this many windows in a row */
  double deg_max_gap_db; /* degradation: target at most this much weaker than the serving cell (DL RSRP) */
  double deg_block_s;    /* after a degradation move: no move back to the degraded DU for this long */
  bool load_on;          /* load rule (S3) on */
  bool load_moves;       /* load rule may move (else it only reports the load problem) */
  double load_buf_kb;    /* load: UE not served when its UL buffer median is at least this */
  unsigned load_windows; /* load: condition true in this many windows in a row */
  double load_srv_prb;   /* load: serving cell UL PRB median at least this (%) */
  double load_tgt_prb;   /* load: target cell UL PRB median at most this (%) */
  double load_max_gap_db; /* load: target at most this much weaker (DL RSRP) */
  double load_verify_s;  /* load: check the result after this long on the new DU */
  double load_verify_drop; /* load: undo if the UL total fell by more than this share */
  double load_block_s;   /* load: after an undo, no load move of this UE for this long */
} decide_cfg_t;

/* Reads one variable: NULL or "" = not set */
typedef char const* (*decide_env_fn)(char const* name);

/* Start values from config.h, then every variable that is set.
 * Returns false if a value is not a number or is out of its limits; err then names the variable. */
bool decide_cfg_load(decide_cfg_t* c, decide_env_fn get, char* err, size_t err_len);

/* One line "key=value ..." for the decision log header (no line end) */
void decide_cfg_print(decide_cfg_t const* c, char* out, size_t len);

#endif
