#!/usr/bin/env bash
# Pilot P2: does UE2 keep its PDU session and its exit PSA-B when it changes the cell?
# Plan: notes/phase6-joint-controller.md section 7. About 4 min.
#   sudo -v && (sudo setsid nohup Joint/pilots/p2-handover.sh > /tmp/p2.log 2>&1 < /dev/null &)
#   Done when the last line of /tmp/p2.log starts with "== PASS", "== FAIL" or "== INVALID" (the lab is then down).
# UE2 is on PSA-B from the start (Core/config/uerouting.static.yaml). The xApp runs without decisions (no
# E2E_DECIDE) and sends two handovers on command (tools/ho-ctrl.sh): DU2 -> DU1 at 20 s, back at 50 s. UE2 moves in
# steps to the crossing point before each command and past it afterwards (as tools/hub-ho-test.sh ho_test).
# Hypothesis: a handover between two DUs of one CU does not change N3, so the core sees nothing.
set -uo pipefail
source "$(dirname "$0")/lib.sh"
END=80

pilot_init p2-handover
pilot_lab static report 'loss ue1 du2 10;loss ue2 du1 10'
xapp_start
ip_list() { echo "UE1 $(ueip 1) UE2 $(ueip 2)"; }
ip_list >"$run/ue-ip-before.txt"
L2=$(($(nlines "$(ue_log 2)") + 1))
m_n4_start "$run/n4.pcap"
m_sampler_start "$run/counters.csv"; sleep 1
timeline_start
m_robot "$END" "$run/robot-irtt.txt"; m_camera ul 1M "$END" "$run/camera.txt"

ho_ok=0
handover() { "$root/tools/ho-ctrl.sh" 2; }
at 14 hub loss ue2 du1 6; at 16 hub loss ue2 du1 3; at 18 hub loss ue2 du1 0
HO1=$(awk -v a="$t0" 'BEGIN { printf "%.3f", a + 20 }'); at 20 handover && ho_ok=$((ho_ok + 1))
at 30 hub loss ue2 du2 10
at 44 hub loss ue2 du2 6; at 46 hub loss ue2 du2 3; at 48 hub loss ue2 du2 0
HO2=$(awk -v a="$t0" 'BEGIN { printf "%.3f", a + 50 }'); at 50 handover && ho_ok=$((ho_ok + 1))
at 60 hub loss ue2 du1 10
timeline_end "$END"
ip_list >"$run/ue-ip-after.txt"
end_du=$(v_serving 2)
m_stop_all

{
  ho=$(tail -n +"$L2" "$(ue_log 2)" | grep -cF 'Processing reconfigurationWithSync')
  re=$(tail -n +"$L2" "$(ue_log 2)" | grep -cF 'Initiating RRC re-establishment')
  [[ $ho_ok == 2 && $ho == 2 && $re == 0 && $end_du == du2 ]]
  _vres P2a $? "UE2: $ho_ok of 2 commands worked, $ho handovers in the UE log, $re re-establishments, at the end on $end_du"
  v7_session "$run/ue-ip-before.txt" "$run/ue-ip-after.txt" "$run/n4.pcap" "$t0" "$tend"
  # exit of UE2 (UL packets at the DN, 100 per second sent): before, between and after the handovers
  i=0
  for w in "5 15" "28 43" "58 78"; do
    read -r a b <<<"$w"; i=$((i + 1))
    s=$(m_share "$run/counters.csv" rob ul "$(awk -v t="$t0" -v x="$a" 'BEGIN { printf "%.3f", t + x }')" \
      "$(awk -v t="$t0" -v x="$b" 'BEGIN { printf "%.3f", t + x }')")
    pa=$(grep -o 'rob_ul_a=[0-9]*' <<<"$s" | cut -d= -f2); pb=$(grep -o 'rob_ul_b=[0-9]*' <<<"$s" | cut -d= -f2)
    ((${pa:-1} == 0 && ${pb:-0} >= (b - a) * 80))
    _vres "P2b$i" $? "UE2 UL packets from $a to $b s: PSA-A ${pa:-?}, PSA-B ${pb:-?} (want 0 and >= $(((b - a) * 80)))"
  done
  v6_rt "$run/rt.txt" "$tend"
} >/dev/null
j=$(sed -n 's/^result: //p' "$run/robot-irtt.txt" | tail -1)
for h in "1 $HO1" "2 $HO2"; do
  read -r i t <<<"$h"
  to=$(awk -v t="$t" 'BEGIN { printf "%.3f", t + 8 }')
  # information: interruption of UE2, and session changes at the UPFs (PFCP session modification request = type 52)
  n=$(tshark -r "$run/n4.pcap" -Y "pfcp.msg_type == 52 && frame.time_epoch >= $t && frame.time_epoch <= $to" 2>/dev/null | wc -l)
  echo "# handover $i: UE2 $([[ -s $j ]] && m_gap "$j" "$t" "$to"); PFCP session modifications in 8 s: $n" >>"$VALID_LOG"
done
pilot_verdict
