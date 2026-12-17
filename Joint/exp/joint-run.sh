#!/usr/bin/env bash
# Joint runner (phase 6): plays RAN and core events on one clock and saves all logs. One line per run in
# results/joint/summary.csv. Design: notes/phase6-joint-controller.md sections 5, 6 and 8.
# It uses the functions of the pilots (Joint/pilots/lib.sh) and of the core runner (Core/exp/lib). It does not
# change them, so the results of phase 5 stay repeatable.
#   sudo -v && (sudo setsid nohup env MODES="both" Joint/exp/joint-run.sh idle > /tmp/joint.log 2>&1 < /dev/null &)
#   The run is done when the last line of /tmp/joint.log is "== done". About 2.5 min + the timeline per run.
# Argument: name of a timeline in Joint/exp/scenarios/ (format: Joint/exp/timeline.py).
# Settings (environment variables):
#   MODES     none | ran | core | both | joint | joint-new | joint-ml | joint-new-a2 | joint-ml-a2 (default "both") Both programs run and log in each mode; only the deciding
#             changes: the xApp decides in ran and both (E2E_DECIDE=1), the core controller in core and both
#             (E2E_POLICY=rules, else stay). joint: the joint controller decides the handovers and the PSA changes
#             (Joint/ctrl/joint_ctrl.py); the xApp only carries out its handover commands. joint-new: the same with the
#             new rules of 13 Dec (E2E_EARLY_HO, E2E_FAST_PSA, E2E_ECHO_RETURN, and from 20:00 on E2E_NOISE_BLOCK and
#             E2E_RADIO_C3, from 21:00 on E2E_SHARE_DU; from 14 Dec 15:00 on E2E_TARGET_CHECK; from 16 Dec 13:00 on
#             E2E_UE1_C3: replay of the 220 joint-new runs before it, same decisions in 218, the other 2 are ml-r19;
#             from 17 Dec 12:45 on E2E_LATE_SNR_FAST=on E2E_LATE_DROP_DB=99 (a2, Ali 17 Dec: night batch of 16/17 Dec,
#             +0.9 points "both good" against joint-new over 14 timelines; joint-ml also from then on);
#             Joint/ctrl/jconfig.py). Each run records the switches in controller-settings.txt. joint-ml (Ali, 16 Dec): joint-new with E2E_ML_ADVICE=on. The runner also starts the ML
#             advisor (ML/live/shadow.py --advice, model ML_MODEL); it writes ml_advice.csv and ml/ in the run folder.
#             joint-new-a2 (Ali, 16 Dec): joint-new with E2E_LATE_SNR_FAST=on E2E_LATE_DROP_DB=99: the late handover uses the UL SNR
#             of the last second, not the median of 5 s (Joint/ctrl/joint_rules/late.py, variant A2 of the offline replay).
#             joint-ml-a2 (Ali, 16 Dec): joint-ml and joint-new-a2 together (variant B), with the advisor as in joint-ml.
#             Since 17 Dec 12:45 joint-new-a2 = joint-new and joint-ml-a2 = joint-ml (kept for the runs of 16/17 Dec).
#   ML_MODEL  model folder for joint-ml and joint-ml-a2 (default ML/data/model-0216). Needs ML/.venv (ML/README.md).
#   RUNS      valid runs per mode (default 1). An invalid run is repeated, at most MAX_RETRY more runs (default 2).
#   CAM_RATE_MBIT   upload of UE1 (default 1; until 13 Dec 17:30 it was 4. With 4 the UL of UE2 is already weak before the first event)
#   RATE_B_MBIT     rate limit of PSA-B during the whole run, or off (default 6, as the two-flow runs of phase 5)
#   RAN_ENV, CORE_ENV   settings of one controller, for example CORE_ENV="E2E_C1_WINDOWS=2". Not with a plain
#             E2E_... variable: E2E_HOLD_S and E2E_FAIL_BLOCK_S have the same name in both controllers. Modes joint
#             and joint-new: only CORE_ENV (the xApp has no rules there; all values: Joint/ctrl/jconfig.py).
#   SRB1_LIMIT_MS   0 (default) = the CU of the lab. 100 = the CU waits at most 100 ms for a missing message on SRB1
#             (Controller/patches/oai-cu-srb1-reorder-limit.patch, pilot P5 of 14 Dec); it then uses build/cu-variant/srb1limit
#             (tools/build-cu-variant.sh). A run is INVALID if the limit did not reach the CU.
#   CU_BIN    another nr-softmodem for the CU only. settings.txt has the CU and the limit of each run.
#   UE_FIX    0 (default) = the UE program of the lab. 1 = both UEs with Controller/patches/oai-ue-dl-type-order.patch (pilot P7 of
#             14 Dec 16:15: UE2 no longer throws away DL blocks while it reads SIB1). Build, no sudo, lab down:
#             TARGET=nr-uesoftmodem tools/build-cu-variant.sh oai-ue-dl-type-order.patch uefix
#             settings.txt has the UE program of each run. Do not compare runs with and without it.
#   RAW_LOG   0 (default) or 1: the xApp also writes each MAC and RLC report (each 10 ms) to mac_raw.csv and rlc_raw.csv of the
#             run (E2E_RAW_DIR, Controller/xapp/e2e_ctrl/output/raw_csv.h). settings.txt: RAW_LOG and xapp_cpu_s (CPU time of the xApp).
# A3_MARGIN=60: with the default of 8 dB the CU hands over by itself (rrc_gNB_a3_report_only.c, emergency_reason).
#   Pilot P4 (13 Dec): no handover by the CU with 60 dB.
# Checks: V1 to V6, V9, V11 to V15 of the core runner (Core/exp/lib/valid.sh) and J1 to J7 (Joint/exp/joint_eval.py; J6 and J7 only mark a run).
#   Not used: V10 (no handover allowed; replaced by J2), V7 (same session) and V8 (both traffic results): a UE that
#   loses its link is a result of the mode. The answer of V7 is the summary column session_kept; J5 replaces V8.
# Files of a run and their columns: Joint/exp/DATA.md.
set -uo pipefail
source "$(dirname "$0")/../pilots/lib.sh"
exp=$root/Joint/exp
out=$root/results/joint
sum=$out/summary.csv
name=${1:?usage: Joint/exp/joint-run.sh <timeline, for example idle>}
scen=$exp/scenarios/$name.txt
MODES=${MODES:-both}
RUNS=${RUNS:-1}
MAX_RETRY=${MAX_RETRY:-2}
CAM_RATE_MBIT=${CAM_RATE_MBIT:-1}
RATE_B_MBIT=${RATE_B_MBIT:-6}
RAN_ENV=${RAN_ENV:-}
CORE_ENV=${CORE_ENV:-}
SRB1_LIMIT_MS=${SRB1_LIMIT_MS:-0}
CU_BIN=${CU_BIN:-}
[[ -z $CU_BIN && $SRB1_LIMIT_MS != 0 ]] && CU_BIN=$root/build/cu-variant/srb1limit/nr-softmodem-srb1limit
cu_bin=${CU_BIN:-$root/upstream/oai/cmake_targets/ran_build/build/nr-softmodem}   # what RAN/run-node.sh starts
UE_FIX=${UE_FIX:-0}
RAW_LOG=${RAW_LOG:-0}
ML_MODEL=$(realpath -m "${ML_MODEL:-$root/ML/data/model-0216}")
[[ $RAW_LOG == 0 || $RAW_LOG == 1 ]] || { echo "RAW_LOG: 0 or 1, not $RAW_LOG"; exit 1; }
ue_var=$root/build/cu-variant/uefix
UE_BIN=""; [[ $UE_FIX == 1 ]] && UE_BIN=$ue_var/nr-uesoftmodem-uefix
ue_bin=${UE_BIN:-$root/upstream/oai/cmake_targets/ran_build/build/nr-uesoftmodem}   # what UE/run-ue.sh starts

# --- checks before the first run ---
[[ $EUID -eq 0 ]] || { echo "run with sudo (usage: header of the script)"; exit 1; }
for m in $MODES; do
  case $m in none | ran | core | both) ;;
    joint | joint-new | joint-ml | joint-new-a2 | joint-ml-a2) [[ -z $RAN_ENV ]] || { echo "mode $m: use CORE_ENV, not RAN_ENV"; exit 1; } ;;
    *) echo "unknown mode: $m (none, ran, core, both, joint, joint-new, joint-ml, joint-new-a2, joint-ml-a2)"; exit 1 ;; esac
  if [[ $m == joint-ml* ]]; then
    [[ -x $root/ML/.venv/bin/python && -f $ML_MODEL/meta.json ]] || { echo "joint-ml: no ML/.venv or no model in $ML_MODEL"; exit 1; }
  fi
done
[[ $RUNS =~ ^[1-9][0-9]*$ && $MAX_RETRY =~ ^[0-9]+$ ]] || { echo "RUNS, MAX_RETRY: whole numbers"; exit 1; }
[[ $CAM_RATE_MBIT =~ ^[0-9]+(\.[0-9]+)?$ ]] || { echo "CAM_RATE_MBIT: Mbit/s"; exit 1; }
[[ $RATE_B_MBIT == off || $RATE_B_MBIT =~ ^[0-9]+(\.[0-9]+)?$ ]] || { echo "RATE_B_MBIT: Mbit/s or off"; exit 1; }
[[ $SRB1_LIMIT_MS =~ ^(0|[1-9][0-9]{0,3})$ ]] && ((SRB1_LIMIT_MS <= 3000)) || { echo "SRB1_LIMIT_MS: 0 to 3000"; exit 1; }
[[ -x $cu_bin ]] || { echo "CU not found: $cu_bin (build: tools/build-cu-variant.sh)"; exit 1; }
[[ $SRB1_LIMIT_MS == 0 ]] || grep -q 'e2e-ts srb1-limit' "$cu_bin" || { echo "this CU has no limit for SRB1: $cu_bin"; exit 1; }
[[ $UE_FIX == 0 || $UE_FIX == 1 ]] || { echo "UE_FIX: 0 or 1"; exit 1; }
[[ -x $ue_bin ]] || { echo "UE program not found: $ue_bin (build: header of the script)"; exit 1; }
# the patch adds no text to the program, so look in the source that the build used
[[ $UE_FIX == 0 ]] || grep -qrF 'oai-ue-dl-type-order.patch' "$ue_var/src" || { echo "built without the patch: $ue_bin"; exit 1; }
v=$(compgen -e | grep '^E2E_' | paste -sd ' ')
[[ -z $v ]] || { echo "use RAN_ENV or CORE_ENV, not: $v"; exit 1; }
for v in $RAN_ENV $CORE_ENV; do
  [[ $v =~ ^E2E_[A-Z0-9_]+=[^[:space:]]*$ ]] || { echo "RAN_ENV, CORE_ENV: E2E_NAME=value, not: $v"; exit 1; }
  # the mode sets these
  [[ $v =~ ^E2E_(DECIDE|POLICY)= ]] && { echo "$v: set by the mode"; exit 1; }
done
[[ -x $xapp ]] || { echo "xApp not built: $xapp"; exit 1; }
plan=$(python3 -I -B "$exp/timeline.py" "$scen" "$RATE_B_MBIT") || exit 1
hub_init=$(sed -n 's/^init|//p' <<<"$plan"); END=$(sed -n 's/^end|//p' <<<"$plan")
mapfile -t STEPS < <(sed -n 's/^step|//p' <<<"$plan")
# [c]: the pattern must not match this pgrep
pgrep -f 'Core/exp/[c]ore-run.sh|tools/[s]cenario.sh' >/dev/null && { echo "another runner is active"; exit 1; }
lock=/run/e2e-pilot.pid   # the lock of the pilots: one test at a time
[[ -s $lock ]] && kill -0 "$(cat "$lock")" 2>/dev/null && { echo "another test is active (PID $(cat "$lock"))"; exit 1; }
echo $$ >"$lock"
mkdir -p "$out" "$root/results/core-exp"   # core-exp: log of the irtt server (measure.sh m_irtt_server)
export A3_MARGIN=60

RUN_PID=""
finish() {
  trap - EXIT
  # the run in progress stops its controllers and the lab itself (run_cleanup)
  [[ -n $RUN_PID ]] && { kill -TERM "$RUN_PID" 2>/dev/null; wait "$RUN_PID" 2>/dev/null; }
  chown -R "$user": "$out" 2>/dev/null
  rm -f "$lock"
}
trap finish EXIT
trap 'exit 130' INT TERM

# --- one run (in its own subshell: stop_here of lib.sh ends only this run) ---
nap() { sleep "$1" & wait $!; }   # "wait" ends at once on a signal, a plain sleep does not
set_kv() { echo "$1" >>"$run/settings.txt"; }
event() { # <plan s> <real epoch> <side> <step> <ok|FAILED>
  local w; read -ra w <<<"$4"
  case ${w[0]} in
    loss) echo "$1,$2,$3,loss,${w[1]}-${w[2]},${w[3]},$5" ;;
    n9) ((${#w[@]} == 3)) || w=(n9 a "${w[1]}"); echo "$1,$2,$3,n9,${w[1]},${w[2]},$5" ;;
    cam-load) echo "$1,$2,$3,cam-load,ue1,${w[1]},$5" ;;
    *) echo "$1,$2,$3,${w[0]},${w[1]},${w[2]},$5" ;;
  esac >>"$run/events.csv"
  echo "  $(awk -v a="$t0" -v n="$2" 'BEGIN { printf "%.1f", n - a }') s  $4: $5"
}
hub_send() { # <commands, ";" between>: ok only if the hub answers "ok" to each (rfsim-hub.cpp)
  local n r; n=$(tr ';' '\n' <<<"$1" | wc -l)
  r=$(tr ';' '\n' <<<"$1" | ip netns exec "$RAN_NS" nc -q 1 127.0.0.1 4099)
  echo "hub $1 -> $(tr '\n' ' ' <<<"$r")" >>"$run/steps.txt"
  [[ $(grep -c '^ok' <<<"$r") == "$n" ]]
}
# second upload of UE1, as Core/exp/core-run.sh cam_load (DN port 5201: in the filter of the UE1 flow)
LOAD_PID=""
cam_load() { # <Mbit/s|off> <seconds>
  [[ -n $LOAD_PID ]] && { kill -INT "$LOAD_PID" 2>/dev/null; wait "$LOAD_PID" 2>/dev/null; LOAD_PID=""; }
  [[ $1 == off ]] && return 0
  local ip; ip=$(ueip 1); [[ -n $ip ]] || return 1
  ip netns exec "$DN_NS" pkill -f 'iperf3 -s -p 5201' 2>/dev/null
  ip netns exec "$DN_NS" iperf3 -s -p 5201 -1 -D || return 1
  sleep 0.3
  ip netns exec "$UE1_NS" iperf3 -c "$DN_IP" -p 5201 -B "$ip" -u -b "${1}M" -t "$2" -l 1200 -J \
    >"$run/ue1-extra-$(date +%H%M%S).json" 2>&1 &
  LOAD_PID=$!; M_PIDS+=($!)
}
core_step() { # <step> <plan s>
  local w; read -ra w <<<"$1"
  echo "== $2 s $1" >>"$run/steps.txt"
  case ${w[0]} in
    n9) if ((${#w[@]} == 3)); then n9_step "${w[2]}" "${w[1]}"; else n9_step "${w[1]}"; fi ;;
    rate) rate_show; if [[ ${w[2]} == off ]]; then rate_del "${w[1]}"; else rate_set "${w[1]}" "${w[2]}"; fi ;;
    fault) if [[ ${w[2]} == on ]]; then fault_set "${w[1]}"; else fault_show; fault_del "${w[1]}"; fi ;;
    cam-load) cam_load "${w[1]}" "$(awk -v e="$END" -v t="$2" 'BEGIN { printf "%d", e - t }')" ;;
  esac >>"$run/steps.txt" 2>&1
}
run_cleanup() {
  trap - EXIT
  stop_pid "$CORE_PID"; stop_pid "$XAPP_PID"; CORE_PID="" XAPP_PID=""   # the core controller deletes its TI data
  m_stop_all
  n9_del; fault_del; rate_del; m_chain_del
  cp "$root"/results/lab/{cu.out,hub.out,ric.out} "$(ue_log 1)" "$(ue_log 2)" "$root"/results/core/{smf,pcf,nef,udr}.log "$run/" 2>/dev/null
  local d f
  for d in 1 2; do for f in du$d.log nrMAC_stats.log nrL1_stats.log; do
    cp "$root/results/f1-smoke/du$d/$f" "$run/$([[ $f == du* ]] && echo "$f" || echo "du$d-$f")" 2>/dev/null
  done; done
  "$root/tools/lab-down.sh" >/dev/null 2>&1
}

run_one() { # <mode> <run number>; $run is set
  local mode=$1 x s t core hubc c tr rc hp cs ep decide=() new=() policy=stay cal prog=$root/Core/ctrl/core_ctrl.py
  trap run_cleanup EXIT
  trap 'exit 130' INT TERM
  export VALID_LOG=$run/valid.txt; : >"$VALID_LOG"
  cp "$scen" "$run/timeline.txt"
  {
    echo "scenario=$name"; echo "mode=$mode"; echo "run=$2"
    echo "git=$(sudo -u "$user" git -C "$root" rev-parse --short HEAD)$(sudo -u "$user" git -C "$root" diff --quiet HEAD || echo ' + uncommitted changes')"
    echo "CAM_RATE_MBIT=$CAM_RATE_MBIT"; echo "RATE_B_MBIT=$RATE_B_MBIT"; echo "PROBE_MS=$PROBE_MS"
    echo "A3_MARGIN=$A3_MARGIN"; echo "HUB_INIT=$hub_init"; echo "RAN_ENV=$RAN_ENV"; echo "CORE_ENV=$CORE_ENV"
    echo "CU_BIN=${cu_bin#"$root"/}"; echo "CU_SHA256=$(sha256sum <"$cu_bin" | cut -c1-16)"; echo "SRB1_LIMIT_MS=$SRB1_LIMIT_MS"
    echo "UE_BIN=${ue_bin#"$root"/}"; echo "UE_SHA256=$(sha256sum <"$ue_bin" | cut -c1-16)"; echo "UE_FIX=$UE_FIX"
    echo "RAW_LOG=$RAW_LOG"
    [[ $mode == joint-ml* ]] && echo "ML_MODEL=${ML_MODEL#"$root"/}"
  } >"$run/settings.txt"
  [[ $mode == ran || $mode == both ]] && decide=(E2E_DECIDE=1)
  [[ $mode == core || $mode == both ]] && policy=rules
  [[ $mode == joint* ]] && prog=$root/Joint/ctrl/joint_ctrl.py
  [[ $mode == joint-new ]] && new=(E2E_EARLY_HO=on E2E_FAST_PSA=on E2E_ECHO_RETURN=on E2E_NOISE_BLOCK=on E2E_RADIO_C3=on E2E_SHARE_DU=on E2E_TARGET_CHECK=on E2E_UE1_C3=on E2E_LATE_SNR_FAST=on E2E_LATE_DROP_DB=99)
  [[ $mode == joint-ml ]] && new=(E2E_EARLY_HO=on E2E_FAST_PSA=on E2E_ECHO_RETURN=on E2E_NOISE_BLOCK=on E2E_RADIO_C3=on E2E_SHARE_DU=on E2E_TARGET_CHECK=on E2E_UE1_C3=on E2E_ML_ADVICE=on E2E_LATE_SNR_FAST=on E2E_LATE_DROP_DB=99)
  [[ $mode == joint-new-a2 ]] && new=(E2E_EARLY_HO=on E2E_FAST_PSA=on E2E_ECHO_RETURN=on E2E_NOISE_BLOCK=on E2E_RADIO_C3=on E2E_SHARE_DU=on E2E_TARGET_CHECK=on E2E_UE1_C3=on E2E_LATE_SNR_FAST=on E2E_LATE_DROP_DB=99)
  [[ $mode == joint-ml-a2 ]] && new=(E2E_EARLY_HO=on E2E_FAST_PSA=on E2E_ECHO_RETURN=on E2E_NOISE_BLOCK=on E2E_RADIO_C3=on E2E_SHARE_DU=on E2E_TARGET_CHECK=on E2E_UE1_C3=on E2E_ML_ADVICE=on E2E_LATE_SNR_FAST=on E2E_LATE_DROP_DB=99)

  CU_BIN=$CU_BIN UE_BIN=$UE_BIN E2E_SRB1_REORDER_MS=$SRB1_LIMIT_MS pilot_lab b0 report "$hub_init"
  # /proc: the program that runs, not the one that was asked for
  (($(ls -l /proc/[0-9]*/exe 2>/dev/null | grep -cF -- "-> $ue_bin") >= 2)) || stop_here "the UEs do not run $ue_bin"
  if [[ $SRB1_LIMIT_MS != 0 ]]; then   # one line per UE, when the CU sets up SRB1
    for ((x = 0; x < 10; x++)); do
      (($(grep -c "e2e-ts srb1-limit.* at most $SRB1_LIMIT_MS ms" "$root/results/lab/cu.out") >= 2)) && break; sleep 1
    done
    ((x < 10)) || stop_here "the limit for SRB1 did not reach the CU"
  fi
  v3_oauth "$root/results/core/nrfcfg.effective.yaml" "$root/results/core/nef.log" >/dev/null
  v11_subscriber >/dev/null
  v12_n9 pre 0 >/dev/null
  # UE2 packets into each PSA: same chain and same place as the UE1 counter (Core/exp/lib/measure.sh m_chain_add).
  # The sampler finds each rule by its comment; the core controller does not read these columns.
  for x in a b; do
    ip netns exec "$(psa_ns "$x")" iptables -t mangle -A E2E_CORE_PSA -i upfgtp -p udp --dport "$(flow_ports rob)" \
      -m comment --comment "rob_psa_$x" || stop_here "UE2 counter at the PSA not set"
  done
  COUNTER_HEADER+=" rob_psa_a rob_psa_b"
  [[ $RATE_B_MBIT == off ]] || rate_set b "$RATE_B_MBIT" >>"$run/steps.txt" 2>&1 || stop_here "rate limit of PSA-B not set"
  grep -q ' FAIL ' "$VALID_LOG" && stop_here "a check failed before the timeline"
  # shellcheck disable=SC2086 # RAN_ENV is a list
  xapp_start "${decide[@]}" $RAN_ENV $([[ $RAW_LOG == 1 ]] && echo "E2E_RAW_DIR=$run")

  echo "UE1 $(ueip 1) UE2 $(ueip 2)" >"$run/ue-ip-before.txt"
  m_n4_start "$run/n4.pcap"
  m_sampler_start "$run/counters.csv"
  ep=()
  for x in a b; do read -r c s <<<"$(fault_ends "$x")"; ep+=("$x:ul:$c" "$x:dl:$s"); done
  python3 -I -B "$exp/queue_log.py" "$run/queue.csv" "${ep[@]}" 2>"$run/queue.err" & M_PIDS+=($!)
  ip netns exec "$UPF_NS" python3 -I -B "$exp/echo_log.py" "$run/echo.csv" "$UPF_CORE_IP" a="$PSA_A_CORE_IP" \
    b="$PSA_B_CORE_IP" 2>"$run/echo.err" & M_PIDS+=($!)
  # joint-ml, joint-ml-a2: the advisor waits for t0 in settings.txt, then forecasts each second at T + 0.2 s (ML/live/shadow.py)
  # OMP_NUM_THREADS=1 (17 Dec): without it, the start (import lightgbm, numpy) uses 2.7 s CPU in 0.4 s on 16 cores, because
  # libgomp starts one thread per CPU that spin-waits (GNU libgomp doc, OMP_NUM_THREADS and GOMP_SPINCOUNT); with it 0.36 s.
  # The forecasts do not change: shadow.py predicts with num_threads=1. Night batch of 16 Dec: 19 of 20 V6 fails of joint-ml-a2
  # were in the first rt window, which holds this start.
  [[ $mode == joint-ml* ]] && { env OMP_NUM_THREADS=1 "$root/ML/.venv/bin/python" "$root/ML/live/shadow.py" --run "$run" --advice --model "$ML_MODEL" \
    >"$run/ml.log" 2>&1 & M_PIDS+=($!); }
  sleep 1

  echo "t_plan,t_real,side,type,target,value,result" >"$run/events.csv"
  timeline_start   # sets t0 and writes it to settings.txt
  m_robot "$END" "$run/robot-irtt.txt"; m_camera ul "${CAM_RATE_MBIT}M" "$END" "$run/camera.txt"; m_probe "$END" "$run/probe-irtt.txt"
  # environment as Core/exp/core-run.sh ctrl_start
  # shellcheck disable=SC2086 # CORE_ENV is a list
  env E2E_RUN_DIR="$run" E2E_CTRL_DURATION_S="$END" E2E_T0="$t0" E2E_DELAY_RULE=min E2E_CAM_DIR=ul E2E_POLICY="$policy" \
    E2E_PROBE_INTERVAL_S="$(awk -v m="$PROBE_MS" 'BEGIN { printf "%g", m / 1000 }')" E2E_DNN="$DNN" E2E_SNSSAI="$SNSSAI" \
    E2E_ROB_GPSI="$(flow_gpsi rob)" E2E_ROB_DESC="$(flow_desc rob)" E2E_ROB_5QI="$(flow_5qi rob)" \
    E2E_CAM_GPSI="$(flow_gpsi cam)" E2E_CAM_DESC="$(flow_desc cam)" E2E_CAM_5QI="$(flow_5qi cam)" "${new[@]}" $CORE_ENV \
    python3 -I -B "$prog" >"$run/ctrl.log" 2>&1 &
  CORE_PID=$!

  until_s() { nap "$(awk -v a="$t0" -v t="$1" -v n="$(now)" 'BEGIN { d = a + t - n; printf "%.3f", (d > 0 ? d : 0) }')"; }
  for s in "${STEPS[@]}"; do
    IFS='|' read -r t core hubc <<<"$s"
    until_s "$t"
    tr=$(now); hp=""
    # the hub connection stays open for 1 s (nc -q 1): in the background, so that core steps of this time do not wait
    [[ -n $hubc ]] && { hub_send "$hubc" & hp=$!; }
    IFS=';' read -ra cs <<<"$core"
    for c in "${cs[@]}"; do
      x=$(now); core_step "$c" "$t"; rc=$?
      event "$t" "$x" core "$c" "$([[ $rc == 0 ]] && echo ok || echo FAILED)"
    done
    if [[ -n $hp ]]; then
      wait "$hp"; rc=$?
      IFS=';' read -ra cs <<<"$hubc"
      for c in "${cs[@]}"; do event "$t" "$tr" ran "$c" "$([[ $rc == 0 ]] && echo ok || echo FAILED)"; done
    fi
  done
  until_s "$END"
  tend=$(awk -v a="$t0" -v t="$END" 'BEGIN { printf "%.3f", a + t }')
  set_kv "end_ue1=$(v_serving 1)"; set_kv "end_ue2=$(v_serving 2)"
  set_kv "xapp_alive=$(kill -0 "$XAPP_PID" 2>/dev/null && echo yes || echo no)"
  # CPU time (user + system) of the xApp until here; fields 14, 15 of /proc/<pid>/stat (proc(5)), in clock ticks
  set_kv "xapp_cpu_s=$(awk -v hz="$(getconf CLK_TCK)" '{ printf "%.1f", ($14 + $15) / hz }' "/proc/$XAPP_PID/stat" 2>/dev/null)"
  m_wait_traffic
  cam_load off
  for ((x = 0; x < 15; x++)); do kill -0 "$CORE_PID" 2>/dev/null || break; sleep 1; done
  if kill -0 "$CORE_PID" 2>/dev/null; then stop_pid "$CORE_PID"; rc=1; else wait "$CORE_PID"; rc=$?; fi
  CORE_PID=""
  echo "UE1 $(ueip 1) UE2 $(ueip 2)" >"$run/ue-ip-after.txt"
  sleep 11   # the hub rt line that covers the end (one line per 10 s)
  tail -n +"$((H0 + 1))" "$hub_out" | grep '\[hub\] rt' >"$run/rt.txt"
  stop_pid "$XAPP_PID"; XAPP_PID=""
  m_stop_all
  rate_show >"$run/rate-post.txt" 2>&1; n9_show >"$run/n9-post.txt" 2>&1
  n9_del; fault_del; rate_del; m_chain_del

  {
    v12_n9 gone; v13_fault; v15_rate
    # start state: both UEs on PSA-A in the first 10 s
    v5_exit "$run/counters.csv" "$t0" rob ul a 500; v5_exit "$run/counters.csv" "$t0" rob dl a 500
    v5_exit "$run/counters.csv" "$t0" cam ul a 500
    v6_rt "$run/rt.txt" "$tend"
    v9_ctrl "$([[ $rc == 0 ]] && echo yes || echo no)" "$run/decisions.csv" "$run/ctrl-ti.log" \
      "$(awk -v d="$END" 'BEGIN { printf "%d", (d - 2) * 2 }')"
    v14_cal "$run" "$t0" 20 0   # no step before 20 s: checked by timeline.py
    v4_influence end
  } >/dev/null
  # same session: information, not a check (header)
  x=$(VALID_LOG="" v7_session "$run/ue-ip-before.txt" "$run/ue-ip-after.txt" "$run/n4.pcap" "$t0" "$tend")
  echo "$x" >"$run/session.txt"
  set_kv "session_kept=$([[ $x == "V7 PASS"* ]] && echo yes || echo no)"
  # file of the UE1 traffic (tools/traffic.sh writes it to results/traffic)
  x=$(grep -oE '/[^ )]+\.json' "$run/camera.txt" | tail -1); [[ -s $x ]] && cp "$x" "$run/ue1-iperf.json"
  # effective settings of both controllers, from the headers of their logs
  grep -h '^# ' "$run/decisions.csv" | sed 's/^# /core: /' >"$run/controller-settings.txt"
  if [[ -s $run/ran_decide.csv ]]; then grep -h '^# ' "$run/ran_decide.csv" | sed 's/^# /xapp: /'
  else echo "xapp: no decisions (E2E_DECIDE not set)"; fi >>"$run/controller-settings.txt"
  set_kv "tend=$tend"   # last: the evaluation needs a complete timeline
}

# --- all runs ---
for m in $MODES; do
  nv=0 k=0
  while ((nv < RUNS && k < RUNS + MAX_RETRY)); do
    k=$((k + 1))
    while run=$out/$name-$m-$(date +%Y%m%d-%H%M%S); [[ -e $run ]]; do sleep 1; done   # never two runs in one folder
    mkdir -p "$run"
    echo "== $name, mode $m, run $k: $run"
    run_one "$m" "$k" & RUN_PID=$!
    wait "$RUN_PID"; RUN_PID=""
    if grep -q '^tend=' "$run/settings.txt"; then
      python3 -I -B "$exp/joint_eval.py" checks "$run" >>"$run/valid.txt" 2>>"$run/eval.err" || echo "J0 FAIL evaluation stopped (eval.err)" >>"$run/valid.txt"
    else grep -q '^INVALID' "$run/valid.txt" || echo "INVALID the run stopped before the end" >>"$run/valid.txt"; fi
    why=$(grep -E ' FAIL |^INVALID' "$run/valid.txt" | cut -c1-120 | tr ',' ';' | paste -sd ';')
    valid=yes; [[ -n $why ]] && valid=no
    python3 -I -B "$exp/joint_eval.py" results "$run" "$sum" "$valid" "$why" 2>>"$run/eval.err" || echo "   evaluation stopped: $run/eval.err"
    [[ $valid == yes ]] && nv=$((nv + 1))
    # old UE contexts or TI data in the core: a new core has none (as Core/exp/core-run.sh run_one)
    grep -qE '^V[14] FAIL' "$run/valid.txt" && { echo "   core restart"; "$root/tools/lab-down.sh" all >/dev/null 2>&1; }
    chown -R "$user": "$run" "$sum" 2>/dev/null
  done
  ((nv < RUNS)) && echo "   mode $m: only $nv of $RUNS valid runs after $k runs"
done
echo "== done"
