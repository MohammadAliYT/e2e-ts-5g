/* decide/decide.c - the decide step in the 1 s loop. See decide.h. */
#include "decide/decide.h"

#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "act/act.h"
#include "config.h"
#include "decide/decide_cfg.h"
#include "decide/decision_log.h"
#include "decide/policy.h"
#include "decide/snapshot_build.h"
#include "decide/stability.h"
#include "state/ue_view.h"

/* Memory per UE between windows, keyed by the CU UE ID */
typedef struct {
  bool used;
  uint32_t cu_ue_id;
  policy_mem_t pol;
  stab_mem_t stab;
} ue_mem_t;

static bool g_on;
static decide_cfg_t g_cfg;
static ue_mem_t g_mem[MAX_UE];

/* Rows of the current window: made under the lock, used after it */
static decision_row_t g_rows[MAX_UE];
static size_t g_n_rows;
static int64_t g_t_s, g_t_rel;

static char const* env_get(char const* name) { return getenv(name); }

void decide_init(void)
{
  char const* sw = getenv(DECIDE_ENV);
  g_on = sw != NULL && strcmp(sw, "1") == 0;
  if (!g_on) {
    printf("[decide] off (%s=1 switches it on)\n", DECIDE_ENV);
    return;
  }
  char err[160];
  if (!decide_cfg_load(&g_cfg, env_get, err, sizeof(err))) {
    fprintf(stderr, "[decide] STOP: %s\n", err);
    exit(EXIT_FAILURE);
  }
  decision_log_open(&g_cfg);
  char line[512];
  decide_cfg_print(&g_cfg, line, sizeof(line));
  printf("[decide] on: policy %s; %s\n", policy_name(), line);
}

void decide_close(void)
{
  if (g_on)
    decision_log_close();
}

/* Memory of CU UE ID id; a new one if not known. NULL if the table is full. */
static ue_mem_t* mem_get(uint32_t id)
{
  ue_mem_t* free_slot = NULL;
  for (size_t i = 0; i < MAX_UE; i++) {
    if (g_mem[i].used && g_mem[i].cu_ue_id == id)
      return &g_mem[i];
    if (!g_mem[i].used && free_slot == NULL)
      free_slot = &g_mem[i];
  }
  if (free_slot != NULL) {
    free_slot->used = true;
    free_slot->cu_ue_id = id;
    policy_mem_init(&free_slot->pol);
    stab_init(&free_slot->stab);
  }
  return free_slot;
}

/* Free the memory of UEs that left the UE view (UE gone, or new CU UE ID after a restart) */
static void mem_release_gone(void)
{
  for (size_t i = 0; i < MAX_UE; i++)
    if (g_mem[i].used && ue_view_find(g_mem[i].cu_ue_id) == NULL)
      g_mem[i].used = false;
}

void decide_window(ran_nodes_t const* ran, int64_t t_s, int64_t t_rel, int64_t now_us)
{
  g_n_rows = 0;
  if (!g_on)
    return;
  g_t_s = t_s;
  g_t_rel = t_rel;
  mem_release_gone();

  for (size_t i = 0; i < MAX_UE; i++) {
    ue_view_t const* v = ue_view_slot(i);
    if (!v->used || !v->updated || v->serving_di < 0)
      continue;
    ue_mem_t* m = mem_get(v->cu_ue_id);
    if (m == NULL)
      continue;

    act_status_t const st = act_status(v->cu_ue_id);
    if (st.outcome == ACT_CONFIRMED || st.outcome == ACT_NOT_CONFIRMED)
      stab_note_outcome(&m->stab, &g_cfg, st.outcome == ACT_NOT_CONFIRMED, st.to_di, st.t_done_us);

    decision_row_t* r = &g_rows[g_n_rows++];
    snapshot_build(&r->snap, ran, v, now_us);
    r->dec = policy_decide(&g_cfg, &r->snap, &m->pol);
    r->blocked_by = NULL;
    if (r->dec.action == DEC_MOVE)
      r->blocked_by = r->dec.cause == CAUSE_LOAD_UNDO ? stab_check_undo(&m->stab, &r->snap, r->dec.target_di)
                                                     : stab_check(&m->stab, &g_cfg, &r->snap, r->dec.target_di);
    /* R5: at most one move per target DU per window (the second UE waits; the target load then shows the first) */
    if (r->dec.action == DEC_MOVE && r->blocked_by == NULL) {
      for (size_t j = 0; j + 1 < g_n_rows; j++)
        if (g_rows[j].dec.action == DEC_MOVE && g_rows[j].blocked_by == NULL
            && g_rows[j].dec.target_di == r->dec.target_di) {
          r->blocked_by = "one move per target DU per window";
          break;
        }
    }
    r->sent = false;
    r->ho_state = act_outcome_str(st.outcome);
  }
}

void decide_act(int64_t t_rel)
{
  if (!g_on)
    return;
  for (size_t i = 0; i < g_n_rows; i++) {
    decision_row_t* r = &g_rows[i];
    if (r->dec.action == DEC_MOVE && r->blocked_by == NULL)
      r->sent = act_request(r->snap.cu_ue_id, r->dec.target_di, t_rel);
    decision_log_write(g_t_s, g_t_rel, r);
  }
  decision_log_flush();
}
