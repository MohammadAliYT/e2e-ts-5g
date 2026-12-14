#!/usr/bin/env bash
# Pilot P7: why was a handover command lost (pilot P5 of 14 Dec 11:59, handover 34, mark J7)?
# Hypothesis and the other possible cause: header of p7_harq.py. The test repeats P5 (UE2 3 dB weaker at DU1, handovers at the moment of
# its measurement report), and both DUs and both UEs write one line for each data block, each grant and each feedback.
# First build the two programs (no sudo, lab down, about 2 min). The programs of the lab do not change:
#   tools/build-cu-variant.sh oai-du-harq-log.patch duharq
#   TARGET=nr-uesoftmodem tools/build-cu-variant.sh oai-ue-harq-log.patch ueharq
#   sudo -v && (sudo setsid nohup Joint/pilots/p7-harq-log.sh > /tmp/p7.log 2>&1 < /dev/null &)
#   Done when the last line of /tmp/p7.log starts with "== PASS", "== FAIL" or "== INVALID" (the lab is then down). About 18 min.
#   "start again" after "== INVALID": the neighbour cell was not reported, the pilot starts the lab again by itself.
# PASS: the hypothesis is confirmed (at least 30 wrong confirmations, 90 % of them from one signal for two blocks).
# FAIL: the line P7 gives the number for each cause, or too few wrong confirmations. rt is only information here.
# FIX=1: test of oai-ue-dl-type-order.patch (the cause that the run of 14 Dec 15:43 showed, header of p7_harq.py). Build first:
#   TARGET=nr-uesoftmodem tools/build-cu-variant.sh oai-ue-harq-log.patch oai-ue-dl-type-order.patch ueharqfix
#   sudo -v && (sudo setsid nohup env FIX=1 Joint/pilots/p7-harq-log.sh > /tmp/p7fix.log 2>&1 < /dev/null &)
#   PASS: UE2 takes at most 1 % of the blocks at risk for a repeat (without the patch 97 %), and at most 1 % of its DL packets come later
#   than 30 ms while it reads SIB1 (without the patch 6 %). FAIL: the patch does not help enough, or "no decision" (too few blocks).
# FIX=1 LOSS=0: both cells equally strong for UE2 (default LOSS=3: DU1 is 3 dB weaker). The run t1-walk of 14 Dec 16:34 with the patch
#   still had one "NDI indicates" line, 0.7 s after both cells got equal and with SIB1 already read: another cause. This run decides it
#   with the first evaluation (PASS and FAIL: see above; FAIL also gives the number for "UE2 sent nothing" and "other").
# The CU is the one with the 100 ms limit (as P5 with FIX=1), so that a late message does not stop the test.
set -uo pipefail
source "$(dirname "$0")/lib.sh"
MAX_S=${MAX_S:-900}
FIX=${FIX:-0}
[[ $FIX == 0 || $FIX == 1 ]] || { echo "FIX: 0 or 1"; exit 1; }
LOSS=${LOSS:-3}
[[ $LOSS =~ ^[0-9]$ ]] || { echo "LOSS: 0 to 9 dB"; exit 1; }
v=$root/build/cu-variant
ue=ueharq; [[ $FIX == 1 ]] && ue=ueharqfix
export CU_BIN=$v/srb1limit/nr-softmodem-srb1limit DU_BIN=$v/duharq/nr-softmodem-duharq UE_BIN=$v/$ue/nr-uesoftmodem-$ue
export E2E_SRB_SN_LOG=1 E2E_SRB1_REORDER_MS=100 E2E_HARQ_LOG=1 A3_MARGIN=60
export DU_EXTRA='--log_config.global_log_options wall_clock'   # time stamps in the DU logs, as the UE logs (lib.sh pilot_lab)
unset E2E_DECIDE
for b in "$CU_BIN:e2e-ts srb1-limit" "$DU_BIN:e2e-ts harq" "$UE_BIN:e2e-ts harq"; do
  [[ -x ${b%%:*} ]] && grep -q "${b#*:}" "${b%%:*}" || { echo "not built or without the log lines: ${b%%:*} (header of the script)"; exit 1; }
done

# the patch adds no text to the program, so look in the source that the build used
[[ $FIX == 0 ]] || grep -qrF 'oai-ue-dl-type-order.patch' "$v/$ue/src" || { echo "built without oai-ue-dl-type-order.patch: $UE_BIN"; exit 1; }

pilot_init p7-harq-log$([[ $FIX == 1 ]] && echo -fix)
# The known start error "neighbour cell not reported within 20 s" (P6 of 14 Dec: 4 of 40 starts): start again, at most 3 starts
TRY=${TRY:-1}
again() {
  pilot_cleanup
  if [[ $VERDICT == *"neighbour cell not reported"* ]] && ((TRY < 3)); then
    echo "   start again ($((TRY + 1)) of 3)"
    exec env TRY=$((TRY + 1)) "$root/Joint/pilots/p7-harq-log.sh"
  fi
}
trap again EXIT
for b in "$CU_BIN" "$DU_BIN" "$UE_BIN"; do echo "$(basename "$b") sha256 $(sha256sum <"$b" | cut -c1-16)"; done >>"$run/settings.txt"
echo "MAX_S=$MAX_S FIX=$FIX LOSS=$LOSS" >>"$run/settings.txt"
pilot_lab b0 report 'loss ue1 du2 10;loss ue2 du1 5'   # 5 dB at the start, as P5
xapp_start
hub loss ue2 du1 "$LOSS"
f1=$root/results/f1-smoke
for x in du1 du2 ue2; do grep -qaE '[0-9]{10}\.[0-9]+ .*e2e-ts harq' "$f1/$x/$x.log" || stop_here "$x writes no feedback lines with a time"; done
timeline_start
m_robot "$((MAX_S + 60))" "$run/robot-irtt.txt"
sleep 5
# 999: not the number of lost messages ends the test, but MAX_S, or a handover that is not complete (then the command was lost again)
python3 -I -B "$root/Joint/pilots/p5_late.py" drive "$(ue_log 2)" "$root/results/lab/cu.out" "$f1" \
  /tmp/e2e_ctrl.cmd "$run/tries.csv" "$MAX_S" 999 || stop_here "p5_late.py stopped"
echo "end: UE1 on $(v_serving 1), UE2 on $(v_serving 2)" >>"$run/settings.txt"
tail -n +"$((H0 + 1))" "$hub_out" | grep '\[hub\] rt' >"$run/rt.txt"
stop_pid "$XAPP_PID"; XAPP_PID=""
m_stop_all
echo "rt min $(awk '{ print $4 }' "$run/rt.txt" | sort -n | head -1)" | tee -a "$run/settings.txt"
echo "handovers asked: $(($(wc -l <"$run/tries.csv") - 1)), not complete: $(grep -c 'NOT complete' "$run/tries.csv")" | tee -a "$run/settings.txt"
# irtt writes its JSON file after m_stop_all has returned (about 100 MB): wait until it has ended
for ((i = 0; i < 60; i++)); do pgrep -f "irtt client .*$run/[r]obot-irtt.json" >/dev/null || break; sleep 1; done
logs=("$(ue_log 2)" "$f1/du1/du1.log" "$f1/du2/du2.log")
[[ $FIX == 1 && $LOSS == 3 ]] && logs=(--fix "${logs[@]}" "$run/robot-irtt.json")
python3 -I -B "$root/Joint/pilots/p7_harq.py" "${logs[@]}" >>"$VALID_LOG" 2>&1
grep -q '^P7 ' "$VALID_LOG" || echo "P7 FAIL evaluation stopped" >>"$VALID_LOG"
pilot_verdict
