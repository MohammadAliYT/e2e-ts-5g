/* decide/snapshot_build.h - fill a snapshot (decide/snapshot.h) from the state modules.
 * Call with the lock held (ue_table_lock()).
 */
#ifndef E2E_CTRL_SNAPSHOT_BUILD_H
#define E2E_CTRL_SNAPSHOT_BUILD_H

#include <stdint.h>

#include "decide/snapshot.h"
#include "e2/nodes.h"
#include "state/ue_view.h"

void snapshot_build(ue_snap_t* s, ran_nodes_t const* ran, ue_view_t const* v, int64_t now_us);

#endif
