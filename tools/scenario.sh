#!/usr/bin/env bash
# Scenario runner: plays a hub timeline (tools/scenarios/<name>.txt) on a fresh lab, once per mode and run.
# Each run is one line in results/scenario/summary.csv.
# Usage (runs in the background, survives an SSH drop):
#   sudo -v && (sudo setsid nohup env MODES="decide set1 set5" RUNS=1 tools/scenario.sh s1 > /tmp/scen.log 2>&1 < /dev/null &)
#   The run is done when /tmp/scen.log ends with "== done".
# Settings (environment variables):
#   MODES     modes to run (default "decide"):
#             decide = the UE sends A3 reports, the CU does not hand over, the controller rules decide
#                      (A3_MODE=report, E2E_DECIDE=1)
#             decide-base = as decide, with the phase 4 load rules off (E2E_LOAD=0): coverage and degradation
#                      rules only. Compare decide with decide-base to see what the load signals change.
#             mlb    = as decide, but the load rule moves (E2E_LOAD_MOVES=1: try, check after 6 s, undo).
#                      For S3 only: shows what a load move to the co-channel cell does (config.h LOAD_MOVES).
#             set1, set5 = 3GPP baselines (TR 36.839 sets): the CU hands over on the UE's A3 report
#             none   = B0: no A3 report config, no handover
#             The controller runs in every mode (it records KPM), but it hands over only in mode decide.
#   RUNS      valid runs per mode (default 1). An invalid run is repeated, at most MAX_RETRY extra runs
#             per mode (default 2).
#   SETTLE_S  seconds from the neighbour check to the timeline start (default 10)
#   IRTT      ue1 or ue2: irtt flow of this UE to the DN during the whole timeline (default off). Same flow as
#             tools/urllc.sh: 227-byte payload every 10 ms to $DN_IP:2112, the 5QI 82 flow of UE2 (test plan D2).
#             The ping already gives each UE UL data, so the flow does not change the input of the UL rules
#             (collect/rlc.c add_report: each RLC report counts as UL time). Result in the run folder: irtt.json,
#             irtt.txt (tools/irtt-summary.py: UL/DL one-way delay, share within 9 ms, lost packets = misses).
#             summary.csv does not change. With an irtt failure the run stays valid; irtt.txt shows the error.
# Scenario file: see tools/scenarios/s1.txt. A timeline line can also start traffic:
#   "<time s> traffic <ue1|ue2> <dl|ul> <rate> <seconds>" runs tools/traffic.sh in the background
#   (output in traffic.txt). Traffic still running at the end of the timeline is stopped.
# Checks per run (the run is valid only if all checks pass):
#   lab start (both UEs have an IP address), start state (UE1 on DU1, UE2 on DU2),
#   both UEs report their neighbour cell within 20 s (not in mode none: no measurement config),
#   hub real-time factor >= 0.98 in the timeline window (test plan D11). The hub writes one rt line at the end
#   of each 10 s interval (tools/rfsim-hub/rfsim-hub.cpp, "rt %.3f"). Only lines written at or before the
#   timeline end (t0 + the time of the "end" line) count, so the stop of the run is not checked (test plan
#   item 27, 6 Dec). rt.txt keeps all lines up to the stop; rt_min is from the counted lines only.
#   Recorded too: neigh_s = seconds until both UEs reported their neighbour; cu_fallbacks = handovers that
#   the CU started by itself in mode decide (oai-cu-a3-report-only.patch: "A3: ...: fallback, ..." lines and
#   the "fallback <n>" counts of the 10 s summary lines). In mode decide it must be 0: the controller decides.
# Counts per UE in the timeline window, from the UE log (OAI w46 openair2/RRC/NR_UE/rrc_UE.c):
#   handovers = "Processing reconfigurationWithSync", drops = "Initiating RRC re-establishment".
# Ping-pongs per UE: a handover followed by the next handover within 1 s (pp1) or 5 s (pp5). With two cells
#   the next handover always goes back to the cell the UE just left. 1 s = the minimum time of stay of the
#   3GPP mobility studies (TR 36.839); 5 s = a wider window. Times from the UE log: the UEs are started with
#   --log_config.global_log_options wall_clock (OAI w46 common/utils/LOG/log.c: a time stamp "s.us" before
#   each line; logging only, no change of the radio behaviour). "-" if the log has no time stamps.
# Ping per UE to the DN (data network) during the timeline, every 0.2 s: loss in % and the longest time
#   without a reply (gap, in s; about the interruption time of a handover or drop). The ping is also the
#   UE's traffic: without traffic the UE detects no radio link failure from RLC retransmissions (hypothesis,
#   B0 run of 3 Dec: UE1 stayed on DU1 at 10 dB with 0 drops).
# Result: results/scenario/<name>-<mode>-<time>/ (settings.txt with the git hash, the scenario file,
#   lab-up.log, timeline.log, ping1.txt, ping2.txt, ctrl.csv, ctrl_decide.csv, ctrl.log, rt.txt, cu.out, hub.out, ue1.log, ue2.log;
#   with IRTT also irtt.json, irtt.txt)
#   and one line per run in results/scenario/summary.csv.
set -uo pipefail
export LC_ALL=C
root=$(cd "$(dirname "$0")/.." && pwd)
source "$root/RAN/interfaces/lab.env"
ctrl="$root/upstream/oai/openair2/E2AP/flexric/build/examples/xApp/c/e2e_ctrl/e2e_ctrl"
name=${1:?usage: tools/scenario.sh <scenario name, for example s1>}
scen="$root/tools/scenarios/$name.txt"
MODES=${MODES:-decide}
RUNS=${RUNS:-1}
MAX_RETRY=${MAX_RETRY:-2}
last_valid=no   # set by run_one
SETTLE_S=${SETTLE_S:-10}
IRTT=${IRTT:-}
IRTT_PORT=2112
RT_MIN=0.98
user=${SUDO_USER:-root}
out="$root/results/scenario"
sum="$out/summary.csv"
ue_log() { echo "$root/results/f1-smoke/ue$1/ue$1.log"; }
hub_out="$root/results/lab/hub.out"
ctrl_pid=""

[[ $EUID -eq 0 ]] || { echo "start the script with sudo (see usage)"; exit 1; }
[[ -f $scen ]] || { echo "no scenario file: $scen"; exit 1; }
[[ -x $ctrl ]] || { echo "controller not built: $ctrl"; exit 1; }
[[ -z $IRTT || $IRTT == ue1 || $IRTT == ue2 ]] || { echo "IRTT must be ue1, ue2 or empty"; exit 1; }
scen_end=$(sed 's/#.*//' "$scen" | awk '$2 == "end" { print $1 }' | tail -1)
[[ -z $IRTT || -n $scen_end ]] || { echo "IRTT needs an \"end\" line in $scen (irtt duration)"; exit 1; }
[[ -z $IRTT ]] || command -v irtt >/dev/null || { echo "IRTT set, but irtt is not installed"; exit 1; }
ss -HlnS | grep -q ':38412' || { echo "core not running - start the lab once with tools/lab-up.sh first"; exit 1; }
for m in $MODES; do
  case $m in decide | decide-base | mlb | set1 | set5 | none) ;; *) echo "unknown mode: $m (decide, decide-base, mlb, set1, set5, none)"; exit 1 ;; esac
done
grep -Eq '^[0-9.]+ +end *$' "$scen" || { echo "no end line in $scen"; exit 1; }
pgrep -x e2e_ctrl >/dev/null && { echo "e2e_ctrl runs already - stop it first (one xApp at a time)"; exit 1; }

# start state: init lines of the scenario (default: UE1 near DU1, UE2 near DU2)
init=$(sed -n 's/#.*//; s/^init  *//p' "$scen" | sed 's/ *$//' | paste -sd ';')
init=${init:-loss ue1 du2 10;loss ue2 du1 10}

hub() { echo "$*" | ip netns exec "$RAN_NS" nc -q 1 127.0.0.1 4099 >/dev/null; }
serving() { # DUs on which CU UE ID $1 is in-sync
  local s=""
  for d in du1 du2; do
    grep -q "CU-UE-ID $1 in-sync" "$root/results/f1-smoke/$d/nrMAC_stats.log" 2>/dev/null && s+="$d,"
  done
  s=${s%,}; echo "${s:-none}"; }
nlines() { local n; n=$(wc -l <"$1" 2>/dev/null); echo "${n:-0}"; }
count() { # <file> <first line> <text>: number of lines from <first line> on that contain <text>
  local n; n=$(tail -n +"$2" "$1" 2>/dev/null | grep -cF "$3"); echo "${n:-0}"; }
now() { date +%s.%N; }
pingpong() { # <UE log> <first line> <window s>: handovers followed by the next one within <window> s
  local t
  t=$(tail -n +"$2" "$1" 2>/dev/null | grep -F 'Processing reconfigurationWithSync' | grep -oE '^[^ ]*[0-9]{10}\.[0-9]{6}' |
      grep -oE '[0-9]{10}\.[0-9]{6}')
  local nh; nh=$(tail -n +"$2" "$1" 2>/dev/null | grep -cF 'Processing reconfigurationWithSync')
  [[ $(grep -c . <<<"$t") == "${nh:-0}" || ${nh:-0} == 0 ]] || { echo "-"; return; }   # no time stamps
  awk -v w="$3" 'NR > 1 && $1 - p <= w { n++ } { p = $1 } END { print n + 0 }' <<<"$t"; }
ping_eval() { # <ping -D output> <ping start, s> <ping stop, s>: "<loss %> <longest time without a reply, s>"
  # The gap includes the time from the start to the first reply and from the last reply to the stop: a UE
  # that loses its link until the end has one long gap (4 Dec S4 baselines: before this, only the gaps
  # between two replies were counted, so such an outage did not show).
  awk -v s="$2" -v e="$3" '/bytes from/ { t = substr($1, 2, length($1) - 2) + 0; if (!f) f = t; if (p) { g = t - p; if (g > m) m = g }; p = t }
       /packets transmitted/ { tx = $1; rx = $4 }
       END { if (!tx) { print "- -"; exit } if (!p) { printf "100 %.1f\n", e - s; exit }
             if (f - s > m) m = f - s; if (e - p > m) m = e - p
             printf "%.1f %.1f\n", 100 * (tx - rx) / tx, m }' "$1"; }

stop_ctrl() {
  [[ -n $ctrl_pid ]] || return 0
  kill -TERM "$ctrl_pid" 2>/dev/null   # e2e_ctrl stops on one SIGTERM (Controller/xapp/e2e_ctrl/main.c)
  # ... except when it never reached the RIC: then main.c loops on try_stop_xapp_api() and the FlexRIC signal
  # handler only unblocks xapp_wait_end_api() (e42_xapp_api.c). 5 Dec: the RIC stopped at the start, the
  # controller hung, the runner waited for ever. So: SIGKILL after 10 s.
  local i
  for ((i = 0; i < 10; i++)); do kill -0 "$ctrl_pid" 2>/dev/null || break; sleep 1; done
  if kill -0 "$ctrl_pid" 2>/dev/null; then
    echo "   controller did not stop 10 s after SIGTERM: SIGKILL"
    kill -KILL "$ctrl_pid" 2>/dev/null
  fi
  wait "$ctrl_pid" 2>/dev/null
  ctrl_pid=""; }
ipid=""; irtt_err=""; irtt_ns=""   # irtt client PID of the current run (global: the exit trap stops it)
ping_pids=""   # ping PIDs of the current run (global: the exit trap stops them; a ping left running keeps its UE
               # namespace alive after "ip netns delete" (man ip-netns), so netns.sh up failed on 7 Dec)
traffic_pids=""   # tools/traffic.sh PIDs of the current run (global: the exit trap stops them and their iperf3)
cleanup() {
  [[ -n $ipid ]] && kill -INT "$ipid" 2>/dev/null
  [[ -n $ping_pids ]] && kill -INT $ping_pids 2>/dev/null
  if [[ -n $traffic_pids ]]; then   # iperf3 clients (as the normal stop after the timeline), then tools/traffic.sh
    pkill -INT -f "iperf3 -c [^ ]+ -p 520[1-4] " 2>/dev/null; sleep 1; kill $traffic_pids 2>/dev/null
  fi
  stop_ctrl
  "$root/tools/lab-down.sh" >/dev/null 2>&1
  chown -R "$user": "$out" 2>/dev/null; }
trap cleanup EXIT

mkdir -p "$out"
head="time,scenario,mode,run,valid,why,rt_min,ue1_ho,ue2_ho,ue1_drops,ue2_drops,ue1_loss_pct,ue2_loss_pct,ue1_gap_s,ue2_gap_s,ue1_pp1,ue2_pp1,ue1_pp5,ue2_pp5,ue1_end,ue2_end,ctrl_sent,ctrl_confirmed,cu_fallbacks,neigh_s,result,dir"
# an older summary with other columns: keep it under a new name
[[ -f $sum && $(head -1 "$sum") != "$head" ]] && mv "$sum" "$out/summary-old-$(date +%Y%m%d-%H%M%S).csv"
[[ -f $sum ]] || echo "$head" >"$sum"
first_line=$(($(nlines "$sum") + 1))

# irtt (IRTT set), as tools/urllc.sh: the server runs in the DN namespace on port 2112 with option -i 0 (else
# irtt refuses a 10 ms interval); it is started once and stays up. The UE namespaces have no route to the DN
# (the ping uses -I), so set a host route; a lab start makes the UE interface again, so set it on each run.
irtt_setup() {
  local v=UE${IRTT#ue}_NS
  irtt_ns=${!v}
  if ! ip netns exec "$DN_NS" ss -Hlun "sport = :$IRTT_PORT" | grep -q .; then
    ip netns exec "$DN_NS" setsid nohup irtt server -b "$DN_IP:$IRTT_PORT" -i 0 >"$out/irtt-server.log" 2>&1 </dev/null &
    sleep 1
    ip netns exec "$DN_NS" ss -Hlun "sport = :$IRTT_PORT" | grep -q . ||
      { irtt_err="irtt server did not start, see $out/irtt-server.log"; return; }
  fi
  ip netns exec "$irtt_ns" ip route replace "$DN_IP/32" dev "$IRTT" || irtt_err="route to $DN_IP in $irtt_ns failed"
}
# The client stops sending at the timeline end and then waits 3 s for late replies (--wait=3s). Not the default
# "3x4s" (3 x the largest RTT): after a radio link failure the RTT reaches 7-11 s and the wait 20-23 s (6 Dec).
# A signal in this wait makes irtt 0.9.0 exit 1 without irtt.json (client.go wait() returns ctx.Err(),
# irtt_client.go runClientCLI calls exitOnError before writeResultJSON). A reply later than 3 s counts as lost,
# and tools/irtt-summary.py counts lost packets as misses, so the result does not change.
# Wait at most 20 s, then stop the client with SIGINT (only a stop in the send phase still writes irtt.json).
irtt_end() {
  local i rc
  if [[ -n $ipid ]]; then
    for ((i = 0; i < 20; i++)); do kill -0 "$ipid" 2>/dev/null || break; sleep 1; done
    if kill -0 "$ipid" 2>/dev/null; then
      irtt_err="irtt client stopped by the runner"; kill -INT "$ipid"; sleep 2; kill -KILL "$ipid" 2>/dev/null
    fi
    wait "$ipid"; rc=$?
    ipid=""
    [[ $rc -eq 0 ]] || irtt_err="${irtt_err:+$irtt_err; }irtt client exit $rc"
    [[ -s $run/irtt.json ]] && python3 -I "$root/tools/irtt-summary.py" "$run/irtt.json" >>"$run/irtt.txt" 2>&1
    [[ -s $run/irtt.json ]] || irtt_err="${irtt_err:+$irtt_err; }no irtt.json"
  fi
  [[ -n $irtt_err ]] && echo "irtt error: $irtt_err" >>"$run/irtt.txt"
}

run_one() { # <mode> <run number>
  local mode=$1 k=$2 a3=$1 run valid=yes why="" rt_min="" result="-" u0=() h=() d=() e=()
  local ps pe p1=() p5=() hub0 cu0 fb=- nw=- t0 t dl cmd i sent=0 conf=0 envs ns pp=() lo=() gp=() tp=() parts hubc p tu td tr ts
  [[ $mode == decide || $mode == decide-base || $mode == mlb ]] && a3=report
  run="$out/$name-$mode-$(date +%Y%m%d-%H%M%S)"
  mkdir -p "$run"
  cp "$scen" "$run/"
  {
    echo "scenario=$name mode=$mode run=$k A3_MODE=$a3 SETTLE_S=$SETTLE_S HUB_INIT='$init' IRTT=${IRTT:-off}"
    # git as the user: git refuses a repository of another owner (safe.directory)
    echo "git $(sudo -u "$user" git -C "$root" rev-parse --short HEAD)$(sudo -u "$user" git -C "$root" diff --quiet HEAD || echo ' + uncommitted changes')"
  } >"$run/settings.txt"
  echo "== $name, mode $mode, run $k: $run"

  "$root/tools/lab-down.sh" >/dev/null 2>&1
  lab_up "$a3" "$run/lab-up.log"
  if [[ $(grep -cE 'ok +UE[12] has IP' "$run/lab-up.log") != 2 ]]; then
    # A stale UE context in the AMF can block a registration: 4 Dec, after a UE was lost, amf.log showed
    # "Unknown transition [From: DeregistrationInitiated, Event: Gmm Message]" for UE2 and UE2 got no IP address.
    # A new core has no old contexts: restart it (lab-down.sh all) and try once more.
    echo "   lab start failed - restart the core and try again"
    "$root/tools/lab-down.sh" all >/dev/null 2>&1
    lab_up "$a3" "$run/lab-up-2.log"
    why="core restarted at start"
    [[ $(grep -cE 'ok +UE[12] has IP' "$run/lab-up-2.log") == 2 ]] || { valid=no; why="lab start failed (also after a core restart)"; }
  fi
  local e2n
  e2n=$(cat "$run"/lab-up*.log 2>/dev/null | grep -aoE 'E2 setups at RIC: [0-9]+' | tail -1 | grep -oE '[0-9]+$')
  if [[ $valid == no ]]; then
    :
  elif [[ ${e2n:-0} != 3 ]]; then
    # CU, DU1 and DU2 must be at the RIC, else the controller sees nothing. 5 Dec 12:44: only 1 E2 setup, the
    # RIC log (results/lab/ric.out) ended during it (cause not known). Copy the RIC log for the analysis.
    valid=no; why="E2 setups at RIC: ${e2n:-none} (want 3)"
    cp "$root/results/lab/ric.out" "$run/" 2>/dev/null
  elif [[ $(serving 1) != du1 || $(serving 2) != du2 ]]; then
    valid=no; why="start state: ue1 on $(serving 1), ue2 on $(serving 2)"
  fi

  if [[ $valid == yes ]]; then
    envs=(E2E_CSV="$run/ctrl.csv" XAPP_DURATION=3600)
    [[ $mode == decide ]] && envs+=(E2E_DECIDE=1)
    [[ $mode == decide-base ]] && envs+=(E2E_DECIDE=1 E2E_LOAD=0)
    [[ $mode == mlb ]] && envs+=(E2E_DECIDE=1 E2E_LOAD_MOVES=1)
    ip netns exec "$RAN_NS" env "${envs[@]}" "$ctrl" >"$run/ctrl.log" 2>&1 &
    ctrl_pid=$!
    if [[ $mode != none ]]; then   # mode none: no A3 report config, so no neighbour measurement
      for ((i = 0; i < 20; i++)); do
        [[ $(count "$(ue_log 1)" 1 'neighbour PCI 1 ADDED') -ge 1 && $(count "$(ue_log 2)" 1 'neighbour PCI 0 ADDED') -ge 1 ]] && break
        sleep 1
      done
      ((i < 20)) && nw=$i || { valid=no; why="neighbour not reported within 20 s"; }
    fi
    sleep "$SETTLE_S"
    kill -0 "$ctrl_pid" 2>/dev/null || { valid=no; why="controller stopped - see ctrl.log"; ctrl_pid=""; }
  fi

  if [[ $valid == yes ]]; then
    for u in 1 2; do u0[u]=$(($(nlines "$(ue_log "$u")") + 1)); done
    hub0=$(($(nlines "$hub_out") + 1))
    cu0=$(($(nlines "$root/results/lab/cu.out") + 1))
    ipid=""; irtt_err=""
    [[ -n $IRTT ]] && irtt_setup
    ps=$(now)
    for u in 1 2; do
      ns=UE${u}_NS
      ip netns exec "${!ns}" ping -D -n -i 0.2 -W 1 -I "ue$u" "$DN_IP" >"$run/ping$u.txt" 2>&1 &
      pp[u]=$!
    done
    ping_pids="${pp[1]} ${pp[2]}"
    sleep 1
    t0=$(now)
    tend=""   # planned timeline end (epoch s): the rt check uses only hub rt lines up to this time
    if [[ -n $IRTT && -z $irtt_err ]]; then
      # sends from now to the timeline end; then irtt waits 3 s for late replies (see irtt_end)
      ip netns exec "$irtt_ns" irtt client -i 10ms -d "${scen_end}s" --wait=3s -l 227 -q -o "$run/irtt.json" "$DN_IP:$IRTT_PORT" \
        >"$run/irtt.txt" 2>&1 &
      ipid=$!
    fi
    while read -r t cmd; do
      # brackets: without them awk reads "d > 0" as output redirection to a file "0" (3 Dec 2026)
      dl=$(awk -v a="$t0" -v t="$t" -v n="$(now)" 'BEGIN { d = a + t - n; printf "%.3f", (d > 0 ? d : 0) }')
      [[ $dl =~ ^[0-9]+\.[0-9]+$ ]] || { valid=no; why="timeline timing failed (delay '$dl')"; break; }
      sleep "$dl"
      [[ $cmd == end ]] && { tend=$(awk -v a="$t0" -v t="$t" 'BEGIN { printf "%.3f", a + t }'); break; }
      # traffic lines start tools/traffic.sh; all hub commands of this time go in one connection (nc -q 1 waits 1 s)
      hubc=""
      IFS=';' read -r -a parts <<<"$cmd"
      for p in "${parts[@]}"; do
        if [[ $p == traffic\ * ]]; then
          read -r _ tu td tr ts <<<"$p"
          "$root/tools/traffic.sh" "$tu" "$td" "$tr" "$ts" >>"$run/traffic.txt" 2>&1 &
          tp+=($!); traffic_pids+=" $!"
        else
          hubc+="$p"$'\n'
        fi
      done
      [[ -n $hubc ]] && hub "$hubc"
      # planned time and real time since the timeline start: the log shows that the timing worked
      echo "  t=$t (at $(awk -v a="$t0" -v n="$(now)" 'BEGIN { printf "%.1f", n - a }') s) $cmd" | tee -a "$run/timeline.log"
    done < <(sed 's/#.*//' "$scen" | awk '$1 ~ /^[0-9.]+$/' | sort -s -n -k1,1 |
      awk '{ t = $1; $1 = ""; sub(/^ +/, "") } NR > 1 && t == p { c = c ";" $0; next } NR > 1 { print p, c } { p = t; c = $0 } END { if (NR) print p, c }')

    # traffic still running (a UE without a link keeps its iperf3 waiting for ever): stop it, wait at most 10 s
    if ((${#tp[@]})); then
      pkill -INT -f "iperf3 -c [^ ]+ -p 520[1-4] " 2>/dev/null
      for ((i = 0; i < 10; i++)); do
        for p in "${tp[@]}"; do kill -0 "$p" 2>/dev/null && break; done || break
        sleep 1
      done
      for p in "${tp[@]}"; do kill "$p" 2>/dev/null; wait "$p" 2>/dev/null; done
    fi
    traffic_pids=""
    [[ -n $IRTT ]] && irtt_end
    for u in 1 2; do
      pe=$(now)
      kill -INT "${pp[u]}" 2>/dev/null; wait "${pp[u]}" 2>/dev/null   # SIGINT: ping prints its summary
      read -r "lo[u]" "gp[u]" < <(ping_eval "$run/ping$u.txt" "$ps" "$pe")
      ping_pids=${ping_pids/${pp[u]}/}
      h[u]=$(count "$(ue_log "$u")" "${u0[u]}" 'Processing reconfigurationWithSync')
      d[u]=$(count "$(ue_log "$u")" "${u0[u]}" 'Initiating RRC re-establishment')
      p1[u]=$(pingpong "$(ue_log "$u")" "${u0[u]}" 1)
      p5[u]=$(pingpong "$(ue_log "$u")" "${u0[u]}" 5)
      e[u]=$(serving "$u")
    done
    stop_ctrl
    sent=$(grep -c 'CONTROL sent' "$run/ctrl.log"); conf=$(grep -c 'confirmed after' "$run/ctrl.log")
    fb=$(tail -n +"$cu0" "$root/results/lab/cu.out" | awk '/a3-report-only\] UE [0-9]+ A3: .*: fallback/ { n++ }
      /a3-report-only\] UE [0-9]+ periodical checks/ && match($0, /fallback [0-9]+/) { n += substr($0, RSTART + 9, RLENGTH - 9) }
      END { print n + 0 }')
    tail -n +"$hub0" "$hub_out" | grep '\[hub\] rt' >"$run/rt.txt"
    [[ -n $tend ]] || tend=$(now)   # no "end" line: the timeline ended after its last command
    # hub time stamps are local HH:MM:SS.mmm: compare them as seconds of the day with tend (a run can pass midnight)
    tsod=$(awk -v e="$tend" -v m="$(date -d "$(date -d "@${tend%.*}" +%F) 00:00" +%s)" 'BEGIN { printf "%.3f", e - m }')
    rt_min=$(awk -v e="$tsod" '{ split($1, c, ":"); d = c[1] * 3600 + c[2] * 60 + c[3] - e
      if (d > 43200) d -= 86400; else if (d < -43200) d += 86400
      if (d <= 0) print $4 }' "$run/rt.txt" | sort -n | head -1)
    if [[ -z $rt_min ]]; then valid=no; why="no hub rt line in the timeline window"
    elif ! awk -v r="$rt_min" -v m="$RT_MIN" 'BEGIN { exit !(r >= m) }'; then valid=no; why="rt $rt_min < $RT_MIN"
    fi

    # expect lines for this mode: all must pass
    local em eu edu emax n=0 bad=""
    while read -r _ em eu edu emax; do
      [[ $em == "$mode" ]] || continue
      n=$((n + 1)); u=${eu#ue}
      [[ ${e[u]} == "$edu" ]] || bad+=" $eu end ${e[u]} (expected $edu);"
      ((h[u] <= emax)) || bad+=" $eu ${h[u]} handovers (max $emax);"
      ((d[u] == 0)) || bad+=" $eu ${d[u]} drops;"
    done < <(sed 's/#.*//' "$scen" | awk '$1 == "expect"')
    ((n > 0)) && { [[ -z $bad ]] && result=PASS || { result=FAIL; why="${why:+$why;}$bad"; }; }
  fi

  why=${why//,/;}   # one CSV field
  cp "$root/results/lab/cu.out" "$hub_out" "$(ue_log 1)" "$(ue_log 2)" "$run/" 2>/dev/null
  echo "$(date -Is),$name,$mode,$k,$valid,\"${why}\",${rt_min:--},${h[1]:--},${h[2]:--},${d[1]:--},${d[2]:--},${lo[1]:--},${lo[2]:--},${gp[1]:--},${gp[2]:--},${p1[1]:--},${p1[2]:--},${p5[1]:--},${p5[2]:--},${e[1]:--},${e[2]:--},$sent,$conf,$fb,$nw,$result,$(basename "$run")" >>"$sum"
  echo "   valid $valid ${why:+($why)} | rt_min ${rt_min:--} | handovers ue1 ${h[1]:--} ue2 ${h[2]:--} | drops ue1 ${d[1]:--} ue2 ${d[2]:--} | ping loss ue1 ${lo[1]:--}% ue2 ${lo[2]:--}% | gap ue1 ${gp[1]:--} s ue2 ${gp[2]:--} s | ping-pong 1 s ue1 ${p1[1]:--} ue2 ${p1[2]:--}, 5 s ue1 ${p5[1]:--} ue2 ${p5[2]:--} | end ue1 ${e[1]:--} ue2 ${e[2]:--} | controller sent $sent confirmed $conf | CU fallbacks $fb | neighbours after ${nw} s | $result"
  [[ -n $IRTT && -f $run/irtt.txt ]] && echo "   irtt $IRTT: $(grep -E '^(UL|DL):|^irtt error' "$run/irtt.txt" | tr '\n' ' ')"
  stop_ctrl
  "$root/tools/lab-down.sh" >/dev/null 2>&1
  last_valid=$valid
}

# Lab start for one run: <A3_MODE> <log file>. Starts the core too if it does not run.
lab_up() {
  local tlog="--log_config.global_log_options wall_clock"   # time stamps in the UE logs (ping-pong count)
  E2E_NEIGH_DIAG=1 A3_MODE=$1 HUB_DUS=2 HUB_UES=2 HUB_INIT="$init" LAB_MODE=hub UE1_EXTRA="$tlog" UE2_EXTRA="$tlog" \
    "$root/tools/lab-up.sh" >"$2" 2>&1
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
echo "== summary (results/scenario/summary.csv)"
{ head -1 "$sum"; tail -n +"$first_line" "$sum"; } | cut -d, -f2-26 | column -t -s,
echo "== done"
