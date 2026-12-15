/* output/raw_csv.h - the MAC and RLC reports as they arrive (each 10 ms: config.h MAC_INTERVAL, RLC_INTERVAL).
 *
 * Purpose: the fine radio values for ML (notes/phase6-joint-controller.md section 6.2: "received, not saved").
 * Off by default. On only if $E2E_RAW_DIR names a folder: the xApp then writes there
 *   mac_raw.csv  one row per UE and MAC report (all fields of mac_ue_stats_impl_t that OAI fills)
 *   rlc_raw.csv  one row per radio bearer and RLC report
 * The values are raw: counters stay cumulative, as OAI sends them. t_us = time of arrival at the xApp,
 * du_ts = time stamp of the report (DU clock). The rows go to a 1 MiB buffer; loop/tick.c flushes it each second.
 * The report callbacks and the 1 s tick run in different threads, so each call takes the lock of this module.
 */
#ifndef E2E_CTRL_RAW_CSV_H
#define E2E_CTRL_RAW_CSV_H

#include <stddef.h>
#include <stdint.h>

#include "xApp/e42_xapp_api.h"

/* Opens both files if $E2E_RAW_DIR is set. Exits the program if a file cannot be created. */
void raw_open(void);

/* One MAC row (di = DU index from 0, written as 1, 2). Does nothing if raw output is off. */
void raw_mac(size_t di, int64_t t_us, int64_t du_ts, mac_ue_stats_impl_t const* s);

/* One RLC row. Does nothing if raw output is off. */
void raw_rlc(size_t di, int64_t t_us, int64_t du_ts, rlc_radio_bearer_stats_t const* rb);

void raw_flush(void);
void raw_close(void);

#endif
