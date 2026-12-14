#!/usr/bin/env bash
# Pilot P6: do the lab starts fail more often with the repaired CU (SRB1 limit, pilot P5)?
# Reason: "neighbour cell not reported within 20 s" in 3 of 11 starts with the repaired CU (14 Dec), 7 of 210 with the CU of the lab.
# N starts of each CU, in turn (old new, new old, ...), so that a slow change of the host acts on both. Start values as the tests of Joint/exp.
# After each start: wait until both UEs found their neighbour cell, at most 20 s (as xapp_start in lib.sh). No traffic, no controller.
#   sudo -v && (sudo setsid nohup Joint/pilots/p6-start-compare.sh > /tmp/p6.log 2>&1 < /dev/null &)
#   Done when the last line of /tmp/p6.log starts with "== PASS", "== FAIL" or "== INVALID" (the lab is then down).
#   About 45 s per start: 20 + 20 starts about 30 min.   Stop: sudo kill -TERM $(cat /run/e2e-pilot.pid)
# PASS: no difference between the CUs shown. FAIL: the repaired CU is worse, or too few starts. Decision rule: p6_start.py.
# Do not load the host during the pilot.
set -uo pipefail
source "$(dirname "$0")/lib.sh"
N=${N:-20}
[[ $N =~ ^[1-9][0-9]?$ ]] && ((N <= 49)) || { echo "N: 1 to 49"; exit 1; }
new_cu=$root/build/cu-variant/srb1limit/nr-softmodem-srb1limit
old_cu=$root/upstream/oai/cmake_targets/ran_build/build/nr-softmodem   # what RAN/run-node.sh starts without CU_BIN
[[ -x $new_cu ]] && grep -q 'e2e-ts srb1-limit' "$new_cu" || { echo "no repaired CU: $new_cu (build: header of p5-late-report.sh)"; exit 1; }
[[ -x $old_cu ]] || { echo "no CU: $old_cu"; exit 1; }
unset E2E_DECIDE E2E_SRB_SN_LOG CU_BIN E2E_SRB1_REORDER_MS
export A3_MARGIN=60   # as Joint/exp/joint-run.sh
eval_py=$root/Joint/pilots/p6_start.py

pilot_init p6-start-compare
base=$run CHILD=""
# stop: the start in progress first, it would start more lab programs after lab-down
trap '[[ -n $CHILD ]] && { kill -TERM "$CHILD" 2>/dev/null; wait "$CHILD" 2>/dev/null; }; exit 130' INT TERM
echo "N=$N old sha256 $(sha256sum <"$old_cu" | cut -c1-16) new sha256 $(sha256sum <"$new_cu" | cut -c1-16)" >>"$base/settings.txt"

# one start, in a subshell: stop_here of lib.sh then ends only this start
one_start() { # <old|new>
  local i
  trap 'exit 130' INT TERM
  export VALID_LOG=$run/checks.txt; : >"$VALID_LOG"
  if [[ $1 == new ]]; then export CU_BIN=$new_cu E2E_SRB1_REORDER_MS=100; fi
  pilot_lab b0 report 'loss ue1 du2 10;loss ue2 du1 5'
  for ((i = 0; i < 20; i++)); do
    grep -qF 'neighbour PCI 1 ADDED' "$(ue_log 1)" && grep -qF 'neighbour PCI 0 ADDED' "$(ue_log 2)" && break
    sleep 1
  done
  cp "$(ue_log 1)" "$(ue_log 2)" "$root/results/lab/cu.out" "$run/" || stop_here "logs not copied"
  # the right CU ran: one line per UE when the CU sets up SRB1
  i=$(grep -c 'e2e-ts srb1-limit.* at most 100 ms' "$run/cu.out")
  [[ $1 == new && $i -ge 2 || $1 == old && $i == 0 ]] || stop_here "wrong CU: $i lines of the SRB1 limit"
  touch "$run/observed"
}

k=0
for ((r = 1; r <= N; r++)); do
  ((r % 2)) && pair="old new" || pair="new old"
  for cu in $pair; do
    k=$((k + 1))
    d=$base/$(printf %02d "$k")-$cu
    mkdir -p "$d"
    (run=$d; one_start "$cu") >"$d/out.txt" 2>&1 & CHILD=$!
    wait "$CHILD"; CHILD=""   # "wait" ends at once on a signal
    echo "$(date +%T) start $k of $((2 * N)), $cu CU: $(python3 -I -B "$eval_py" one "$d")$(sed -n 's/^INVALID/ -/p' "$d/checks.txt" 2>/dev/null)"
  done
done
python3 -I -B "$eval_py" eval "$base" "$N" >>"$VALID_LOG" 2>&1
grep -q '^P6 ' "$VALID_LOG" || echo "P6 FAIL evaluation stopped" >>"$VALID_LOG"
pilot_verdict
