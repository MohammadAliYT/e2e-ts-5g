#!/usr/bin/env bash
# Core experiment runner (phase 5, Stage 3): plays a core timeline (Core/exp/scenarios/<name>.txt) on a fresh RAN,
# once per mode and run. Each run is one line in results/core-exp/summary.csv.
# Design and sources: notes/phase5-stage3-core-runner.md. Separate from tools/scenario.sh (RAN runner); it uses
# the same lab start, retry and rt rules (tools/scenario.sh:209-221, :323-333, :366-374).
# Usage (runs in the background, survives an SSH drop):
#   sudo -v && (sudo setsid nohup env MODES="b0 static" RUNS=1 N9_DELAY_MS=10 Core/exp/core-run.sh idle \
#     > /tmp/core-run.log 2>&1 < /dev/null &)
#   The run is done when /tmp/core-run.log ends with "== done".
# Settings (environment variables):
#   MODES        modes to run (default "b0"), note section 4:
#                b0 = ULCL core, no UE routing: all flows on PSA-A
#                edge = both flows on PSA-B (Core/config/uerouting.edge.yaml; notes/phase5-stage5-two-flow.md section 8)
#                static = ULCL core with Core/config/uerouting.static.yaml: robot on PSA-B, camera on PSA-A
#                ctrl = as b0, and the core controller Core/ctrl/core_ctrl.py (AF) runs during the timeline and
#                       decides (Stage 5, notes/adr/ADR-001-core-only-controller.md); also the probe flow (UE2 ->
#                       DN port 2113, every PROBE_MS ms (default 20), always via PSA-A: input of rule C4)
#                ctrl-min = ctrl with the minimum rules for C1 and C4 (E2E_DELAY_RULE=min; decided 8 Dec,
#                       notes/phase5-stage5-core-ctrl.md section 8). "ctrl" is the same as ctrl-min.
#                ctrl-share = ctrl with the share rules for C1 and C4 of before 8 Dec (E2E_DELAY_RULE=share), for
#                       the comparison. Run folder and summary.csv use the name ctrl-min or ctrl-share (summary
#                       rows of before 8 Dec 21:00 with mode "ctrl" used the share rules).
#   RUNS         valid runs per mode (default 1). An invalid run is repeated, at most MAX_RETRY extra runs per
#                mode (default 2).
#   N9_DELAY_MS  fixed delay on the N9 link I-UPF <-> PSA-A, each direction (default 0 = no delay; section 4.1)
#   CAM_DIR, CAM_RATE  camera flow direction and rate (default ul, 1M; tools/traffic.sh ue1). ul: a downlink-only flow does not move with TI (note section 8, item 5)
#   SETTLE_S     seconds from the lab start to the timeline start (default 5)
#   PROBE_MS     probe send interval in ms, mode ctrl (default 20; lib/measure.sh m_probe)
#   RATE_B_MBIT  rate limit (tbf, lib/rate.sh) on the N6 link of PSA-B for the whole run, in Mbit/s (default: none);
#                set before t0 (as N9_DELAY_MS) and removed after the run. Two-flow timelines: 6 (note section 5).
#   KPI_ROB_MIN_PCT, KPI_CAM_MAX_LOSS_PCT  combined KPI both_ok_pct: share of the seconds with robot UL within 10 ms
#                >= KPI_ROB_MIN_PCT (default 50) and camera core loss < KPI_CAM_MAX_LOSS_PCT (default 5) (lib/kpi_phases.py)
#   HUB_INIT     hub path-loss commands at lab start (default 'loss ue1 du2 40;loss ue2 du1 40', Phase 5 decision of
#                9 Dec: no UL interference between the cells; RAN runs and tools/lab-up.sh keep 10 dB)
# Scenario file: one step per line "<time s> <step>"; "#" starts a comment. Steps:
#   end                 timeline end (required); the robot and camera flows run from t = 0 to this time
#   ti-post <rob|cam>   TI request for the flow (AF -> NEF, GPSI of its UE, UDR path, DNAI "edge" = PSA-B)
#   ti-delete <rob|cam> DELETE of the TI subscription of the flow (back to PSA-A)
#   n9 <ms>             change the N9 delay I-UPF <-> PSA-A to <ms> (lib/n9delay.sh n9_step; trigger of rule C1)
#   fault <a|b> <on|off>  100 % packet loss on the N6 link of PSA-A or PSA-B (lib/fault.sh; trigger of rule C3)
#   rate <a|b> <Mbit/s|off>  rate limit (tbf) on the N6 link of PSA-A or PSA-B (lib/rate.sh; trigger of rule C2).
#                       Not in the same timeline as "fault" for the same exit (same root qdisc).
#   cam-load <Mbit/s|off>  second camera stream: UDP UL from UE1 to DN port 5201 (in the camera filter 5201-5202,
#                       so it moves with the camera TI and the counters count it as camera); "off" stops it. Load
#                       step of rule C2 (note section 5).
# Checks per run (note section 5; the run is valid only if all pass): V1-V8, V10-V12 (lib/valid.sh); V9 in
#   mode ctrl only (controller ran to the end, decision log has a row per flow and window, each TI subscription
#   deleted) and V14 in mode ctrl only (calibration window of the controller clean: lib/v14_cal.py). A failed V4
#   (TI data left in the UDR) restarts the core before the next run.
# Result: results/core-exp/<scenario>-<mode>-<time>/ (settings.txt, the scenario file, lab-up.log, valid.txt,
#   kpi.txt, counters.csv, n4.pcap, robot-irtt.txt, robot-live.txt, robot-irtt.json, camera.txt, ti.log,
#   timeline.log, n9-*.txt, rt.txt, core and UE logs; mode ctrl also: decisions.csv, ctrl-ti.log, ctrl.log,
#   probe-*) and one line per run in results/core-exp/summary.csv.
set -uo pipefail
export LC_ALL=C   # as tools/scenario.sh: the awk number formats (LC_NUMERIC=de_DE on this host)
root=$(cd "$(dirname "$0")/../.." && pwd)
source "$root/Core/exp/lib/common.sh"
source "$root/Core/exp/lib/valid.sh"
source "$root/Core/exp/lib/measure.sh"
source "$root/Core/exp/lib/n9delay.sh"
source "$root/Core/exp/lib/fault.sh"
source "$root/Core/exp/lib/rate.sh"
name=${1:?usage: Core/exp/core-run.sh <scenario name, for example idle>}
scen="$root/Core/exp/scenarios/$name.txt"
MODES=${MODES:-b0}
RUNS=${RUNS:-1}
MAX_RETRY=${MAX_RETRY:-2}
N9_DELAY_MS=${N9_DELAY_MS:-0}
CAM_DIR=${CAM_DIR:-ul}
CAM_RATE=${CAM_RATE:-1M}
SETTLE_S=${SETTLE_S:-5}
KPI_ROB_MIN_PCT=${KPI_ROB_MIN_PCT:-50}        # combined KPI both_ok_pct (lib/kpi_phases.py)
KPI_CAM_MAX_LOSS_PCT=${KPI_CAM_MAX_LOSS_PCT:-5}
user=${SUDO_USER:-root}
out="$root/results/core-exp"
sum="$out/summary.csv"
nef=http://127.0.0.5:8000/3gpp-traffic-influence/v1/e2e-af/subscriptions
# UE1 on DU1, UE2 on DU2; cross links 40 dB: at 10 dB the camera UL (UE1) raised the UL retransmissions of UE2 at
# DU2 from 0.04 % to 8.15 % (8 Mbit/s); at 40 dB 0.00 % (runs idle-b0-20261209-1214..1220; notes/ran-ts-test-plan.md W10)
HUB_INIT=${HUB_INIT:-'loss ue1 du2 40;loss ue2 du1 40'}

[[ $EUID -eq 0 ]] || { echo "run with sudo"; exit 1; }
[[ -f $scen ]] || { echo "no scenario file $scen"; exit 1; }
scen_end=$(sed 's/#.*//' "$scen" | awk '$2 == "end" { print $1 }' | tail -1)
[[ $scen_end =~ ^[0-9]+$ ]] && ((scen_end >= 20)) || { echo "$scen: no line '<s> end' with s >= 20"; exit 1; }
bad=$(sed 's/#.*//' "$scen" | awk 'NF && !($1 ~ /^[0-9.]+$/ && ($2 == "end" || (($2 == "ti-post" || $2 == "ti-delete") && ($3 == "rob" || $3 == "cam")) || ($2 == "n9" && $3 ~ /^[0-9]+$/) || ($2 == "fault" && ($3 == "a" || $3 == "b") && ($4 == "on" || $4 == "off")) || ($2 == "rate" && ($3 == "a" || $3 == "b") && ($4 == "off" || $4 ~ /^[0-9]+(\.[0-9]+)?$/)) || ($2 == "cam-load" && ($3 == "off" || $3 ~ /^[0-9]+(\.[0-9]+)?$/)))) { print NR": "$0 }')
[[ -z $bad ]] || { echo "$scen: unknown steps: $bad"; exit 1; }
both=$(sed 's/#.*//' "$scen" | awk -v rb="${RATE_B_MBIT:-}" 'BEGIN { if (rb != "") r["b"] = 1 } $2 == "fault" { f[$3] = 1 } $2 == "rate" { r[$3] = 1 } END { for (x in f) if (x in r) print x }')
[[ -z $both ]] || { echo "$scen: fault and rate for the same exit ($both): same root qdisc (lib/rate.sh)"; exit 1; }
for m in $MODES; do
  case $m in b0 | static | edge | ctrl | ctrl-min | ctrl-share) ;;
    *) echo "unknown mode: $m (b0, static, edge, ctrl, ctrl-min, ctrl-share)"; exit 1 ;; esac
done
[[ $N9_DELAY_MS =~ ^[0-9]+$ ]] || { echo "N9_DELAY_MS: whole ms"; exit 1; }
RATE_B_MBIT=${RATE_B_MBIT:-}
[[ -z $RATE_B_MBIT || $RATE_B_MBIT =~ ^[0-9]+(\.[0-9]+)?$ ]] || { echo "RATE_B_MBIT: Mbit/s"; exit 1; }
[[ $PROBE_MS =~ ^[1-9][0-9]*$ ]] || { echo "PROBE_MS: whole ms > 0"; exit 1; }
# largest N9 delay of the run (start value or a step "n9 <ms>"): V12 post expects netem packets if it is > 0
# time of the first step that is not "end" (V14 item a: no step in the calibration window of the controller)
first_step=$(sed 's/#.*//' "$scen" | awk '$1 ~ /^[0-9.]+$/ && $2 != "end" { print $1 }' | sort -n | head -1)
first_step=${first_step:-$scen_end}
n9_max=$(sed 's/#.*//' "$scen" | awk -v m="$N9_DELAY_MS" '$2 == "n9" && $3 > m { m = $3 } END { print m }')
[[ $CAM_DIR == dl || $CAM_DIR == ul ]] || { echo "CAM_DIR: dl or ul"; exit 1; }
# cam-load uses DN port 5201, the port of the camera with CAM_DIR=dl (tools/traffic.sh:16)
[[ $CAM_DIR == ul ]] || ! sed 's/#.*//' "$scen" | awk '$2 == "cam-load"' | grep -q . || { echo "step cam-load needs CAM_DIR=ul"; exit 1; }

now() { date +%s.%N | cut -c1-14; }
nlines() { local n; n=$(wc -l <"$1" 2>/dev/null); echo "${n:-0}"; }
ueip() { ip netns exec "$1" ip -4 -o addr show dev "$2" 2>/dev/null | awk '{print $4}' | cut -d/ -f1; }
hub_out=$root/results/lab/hub.out

# --- TI requests (AF -> NEF), as tools/h3-ti-test.sh gpsi. Open subscriptions: ti_sub[<flow>] = ID ---------
declare -A ti_sub=()
ti_log=""
ti_post() { # <flow>
  local f=$1 body code loc t
  body='{"afServiceId":"core-exp-'"$f"'","dnn":"'"$DNN"'","snssai":{"sst":1,"sd":"'"${SNSSAI:2}"'"},"gpsi":"'"$(flow_gpsi "$f")"'",
"notificationDestination":"http://127.0.0.1:9099/ti-notify",
"trafficFilters":[{"flowId":1,"flowDescriptions":["'"$(flow_desc "$f")"'"]}],
"trafficRoutes":[{"dnai":"edge"}]}'
  t=$(now)
  code=$(curl -s -m 5 -D "$run/ti-$f-post-headers.txt" -o "$run/ti-$f-post-response.json" -w '%{http_code}' \
    -H 'Content-Type: application/json' -d "$body" "$nef")
  loc=$(awk 'tolower($1) == "location:" {print $2}' "$run/ti-$f-post-headers.txt" 2>/dev/null | tr -d '\r')
  echo "$t POST $f $code ${loc##*/}" >>"$ti_log"
  [[ $code == 201 && -n $loc ]] && ti_sub[$f]=${loc##*/}
}
ti_delete() { # <flow>
  local f=$1 id=${ti_sub[$1]:-} t code
  [[ -n $id ]] || { echo "$(now) DELETE $f - no subscription" >>"$ti_log"; return; }
  t=$(now)
  code=$(curl -s -m 5 -o /dev/null -w '%{http_code}' -X DELETE "$nef/$id")
  echo "$t DELETE $id $code" >>"$ti_log"
  [[ $code == 204 ]] && unset "ti_sub[$f]"
}

# core controller (mode ctrl): started at t0, runs for the timeline length (Core/ctrl/core_ctrl.py)
CTRL_PID=""
ctrl_start() { # <seconds> <t0> <delay rule min|share>
  env E2E_RUN_DIR="$run" E2E_CTRL_DURATION_S="$1" E2E_T0="$2" E2E_DELAY_RULE="$3" E2E_CAM_DIR="$CAM_DIR" \
    E2E_PROBE_INTERVAL_S="$(awk -v m="$PROBE_MS" 'BEGIN { printf "%g", m / 1000 }')" \
    E2E_NEF_URL="$nef" E2E_DNN="$DNN" \
    E2E_SNSSAI="$SNSSAI" E2E_ROB_GPSI="$(flow_gpsi rob)" E2E_ROB_DESC="$(flow_desc rob)" \
    E2E_CAM_GPSI="$(flow_gpsi cam)" E2E_CAM_DESC="$(flow_desc cam)" \
    E2E_ROB_5QI="$(flow_5qi rob)" E2E_CAM_5QI="$(flow_5qi cam)" \
    python3 -I -B "$root/Core/ctrl/core_ctrl.py" >"$run/ctrl.log" 2>&1 &
  CTRL_PID=$!
}
# wait at most 15 s for the controller end; then SIGTERM (it deletes its open TI subscriptions). Sets ctrl_end=yes
# if it ended by itself with exit code 0 (input of V9). Not in $( ): "wait" needs the controller as a child.
ctrl_wait() {
  local i rc
  ctrl_end=no
  [[ -n $CTRL_PID ]] || return
  for ((i = 0; i < 15; i++)); do kill -0 "$CTRL_PID" 2>/dev/null || break; sleep 1; done
  kill -0 "$CTRL_PID" 2>/dev/null && { kill -TERM "$CTRL_PID"; sleep 2; }
  wait "$CTRL_PID"; rc=$?; CTRL_PID=""
  [[ $rc -eq 0 ]] && ctrl_end=yes
}

# second camera stream (step cam-load): UDP UL UE1 -> DN port 5201, 1200-byte payload as tools/traffic.sh; the
# server serves one client (-1). cam_load <Mbit/s|off> [seconds]: a new value replaces the running stream.
CAMLOAD_PID=""
cam_load() {
  local ip
  if [[ -n $CAMLOAD_PID ]]; then kill -INT "$CAMLOAD_PID" 2>/dev/null; wait "$CAMLOAD_PID" 2>/dev/null; CAMLOAD_PID=""; fi
  [[ $1 == off ]] && return 0
  ip=$(ueip "$UE1_NS" ue1); [[ -n $ip ]] || return 1
  ip netns exec "$DN_NS" pkill -f "iperf3 -s -p 5201" 2>/dev/null
  ip netns exec "$DN_NS" iperf3 -s -p 5201 -1 -D || return 1
  sleep 0.3
  ip netns exec "$UE1_NS" iperf3 -c "$DN_IP" -p 5201 -B "$ip" -u -b "${1}M" -t "$2" -l 1200 -J \
    >"$run/cam-load-$(date +%H%M%S).json" 2>&1 &
  CAMLOAD_PID=$!; M_PIDS+=($!)
}

cleanup() {
  local f
  [[ -n $CTRL_PID ]] && { kill -TERM "$CTRL_PID" 2>/dev/null; sleep 2; }
  CAMLOAD_PID=""
  m_stop_all
  for f in "${!ti_sub[@]}"; do ti_delete "$f"; done   # the NEF keeps subscriptions in memory only
  n9_del; fault_del; rate_del; m_chain_del
  "$root/tools/lab-down.sh" >/dev/null 2>&1
  chown -R "$user": "$out" 2>/dev/null
}
trap cleanup EXIT

mkdir -p "$out"
head="time,scenario,mode,run,valid,why,n9_delay_ms,rt_min,rob_ul_p50,rob_ul_p99,rob_ul_in10,rob_ul_in9,rob_dl_p50,rob_dl_p99,rob_dl_in10,rob_dl_in9,rob_share_b,rob_gap_max_ms,rob_outage_ms,cam_tput_mbps,cam_core_loss_pct,cam_share_b,both_ok_pct,moves_rob,moves_cam,ti_post,ti_delete,rate_b_mbit,dir"
[[ -f $sum && $(head -1 "$sum") != "$head" ]] && mv "$sum" "$out/summary-old-$(date +%Y%m%d-%H%M%S).csv"
[[ -f $sum ]] || echo "$head" >"$sum"
first_line=$(($(nlines "$sum") + 1))

# Lab start for one run: <mode> <log file>. lab-up.sh starts the core if it does not run (CORE_MODE and UEROUTING
# go to Core/run-core.sh: tools/lab-up.sh:49-51).
lab_up() {
  local ur=""; [[ $1 == static ]] && ur=uerouting.static.yaml; [[ $1 == edge ]] && ur=uerouting.edge.yaml
  CORE_MODE=ulcl UEROUTING="$ur" SMF_LEVEL=warn A3_MODE=none HUB_DUS=2 HUB_UES=2 HUB_INIT="$HUB_INIT" LAB_MODE=hub \
    "$root/tools/lab-up.sh" >"$2" 2>&1
}
core_restart=no   # set by a failed V4: restart the core before the next run

run_one() { # <mode> <run number>
  local mode=$1 k=$2 valid=yes why="" t0 tend t step f dl du0=() u0=() h0 ev rob_gap="-" tp ctrl_end=no res
  local label=$1 rule=""
  # ctrl-min / ctrl-share: mode ctrl with the delay rule of the controller; label = name in run folder and summary
  case $1 in ctrl | ctrl-min) mode=ctrl rule=min label=ctrl-min ;; ctrl-share) mode=ctrl rule=share ;; esac
  M_ROB_PID="" M_CAM_PID="" M_PRB_PID="" CTRL_PID="" CAMLOAD_PID=""
  run="$out/$name-$label-$(date +%Y%m%d-%H%M%S)"
  mkdir -p "$run"; cp "$scen" "$run/"
  export VALID_LOG=$run/valid.txt; : >"$VALID_LOG"
  ti_log=$run/ti.log; : >"$ti_log"; ti_sub=()
  {
    echo "scenario=$name mode=$label run=$k N9_DELAY_MS=$N9_DELAY_MS CAM_DIR=$CAM_DIR CAM_RATE=$CAM_RATE SETTLE_S=$SETTLE_S PROBE_MS=$PROBE_MS RATE_B_MBIT=${RATE_B_MBIT:-none} HUB_INIT='$HUB_INIT' UE1_EXTRA='${UE1_EXTRA:-}' UE2_EXTRA='${UE2_EXTRA:-}'"
    echo "git $(sudo -u "$user" git -C "$root" rev-parse --short HEAD)$(sudo -u "$user" git -C "$root" diff --quiet HEAD || echo ' + uncommitted changes')"
  } >"$run/settings.txt"
  echo "== $name, mode $label, run $k: $run"

  # fresh RAN for each run; the core restarts only for another mode, or after a failed V4 or a failed start
  if [[ $core_restart == yes || "$(cat "$root/results/core/mode" 2>/dev/null)" != "$(mode_file_want "$mode")" ]]; then
    echo "   core (re)start for mode $mode"; "$root/tools/lab-down.sh" all >/dev/null 2>&1; core_restart=no
  else
    "$root/tools/lab-down.sh" >/dev/null 2>&1
  fi
  lab_up "$mode" "$run/lab-up.log"
  if ! v1_labstart "$run/lab-up.log" >/dev/null; then
    # as tools/scenario.sh:211-221: a stale UE context in the AMF can block a registration; a new core has none
    echo "   lab start failed - restart the core and try again"
    "$root/tools/lab-down.sh" all >/dev/null 2>&1
    lab_up "$mode" "$run/lab-up.log"
    : >"$VALID_LOG"
  fi
  v1_labstart "$run/lab-up.log" || { valid=no; why="V1 lab start"; }

  if [[ $valid == yes ]]; then
    v2_mode "$mode" "$root/results/core/mode"
    v3_oauth "$root/results/core/nrfcfg.effective.yaml" "$root/results/core/nef.log"
    v4_influence start || core_restart=yes
    v11_subscriber
    du0=(x "$(v_serving 1)" "$(v_serving 2)")
    m_chain_add || echo "V5 FAIL E2E_CORE counter chains not set" | tee -a "$VALID_LOG"
    n9_set "$N9_DELAY_MS" >>"$run/n9-pre.txt" 2>&1
    v12_n9 pre "$N9_DELAY_MS"
    n9_show >>"$run/n9-pre.txt" 2>&1
    if [[ -n $RATE_B_MBIT ]]; then
      rate_set b "$RATE_B_MBIT" >>"$run/rate-steps.txt" 2>&1 \
        && _vres V15 0 "start: rate limit PSA-B $RATE_B_MBIT Mbit/s (RATE_B_MBIT)" >/dev/null \
        || _vres V15 1 "start: rate limit PSA-B $RATE_B_MBIT Mbit/s failed (rate-steps.txt)" >/dev/null
    fi
    grep -q ' FAIL ' "$VALID_LOG" && valid=no
  fi

  if [[ $valid == yes ]]; then
    sleep "$SETTLE_S"
    echo "UE1 $(ueip "$UE1_NS" ue1) UE2 $(ueip "$UE2_NS" ue2)" >"$run/ue-ip-before.txt"
    for u in 1 2; do u0[u]=$(($(nlines "$root/results/f1-smoke/ue$u/ue$u.log") + 1)); done
    h0=$(nlines "$hub_out")
    m_n4_start "$run/n4.pcap"
    m_sampler_start "$run/counters.csv"
    sleep 1
    t0=$(now); tend=""
    m_robot "$scen_end" "$run/robot-irtt.txt"
    m_camera "$CAM_DIR" "$CAM_RATE" "$scen_end" "$run/camera.txt"
    if [[ $mode == ctrl ]]; then
      m_probe "$scen_end" "$run/probe-irtt.txt"
      ctrl_start "$scen_end" "$t0" "$rule"
    fi
    while read -r t step f fo; do
      dl=$(awk -v a="$t0" -v t="$t" -v n="$(now)" 'BEGIN { d = a + t - n; printf "%.3f", (d > 0 ? d : 0) }')
      sleep "$dl"
      [[ $step == end ]] && { tend=$(awk -v a="$t0" -v t="$t" 'BEGIN { printf "%.3f", a + t }'); break; }
      case $step in
        ti-post) ti_post "$f"; res=$(tail -1 "$ti_log") ;;
        ti-delete) ti_delete "$f"; res=$(tail -1 "$ti_log") ;;
        n9) tp=$(now)
            if n9_step "$f" >>"$run/n9-steps.txt" 2>&1; then res="$tp n9 $f ok"
            else res="$tp n9 $f FAILED"; _vres V12 1 "step n9 $f at t=$t failed (n9-steps.txt)" >/dev/null; fi ;;
        fault) tp=$(now); fx=$f
            # at "off": the netem counters (packets dropped by the fault) before the qdisc is removed
            if [[ $fo == on ]]; then fault_set "$fx" >>"$run/fault-steps.txt" 2>&1
            else fault_show >>"$run/fault-steps.txt" 2>&1; fault_del "$fx" >>"$run/fault-steps.txt" 2>&1; fi &&
              res="$tp fault $fx $fo ok" ||
              { res="$tp fault $fx $fo FAILED"; _vres V13 1 "step fault $fx $fo at t=$t failed (fault-steps.txt)" >/dev/null; } ;;
        rate) tp=$(now); fx=$f
            # before each change: the tbf counters (sent, dropped) of the limit until now
            rate_show >>"$run/rate-steps.txt" 2>&1
            if [[ $fo == off ]]; then rate_del "$fx" >>"$run/rate-steps.txt" 2>&1
            else rate_set "$fx" "$fo" >>"$run/rate-steps.txt" 2>&1; fi &&
              res="$tp rate $fx $fo ok" ||
              { res="$tp rate $fx $fo FAILED"; _vres V15 1 "step rate $fx $fo at t=$t failed (rate-steps.txt)" >/dev/null; } ;;
        cam-load) tp=$(now)
            if cam_load "$f" "$(awk -v e="$scen_end" -v t="$t" 'BEGIN { printf "%d", e - t }')"; then res="$tp cam-load $f ok"
            else res="$tp cam-load $f FAILED"; _vres V8 1 "step cam-load $f at t=$t failed" >/dev/null; fi ;;
      esac
      echo "  t=$t (at $(awk -v a="$t0" -v n="$(now)" 'BEGIN { printf "%.1f", n - a }') s) $step $f: $res" |
        tee -a "$run/timeline.log"
    done < <(sed 's/#.*//' "$scen" | awk '$1 ~ /^[0-9.]+$/' | sort -s -n -k1,1)
    m_wait_traffic
    cam_load off
    [[ $mode == ctrl ]] && ctrl_wait
    for f in "${!ti_sub[@]}"; do ti_delete "$f"; done   # a subscription left open by the timeline
    v12_n9 post "$n9_max" "$([[ $mode == edge ]] && echo nouse)"   # mode edge: both flows on PSA-B, no probe: no N9 packets
    fault_show >"$run/fault-post.txt" 2>&1
    rate_show >"$run/rate-post.txt" 2>&1
    n9_show >"$run/n9-post.txt" 2>&1
    echo "UE1 $(ueip "$UE1_NS" ue1) UE2 $(ueip "$UE2_NS" ue2)" >"$run/ue-ip-after.txt"
    sleep 11   # the hub rt line that covers the end (the hub writes one line per 10 s)
    tail -n +"$((h0 + 1))" "$hub_out" | grep '\[hub\] rt' >"$run/rt.txt"
    m_stop_all
    n9_del; fault_del; rate_del; m_chain_del
    v12_n9 gone
    v13_fault
    v15_rate

    for f in $FLOWS; do
      v5_exit "$run/counters.csv" "$t0" "$f" "$([[ $f == rob ]] && echo ul || echo "$CAM_DIR")" "$(exp_exit "$mode" "$f")" 500
    done
    v5_exit "$run/counters.csv" "$t0" rob dl "$(exp_exit "$mode" rob)" 500
    v6_rt "$run/rt.txt" "$tend"
    v7_session "$run/ue-ip-before.txt" "$run/ue-ip-after.txt" "$run/n4.pcap" "$t0" "$tend"
    v8_results "$run/robot-irtt.txt" "$run/camera.txt" $([[ $mode == ctrl ]] && echo "$run/probe-irtt.txt")
    [[ $mode == ctrl ]] && v9_ctrl "$ctrl_end" "$run/decisions.csv" "$run/ctrl-ti.log" \
      "$(awk -v d="$scen_end" -v n="$(wc -w <<<"$FLOWS")" 'BEGIN { printf "%d", (d - 2) * n }')"
    [[ $mode == ctrl ]] && v14_cal "$run" "$t0" "$first_step" "$N9_DELAY_MS"
    v4_influence end || core_restart=yes
    for u in 1 2; do
      v10_radio "$u" "$root/results/f1-smoke/ue$u/ue$u.log" "${u0[u]}" "${du0[u]}" "$(v_serving "$u")" "du$u"
    done
    grep -q ' FAIL ' "$VALID_LOG" && valid=no

    # KPIs (note section 7)
    {
      echo "t0=$t0 tend=$tend"
      m_kpi_robot "$run/robot-irtt.txt"
      m_kpi_camera "$run/camera.txt"
      python3 -I -B "$root/Core/exp/lib/kpi_phases.py" "$run" "$t0" "$tend" "$KPI_ROB_MIN_PCT" "$KPI_CAM_MAX_LOSS_PCT"
      echo "whole: $(m_share "$run/counters.csv" rob ul "$t0" "$tend") $(m_share "$run/counters.csv" cam "$CAM_DIR" "$t0" "$tend")"
      # interruption at each TI request and DELETE: robot packets sent from 1 s before to 3 s after
      local j; j=$(sed -n 's/^result: //p' "$run/robot-irtt.txt" | tail -1)
      [[ -s $j ]] && m_outage "$j" | tr ' ' '\n'
      while read -r tp ev _; do
        [[ -s $j ]] && echo "move $ev at $tp: $(m_gap "$j" "$(awk -v t="$tp" 'BEGIN { printf "%.3f", t - 1 }')" "$(awk -v t="$tp" 'BEGIN { printf "%.3f", t + 3 }')")"
      done < <(cat "$ti_log" "$run/ctrl-ti.log" 2>/dev/null | sort -n)
      # reaction of the controller to each N9 delay step: time to its first TI request after the step
      while read -r tp ev f _; do
        [[ $ev == n9 && $mode == ctrl ]] || continue   # no controller in b0 and static: no reaction line
        echo "react n9 $f at $(awk -v t="$tp" -v a="$t0" 'BEGIN { printf "%.1f", t - a }') s: $(awk -v t="$tp" '$1 > t { printf "%s %s after %.1f s", $2, $3, $1 - t; f = 1; exit } END { if (!f) print "no TI request" }' "$run/ctrl-ti.log" 2>/dev/null)"
      done < <(grep -o '[0-9.]* n9 [0-9]* [a-zA-Z]*$' "$run/timeline.log" 2>/dev/null)
    } >"$run/kpi.txt" 2>&1
    rob_gap=$(sed -n 's/^move .*gap_ms=\([0-9.]*\).*/\1/p' "$run/kpi.txt" | sort -n | tail -1)
  fi

  # summary line
  [[ $valid == no && -s $VALID_LOG ]] && why=$(grep ' FAIL ' "$VALID_LOG" | cut -c1-80 | paste -sd ';')
  why=${why//,/;}
  kpi_v() { local v; v=$(sed -n "s/^$1=//p" "$run/kpi.txt" 2>/dev/null | head -1); echo "${v:--}"; }
  share_v() { local v; v=$(grep -o "$1_share_b=[0-9.NA]*" "$run/kpi.txt" 2>/dev/null | head -1 | cut -d= -f2); echo "${v:--}"; }
  local rtm; rtm=$(sed -n 's/^V6 [A-Z]* hub rt min \([0-9.]*\).*/\1/p' "$VALID_LOG" | head -1)
  local np nd; np=$(cat "$ti_log" "$run/ctrl-ti.log" 2>/dev/null | awk '$2 == "POST" && $4 == 201' | wc -l)
  nd=$(cat "$ti_log" "$run/ctrl-ti.log" 2>/dev/null | awk '$2 == "DELETE" && $4 == 204' | wc -l)
  echo "$(date -Is),$name,$label,$k,$valid,\"$why\",$N9_DELAY_MS,${rtm:--},$(kpi_v rob_ul_p50),$(kpi_v rob_ul_p99),$(kpi_v rob_ul_in10),$(kpi_v rob_ul_in9),$(kpi_v rob_dl_p50),$(kpi_v rob_dl_p99),$(kpi_v rob_dl_in10),$(kpi_v rob_dl_in9),$(share_v rob_ul),${rob_gap:--},$(kpi_v rob_outage_max_ms),$(kpi_v cam_tput_mbps),$(kpi_v cam_core_loss_pct),$(share_v "cam_$CAM_DIR"),$(kpi_v both_ok_pct),$(kpi_v moves_rob),$(kpi_v moves_cam),$np,$nd,${RATE_B_MBIT:--},$(basename "$run")" >>"$sum"
  echo "   valid $valid${why:+ ($why)} | rt_min ${rtm:--} | robot UL p50 $(kpi_v rob_ul_p50) ms within 10 ms $(kpi_v rob_ul_in10) %, DL p50 $(kpi_v rob_dl_p50) ms within 10 ms $(kpi_v rob_dl_in10) % | robot share B $(share_v rob_ul), longest outage $(kpi_v rob_outage_max_ms) ms | camera $(kpi_v cam_tput_mbps) Mbit/s at the DN, core loss $(kpi_v cam_core_loss_pct) %, share B $(share_v "cam_$CAM_DIR") | both flows ok $(kpi_v both_ok_pct) % of s | moves robot $(kpi_v moves_rob) camera $(kpi_v moves_cam) | TI $np/$nd"
  cp "$root"/results/core/{smf,pcf,nef,udr}.log "$root/results/core/mode" "$root"/results/f1-smoke/ue{1,2}/ue{1,2}.log "$run/" 2>/dev/null
  for d in 1 2; do for f in du$d.log nrMAC_stats.log nrL1_stats.log; do t=du$d-$f; [[ $f == du$d.log ]] && t=$f; cp "$root/results/f1-smoke/du$d/$f" "$run/$t" 2>/dev/null; done; done
  n9_del; fault_del; rate_del; m_chain_del   # also after a run that was invalid before the timeline
  "$root/tools/lab-down.sh" >/dev/null 2>&1
  last_valid=$valid
}

# RUNS valid runs per mode; an invalid run is repeated (at most MAX_RETRY extra runs per mode)
for m in $MODES; do
  nv=0; k=0
  while ((nv < RUNS && k < RUNS + MAX_RETRY)); do
    k=$((k + 1))
    run_one "$m" "$k"
    [[ $last_valid == yes ]] && nv=$((nv + 1))
  done
  ((nv < RUNS)) && echo "   mode $m: only $nv of $RUNS valid runs after $k runs"
done
echo "== summary (results/core-exp/summary.csv)"
{ head -1 "$sum"; tail -n +"$first_line" "$sum"; } | cut -d, -f2-28 | column -t -s,
echo "== done"
