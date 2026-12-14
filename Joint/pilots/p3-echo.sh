#!/usr/bin/env bash
# Pilot P3: does a GTP-U echo from the I-UPF to each PSA show the delay of the core without the radio?
# Plan: notes/phase6-joint-controller.md section 7. About 4 min. No controller runs.
#   sudo -v && (sudo setsid nohup Joint/pilots/p3-echo.sh > /tmp/p3.log 2>&1 < /dev/null &)
#   Done when the last line of /tmp/p3.log starts with "== PASS", "== FAIL" or "== INVALID" (the lab is then down).
# Phases of 10 s (200 echoes to each exit): idle = no UE traffic; load = UE1 4 Mbit/s UL and the UE2 flow;
#   n9 = load + 10 ms delay on the N9 link of PSA-A; n9off = delay 0 again; full = load + N6 of PSA-A at 3 Mbit/s.
# Hypothesis: the echo time of PSA-A rises by 10 ms, not by 20 ms. The netem filter matches UDP destination port 2152
#   on both ends (Core/exp/lib/n9delay.sh n9_set); the response goes to the source port of the request
#   (upstream/gtp5g/src/gtpu/encap.c gtp1c_handle_echo_req).
# Settings: N9_MS (default 10); N9_PSA=b: the delay is on PSA-B, and PSA-A must not change (log then /tmp/p3b.log, 14 Dec):
#   sudo -v && (sudo setsid nohup env N9_PSA=b Joint/pilots/p3-echo.sh > /tmp/p3b.log 2>&1 < /dev/null &)
set -uo pipefail
source "$(dirname "$0")/lib.sh"
N9_MS=${N9_MS:-10}
N9_PSA=${N9_PSA:-a}
[[ $N9_PSA == a || $N9_PSA == b ]] || { echo "N9_PSA: a or b"; exit 1; }

echo_phase() { # <phase>
  ip netns exec "$UPF_NS" python3 -I -B "$root/Joint/pilots/gtpu_echo.py" --src "$UPF_CORE_IP" \
    --peer a="$PSA_A_CORE_IP" --peer b="$PSA_B_CORE_IP" --seconds 10 --csv "$run/echo-$1.csv"
}

pilot_init "p3-echo$([[ $N9_PSA == b ]] && echo -b)"
pilot_lab b0 none 'loss ue1 du2 40;loss ue2 du1 40'   # radio as in the core runs (Core/exp/core-run.sh HUB_INIT)
m_sampler_start "$run/counters.csv"
timeline_start
at 0 echo_phase idle
m_robot 62 "$run/robot-irtt.txt"; m_camera ul 4M 62 "$run/camera.txt"
at 15 echo_phase load
at 27 n9_step "$N9_MS" "$N9_PSA" && at 28 echo_phase n9
at 40 n9_step 0 "$N9_PSA" && at 41 echo_phase n9off
at 53 rate_set a 3 && at 54 echo_phase full
n9_show >"$run/n9-post.txt" 2>&1; rate_show >"$run/rate-post.txt" 2>&1
timeline_end 78
v6_rt "$run/rt.txt" "$tend" >/dev/null
python3 -I -B "$root/Joint/pilots/p3_eval.py" "$run" "$N9_MS" "$N9_PSA" >>"$VALID_LOG" 2>&1 || echo "P3 FAIL evaluation stopped" >>"$VALID_LOG"
pilot_verdict
