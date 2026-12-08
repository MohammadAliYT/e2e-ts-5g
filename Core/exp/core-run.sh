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
#                static = ULCL core with Core/config/uerouting.static.yaml: robot on PSA-B, camera on PSA-A
#                ctrl = as b0 and the core controller (AF) decides: not available before Stage 4
#   RUNS         valid runs per mode (default 1). An invalid run is repeated, at most MAX_RETRY extra runs per
#                mode (default 2).
#   N9_DELAY_MS  fixed delay on the N9 link I-UPF <-> PSA-A, each direction (default 0 = no delay; section 4.1)
#   CAM_DIR, CAM_RATE  camera flow direction and rate (default dl, 1M; tools/traffic.sh ue1)
#   SETTLE_S     seconds from the lab start to the timeline start (default 5)
# Scenario file: one step per line "<time s> <step>"; "#" starts a comment. Steps:
#   end                 timeline end (required); the robot and camera flows run from t = 0 to this time
#   ti-post <rob|cam>   TI request for the flow (AF -> NEF, GPSI of its UE, UDR path, DNAI "edge" = PSA-B)
#   ti-delete <rob|cam> DELETE of the TI subscription of the flow (back to PSA-A)
# Checks per run (note section 5; the run is valid only if all pass): V1-V8, V10-V12 (lib/valid.sh); V9 in
#   mode ctrl only. A failed V4 (TI data left in the UDR) restarts the core before the next run.
# Result: results/core-exp/<scenario>-<mode>-<time>/ (settings.txt, the scenario file, lab-up.log, valid.txt,
#   kpi.txt, counters.csv, n4.pcap, robot-irtt.txt, camera.txt, ti.log, timeline.log, n9-*.txt, rt.txt, core
#   and UE logs) and one line per run in results/core-exp/summary.csv.
set -uo pipefail
export LC_ALL=C   # as tools/scenario.sh: the awk number formats (LC_NUMERIC=de_DE on this host)
root=$(cd "$(dirname "$0")/../.." && pwd)
source "$root/Core/exp/lib/common.sh"
source "$root/Core/exp/lib/valid.sh"
source "$root/Core/exp/lib/measure.sh"
source "$root/Core/exp/lib/n9delay.sh"
name=${1:?usage: Core/exp/core-run.sh <scenario name, for example idle>}
scen="$root/Core/exp/scenarios/$name.txt"
MODES=${MODES:-b0}
RUNS=${RUNS:-1}
MAX_RETRY=${MAX_RETRY:-2}
N9_DELAY_MS=${N9_DELAY_MS:-0}
CAM_DIR=${CAM_DIR:-dl}
CAM_RATE=${CAM_RATE:-1M}
SETTLE_S=${SETTLE_S:-5}
user=${SUDO_USER:-root}
out="$root/results/core-exp"
sum="$out/summary.csv"
nef=http://127.0.0.5:8000/3gpp-traffic-influence/v1/e2e-af/subscriptions
HUB_INIT='loss ue1 du2 10;loss ue2 du1 10'   # UE1 near DU1, UE2 near DU2 (tools/lab-up.sh default)

[[ $EUID -eq 0 ]] || { echo "run with sudo"; exit 1; }
[[ -f $scen ]] || { echo "no scenario file $scen"; exit 1; }
scen_end=$(sed 's/#.*//' "$scen" | awk '$2 == "end" { print $1 }' | tail -1)
[[ $scen_end =~ ^[0-9]+$ ]] && ((scen_end >= 20)) || { echo "$scen: no line '<s> end' with s >= 20"; exit 1; }
bad=$(sed 's/#.*//' "$scen" | awk 'NF && !($1 ~ /^[0-9.]+$/ && ($2 == "end" || (($2 == "ti-post" || $2 == "ti-delete") && ($3 == "rob" || $3 == "cam")))) { print NR": "$0 }')
[[ -z $bad ]] || { echo "$scen: unknown steps: $bad"; exit 1; }
for m in $MODES; do
  case $m in b0 | static) ;; ctrl) echo "mode ctrl needs the core controller (Stage 4)"; exit 1 ;;
    *) echo "unknown mode: $m (b0, static, ctrl)"; exit 1 ;; esac
done
[[ $N9_DELAY_MS =~ ^[0-9]+$ ]] || { echo "N9_DELAY_MS: whole ms"; exit 1; }
[[ $CAM_DIR == dl || $CAM_DIR == ul ]] || { echo "CAM_DIR: dl or ul"; exit 1; }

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

cleanup() {
  local f
  m_stop_all
  for f in "${!ti_sub[@]}"; do ti_delete "$f"; done   # the NEF keeps subscriptions in memory only
  n9_del; m_chain_del
  "$root/tools/lab-down.sh" >/dev/null 2>&1
  chown -R "$user": "$out" 2>/dev/null
}
trap cleanup EXIT

mkdir -p "$out"
head="time,scenario,mode,run,valid,why,n9_delay_ms,rt_min,rob_ul_p50,rob_ul_p99,rob_ul_in10,rob_ul_in9,rob_dl_p50,rob_dl_p99,rob_dl_in10,rob_dl_in9,rob_share_b,rob_gap_max_ms,cam_rate_mbps,cam_loss_pct,cam_share_b,ti_post,ti_delete,dir"
[[ -f $sum && $(head -1 "$sum") != "$head" ]] && mv "$sum" "$out/summary-old-$(date +%Y%m%d-%H%M%S).csv"
[[ -f $sum ]] || echo "$head" >"$sum"
first_line=$(($(nlines "$sum") + 1))

# Lab start for one run: <mode> <log file>. lab-up.sh starts the core if it does not run (CORE_MODE and UEROUTING
# go to Core/run-core.sh: tools/lab-up.sh:49-51).
lab_up() {
  local ur=""; [[ $1 == static ]] && ur=uerouting.static.yaml
  CORE_MODE=ulcl UEROUTING="$ur" SMF_LEVEL=warn A3_MODE=none HUB_DUS=2 HUB_UES=2 HUB_INIT="$HUB_INIT" LAB_MODE=hub \
    "$root/tools/lab-up.sh" >"$2" 2>&1
}
core_restart=no   # set by a failed V4: restart the core before the next run

run_one() { # <mode> <run number>
  local mode=$1 k=$2 valid=yes why="" t0 tend t step f dl du0=() u0=() h0 ev rob_gap="-" tp
  run="$out/$name-$mode-$(date +%Y%m%d-%H%M%S)"
  mkdir -p "$run"; cp "$scen" "$run/"
  export VALID_LOG=$run/valid.txt; : >"$VALID_LOG"
  ti_log=$run/ti.log; : >"$ti_log"; ti_sub=()
  {
    echo "scenario=$name mode=$mode run=$k N9_DELAY_MS=$N9_DELAY_MS CAM_DIR=$CAM_DIR CAM_RATE=$CAM_RATE SETTLE_S=$SETTLE_S HUB_INIT='$HUB_INIT'"
    echo "git $(sudo -u "$user" git -C "$root" rev-parse --short HEAD)$(sudo -u "$user" git -C "$root" diff --quiet HEAD || echo ' + uncommitted changes')"
  } >"$run/settings.txt"
  echo "== $name, mode $mode, run $k: $run"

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
    while read -r t step f; do
      dl=$(awk -v a="$t0" -v t="$t" -v n="$(now)" 'BEGIN { d = a + t - n; printf "%.3f", (d > 0 ? d : 0) }')
      sleep "$dl"
      [[ $step == end ]] && { tend=$(awk -v a="$t0" -v t="$t" 'BEGIN { printf "%.3f", a + t }'); break; }
      case $step in ti-post) ti_post "$f" ;; ti-delete) ti_delete "$f" ;; esac
      echo "  t=$t (at $(awk -v a="$t0" -v n="$(now)" 'BEGIN { printf "%.1f", n - a }') s) $step $f: $(tail -1 "$ti_log")" |
        tee -a "$run/timeline.log"
    done < <(sed 's/#.*//' "$scen" | awk '$1 ~ /^[0-9.]+$/' | sort -s -n -k1,1)
    m_wait_traffic
    for f in "${!ti_sub[@]}"; do ti_delete "$f"; done   # a subscription left open by the timeline
    v12_n9 post "$N9_DELAY_MS"
    n9_show >"$run/n9-post.txt" 2>&1
    echo "UE1 $(ueip "$UE1_NS" ue1) UE2 $(ueip "$UE2_NS" ue2)" >"$run/ue-ip-after.txt"
    sleep 11   # the hub rt line that covers the end (the hub writes one line per 10 s)
    tail -n +"$((h0 + 1))" "$hub_out" | grep '\[hub\] rt' >"$run/rt.txt"
    m_stop_all
    n9_del; m_chain_del
    v12_n9 gone

    for f in $FLOWS; do
      v5_exit "$run/counters.csv" "$t0" "$f" "$([[ $f == rob ]] && echo ul || echo "$CAM_DIR")" "$(exp_exit "$mode" "$f")" 500
    done
    v5_exit "$run/counters.csv" "$t0" rob dl "$(exp_exit "$mode" rob)" 500
    v6_rt "$run/rt.txt" "$tend"
    v7_session "$run/ue-ip-before.txt" "$run/ue-ip-after.txt" "$run/n4.pcap" "$t0" "$tend"
    v8_results "$run/robot-irtt.txt" "$run/camera.txt"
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
      echo "whole: $(m_share "$run/counters.csv" rob ul "$t0" "$tend") $(m_share "$run/counters.csv" cam "$CAM_DIR" "$t0" "$tend")"
      # interruption at each TI request and DELETE: robot packets sent from 1 s before to 3 s after
      local j; j=$(sed -n 's/^result: //p' "$run/robot-irtt.txt" | tail -1)
      while read -r tp ev _; do
        [[ -s $j ]] && echo "move $ev at $tp: $(m_gap "$j" "$(awk -v t="$tp" 'BEGIN { printf "%.3f", t - 1 }')" "$(awk -v t="$tp" 'BEGIN { printf "%.3f", t + 3 }')")"
      done <"$ti_log"
    } >"$run/kpi.txt" 2>&1
    rob_gap=$(sed -n 's/^move .*gap_ms=\([0-9.]*\).*/\1/p' "$run/kpi.txt" | sort -n | tail -1)
  fi

  # summary line
  [[ $valid == no && -s $VALID_LOG ]] && why=$(grep ' FAIL ' "$VALID_LOG" | cut -c1-80 | paste -sd ';')
  why=${why//,/;}
  kpi_v() { local v; v=$(sed -n "s/^$1=//p" "$run/kpi.txt" 2>/dev/null | head -1); echo "${v:--}"; }
  share_v() { local v; v=$(grep -o "$1_share_b=[0-9.NA]*" "$run/kpi.txt" 2>/dev/null | head -1 | cut -d= -f2); echo "${v:--}"; }
  local rtm; rtm=$(sed -n 's/^V6 [A-Z]* hub rt min \([0-9.]*\).*/\1/p' "$VALID_LOG" | head -1)
  local np nd; np=$(awk '$2 == "POST" && $4 == 201' "$ti_log" | wc -l); nd=$(awk '$2 == "DELETE" && $4 == 204' "$ti_log" | wc -l)
  echo "$(date -Is),$name,$mode,$k,$valid,\"$why\",$N9_DELAY_MS,${rtm:--},$(kpi_v rob_ul_p50),$(kpi_v rob_ul_p99),$(kpi_v rob_ul_in10),$(kpi_v rob_ul_in9),$(kpi_v rob_dl_p50),$(kpi_v rob_dl_p99),$(kpi_v rob_dl_in10),$(kpi_v rob_dl_in9),$(share_v rob_ul),${rob_gap:--},$(kpi_v cam_rate_mbps),$(kpi_v cam_loss_pct),$(share_v "cam_$CAM_DIR"),$np,$nd,$(basename "$run")" >>"$sum"
  echo "   valid $valid${why:+ ($why)} | rt_min ${rtm:--} | robot UL p50 $(kpi_v rob_ul_p50) ms within 10 ms $(kpi_v rob_ul_in10) %, DL p50 $(kpi_v rob_dl_p50) ms within 10 ms $(kpi_v rob_dl_in10) % | robot share B $(share_v rob_ul) | camera $(kpi_v cam_rate_mbps) Mbit/s loss $(kpi_v cam_loss_pct) % share B $(share_v "cam_$CAM_DIR") | TI $np/$nd"
  cp "$root"/results/core/{smf,pcf,nef,udr}.log "$root/results/core/mode" "$root"/results/f1-smoke/ue{1,2}/ue{1,2}.log "$run/" 2>/dev/null
  n9_del; m_chain_del   # also after a run that was invalid before the timeline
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
{ head -1 "$sum"; tail -n +"$first_line" "$sum"; } | cut -d, -f2-23 | column -t -s,
echo "== done"
