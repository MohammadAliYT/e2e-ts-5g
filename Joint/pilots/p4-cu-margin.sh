#!/usr/bin/env bash
# Pilot P4: does the CU stay passive when the other cell gets much stronger, if its limit is A3_MARGIN=60 dB?
# Reason: the joint runner needs the neighbour reports (A3_MODE=report) also in the modes without RAN control, but
# with the default limit of 8 dB the CU hands over by itself (upstream/oai/openair2/RRC/NR/rrc_gNB_a3_report_only.c,
# emergency_reason; seen on 3 Dec in 4 of 4 handovers, notes/ran-ts-test-plan.md section 7.4 item 10). About 4 min.
#   sudo -v && (sudo setsid nohup Joint/pilots/p4-cu-margin.sh > /tmp/p4.log 2>&1 < /dev/null &)
#   Done when the last line of /tmp/p4.log starts with "== PASS", "== FAIL" or "== INVALID" (the lab is then down).
# UE1_UL=off in the environment runs the same walk without the upload of UE1 (default 1M). Reason: in the run of
#   13 Dec (p4-cu-margin-20261213-150923) UE2 lost its link at 76 s, although it did not move. Hypothesis: the upload
#   of UE1 over its bad link to DU1 disturbs UE2 at DU2 (same frequency). Confirmed if UE2 keeps its link without it.
# A3_MARGIN=8 in the environment runs the same test with the old limit: then P4a and P4c must fail.
# UE1 walks from DU1 to DU2 as in tools/scenarios/s1.txt, up to 20 dB. The xApp records, without decisions (no
# E2E_DECIDE). Nobody may move UE1. UE1 can lose its link and connect again by itself (re-establishment): in the
# old runs without handover this came at 71 to 78 s of S1 (25 to 30 dB). It is not a CU handover, so it is only information.
set -uo pipefail
source "$(dirname "$0")/lib.sh"
END=90
UE1_UL=${UE1_UL:-1M}
export A3_MARGIN=${A3_MARGIN:-60}   # tools/lab-up.sh passes it to the CU
unset E2E_DECIDE

pilot_init p4-cu-margin
echo "A3_MARGIN=$A3_MARGIN UE1_UL=$UE1_UL" >>"$run/settings.txt"
pilot_lab b0 report 'loss ue1 du2 10;loss ue2 du1 10'
xapp_start
L1=$(($(nlines "$(ue_log 1)") + 1)); L2=$(($(nlines "$(ue_log 2)") + 1))
m_sampler_start "$run/counters.csv"; sleep 1
timeline_start
m_robot "$END" "$run/robot-irtt.txt"
[[ $UE1_UL == off ]] || m_camera ul "$UE1_UL" "$END" "$run/camera.txt"

at 5 hub loss ue1 du2 6; at 10 hub loss ue1 du2 3; at 15 hub loss ue1 du2 0
at 20 hub loss ue1 du1 3; at 25 hub loss ue1 du1 6; at 30 hub loss ue1 du1 8
at 40 hub loss ue1 du1 10; at 50 hub loss ue1 du1 12; at 60 hub loss ue1 du1 15; at 75 hub loss ue1 du1 20
timeline_end "$END"
echo "end: UE1 on $(v_serving 1), UE2 on $(v_serving 2)" >>"$run/settings.txt"
stop_pid "$XAPP_PID"; XAPP_PID=""
m_stop_all

v6_rt "$run/rt.txt" "$tend" >/dev/null
python3 -I -B "$root/Joint/pilots/p4_eval.py" "$run/ran.csv" "$root/results/lab/cu.out" \
  <(tail -n +"$L1" "$(ue_log 1)") <(tail -n +"$L2" "$(ue_log 2)") "$t0" "$END" >>"$VALID_LOG" 2>&1 ||
  echo "P4 FAIL evaluation stopped" >>"$VALID_LOG"
pilot_verdict
