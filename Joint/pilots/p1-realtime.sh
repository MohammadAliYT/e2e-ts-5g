#!/usr/bin/env bash
# Pilot P1: does the lab keep real time with both controllers, the ULCL core, all flows and all logs?
# Plan: notes/phase6-joint-controller.md section 7. About 5 min. First run of both controllers together.
#   sudo -v && (sudo setsid nohup Joint/pilots/p1-realtime.sh > /tmp/p1.log 2>&1 < /dev/null &)
#   Done when the last line of /tmp/p1.log starts with "== PASS", "== FAIL" or "== INVALID" (the lab is then down).
# Load: UE1 4 Mbit/s UL (8 from 95 to 120 s), the UE2 flow (1 packet each 10 ms), the probe (PROBE_MS).
#   UE2_UL=5M adds an upload of UE2, as in the RAN scenario S4b (12 of its 14 baseline runs with the UE2 flow had
#   rt < 0.98, notes/ran-ts-comparison.md section 8). Default: off, the joint tests do not need it.
# Events: 20-70 s the uplink noise at DU2 rises 1 dB each 5 s, -56 to -46 dBFS (part of tools/scenarios/s4b.txt);
#   80-120 s 10 ms N9 delay on PSA-A. The first 20 s stay clean (calibration of the core controller).
# The checks are about speed and logs only. The moves are information, for the mode "both separately".
set -uo pipefail
source "$(dirname "$0")/lib.sh"
END=140
UE2_UL=${UE2_UL:-}
# both controllers read these two names (xapp config.h, Core/ctrl/config.py _NUM): a value would change both
unset E2E_HOLD_S E2E_FAIL_BLOCK_S

# second stream of UE1, as Core/exp/core-run.sh cam_load (DN port 5201: in the filter of the UE1 flow)
ue1_extra() { # <Mbit/s> <seconds>
  ip netns exec "$DN_NS" pkill -f 'iperf3 -s -p 5201' 2>/dev/null
  ip netns exec "$DN_NS" iperf3 -s -p 5201 -1 -D || return 1
  sleep 0.3
  ip netns exec "$UE1_NS" iperf3 -c "$DN_IP" -p 5201 -B "$(ueip 1)" -u -b "${1}M" -t "$2" -l 1200 -J >"$run/ue1-extra.json" 2>&1 &
  M_PIDS+=($!)
}

pilot_init p1-realtime
echo "UE2_UL=${UE2_UL:-off} PROBE_MS=$PROBE_MS" >>"$run/settings.txt"
pilot_lab b0 report 'loss ue1 du2 10;loss ue2 du1 5'   # start state of S4b
xapp_start E2E_DECIDE=1
rate_set b 6 >>"$run/steps.txt" 2>&1 || stop_here "rate limit on PSA-B not set"   # as the two-flow timelines (RATE_B_MBIT=6)
m_n4_start "$run/n4.pcap"
m_sampler_start "$run/counters.csv"; sleep 1
timeline_start
m_robot "$END" "$run/robot-irtt.txt"; m_camera ul 4M "$END" "$run/camera.txt"; m_probe "$END" "$run/probe-irtt.txt"
[[ -n $UE2_UL ]] && { "$root/tools/traffic.sh" ue2 ul "$UE2_UL" "$((END - 5))" >"$run/ue2-ul.txt" 2>&1 & M_PIDS+=($!); }
# environment as Core/exp/core-run.sh ctrl_start
env E2E_RUN_DIR="$run" E2E_CTRL_DURATION_S="$END" E2E_T0="$t0" E2E_DELAY_RULE=min E2E_CAM_DIR=ul \
  E2E_PROBE_INTERVAL_S="$(awk -v m="$PROBE_MS" 'BEGIN { printf "%g", m / 1000 }')" E2E_DNN="$DNN" E2E_SNSSAI="$SNSSAI" \
  E2E_ROB_GPSI="$(flow_gpsi rob)" E2E_ROB_DESC="$(flow_desc rob)" E2E_ROB_5QI="$(flow_5qi rob)" \
  E2E_CAM_GPSI="$(flow_gpsi cam)" E2E_CAM_DESC="$(flow_desc cam)" E2E_CAM_5QI="$(flow_5qi cam)" \
  python3 -I -B "$root/Core/ctrl/core_ctrl.py" >"$run/ctrl.log" 2>&1 &
CORE_PID=$!

for ((i = 0; i <= 10; i++)); do at $((20 + 5 * i)) hub noise du2 $((-56 + i)); done
at 80 n9_step 10
at 95 ue1_extra 4 25
at 120 n9_step 0
timeline_end "$END"
# the controller ends by itself at END; timeline_end waited 11 s more
if kill -0 "$CORE_PID" 2>/dev/null; then stop_pid "$CORE_PID"; rc=1; else wait "$CORE_PID"; rc=$?; fi
CORE_PID=""
stop_pid "$XAPP_PID"; XAPP_PID=""
m_stop_all

{
  v6_rt "$run/rt.txt" "$tend"
  v9_ctrl "$([[ $rc == 0 ]] && echo yes || echo no)" "$run/decisions.csv" "$run/ctrl-ti.log" $(((END - 2) * 2))
  v4_influence end
} >/dev/null
python3 -I -B "$root/Joint/pilots/p1_eval.py" "$run" "$t0" "$END" >>"$VALID_LOG" 2>&1 || echo "P1 FAIL evaluation stopped" >>"$VALID_LOG"
pilot_verdict
