# Pilots of the joint controller (phase 6): functions that the three pilots share.
# Plan: notes/phase6-joint-controller.md section 7. Source this file; it sets variables and functions only.
# It uses the libraries of the core runner (Core/exp/lib) and does not change them.
export LC_ALL=C   # as Core/exp/core-run.sh: the awk number formats (LC_NUMERIC=de_DE on this host)
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
for f in common valid measure n9delay fault rate; do source "$root/Core/exp/lib/$f.sh"; done
user=${SUDO_USER:-root}
hub_out=$root/results/lab/hub.out
xapp=$root/upstream/oai/openair2/E2AP/flexric/build/examples/xApp/c/e2e_ctrl/e2e_ctrl
XAPP_PID="" CORE_PID="" VERDICT="== FAIL: stopped before the end"

now() { date +%s.%N | cut -c1-14; }
nlines() { local n; n=$(wc -l <"$1" 2>/dev/null); echo "${n:-0}"; }
ue_log() { echo "$root/results/f1-smoke/ue$1/ue$1.log"; }
ueip() { local ns=UE$1_NS; ip netns exec "${!ns}" ip -4 -o addr show dev "ue$1" 2>/dev/null | awk '{print $4}' | cut -d/ -f1; }
hub() { echo "$*" | ip netns exec "$RAN_NS" nc -q 1 127.0.0.1 4099 >/dev/null; }   # as tools/scenario.sh

# pilot_init <name>: checks, run folder $run, exit trap
pilot_init() {
  [[ $EUID -eq 0 ]] || { echo "run with sudo (usage: header of the script)"; exit 1; }
  # an active batch or runner uses the same lab. [c]: the pattern must not match this pgrep
  pgrep -f 'Core/exp/[c]ore-run.sh|tools/[s]cenario.sh' >/dev/null && { echo "another runner is active"; exit 1; }
  local lock=/run/e2e-pilot.pid
  [[ -s $lock ]] && kill -0 "$(cat "$lock")" 2>/dev/null && { echo "another pilot is active (PID $(cat "$lock"))"; exit 1; }
  echo $$ >"$lock"
  [[ -x $xapp ]] || { echo "xApp not built: $xapp"; exit 1; }
  run=$root/results/joint-pilots/$1-$(date +%Y%m%d-%H%M%S)
  mkdir -p "$run" "$root/results/core-exp"   # core-exp: log of the irtt server (measure.sh m_irtt_server)
  export VALID_LOG=$run/checks.txt; : >"$VALID_LOG"
  echo "pilot=$1 git $(sudo -u "$user" git -C "$root" rev-parse --short HEAD)$(sudo -u "$user" git -C "$root" diff --quiet HEAD || echo ' + uncommitted changes')" >"$run/settings.txt"
  trap pilot_cleanup EXIT
  trap 'exit 130' INT TERM
  echo "== $1: $run"
}

# stop a controller: SIGTERM, SIGKILL after 10 s (as tools/scenario.sh stop_ctrl)
stop_pid() {
  local i
  [[ -n $1 ]] || return 0
  kill -TERM "$1" 2>/dev/null
  for ((i = 0; i < 10; i++)); do kill -0 "$1" 2>/dev/null || break; sleep 1; done
  kill -KILL "$1" 2>/dev/null; wait "$1" 2>/dev/null
  return 0
}

pilot_cleanup() {
  trap - EXIT
  # the core controller first: it deletes its open TI subscriptions (the NEF keeps them in memory only)
  stop_pid "$CORE_PID"; stop_pid "$XAPP_PID"; CORE_PID="" XAPP_PID=""
  m_stop_all
  n9_del; fault_del; rate_del; m_chain_del
  cp "$root"/results/lab/{cu.out,hub.out,ric.out} "$(ue_log 1)" "$(ue_log 2)" "$root"/results/core/{smf,nef}.log "$run/" 2>/dev/null
  cp "$root"/results/f1-smoke/du1/du1.log "$root"/results/f1-smoke/du2/du2.log "$run/" 2>/dev/null   # 14 Dec: needed for the lost command of P5
  "$root/tools/lab-down.sh" >/dev/null 2>&1
  chown -R "$user": "$root/results/joint-pilots" 2>/dev/null
  rm -f /run/e2e-pilot.pid
  echo "$VERDICT ($run)"   # last line: the lab is down, the next pilot can start
}

# pilot_lab <core mode b0|static> <A3_MODE> <HUB_INIT>: fresh lab with the ULCL core. Exits if the start failed.
pilot_lab() {
  local ur="" t="--log_config.global_log_options wall_clock"   # time stamps in the UE logs, as tools/scenario.sh lab_up
  [[ $1 == static ]] && ur=uerouting.static.yaml
  echo "core mode=$1 A3_MODE=$2 HUB_INIT='$3'" >>"$run/settings.txt"
  if [[ "$(cat "$root/results/core/mode" 2>/dev/null)" != "$(mode_file_want "$1")" ]]; then
    "$root/tools/lab-down.sh" all >/dev/null 2>&1   # another routing needs a new core (Core/exp/core-run.sh run_one)
  else
    "$root/tools/lab-down.sh" >/dev/null 2>&1
  fi
  echo "   lab start (about 1 minute)"
  CORE_MODE=ulcl UEROUTING="$ur" SMF_LEVEL=warn E2E_NEIGH_DIAG=1 A3_MODE=$2 HUB_DUS=2 HUB_UES=2 HUB_INIT="$3" \
    LAB_MODE=hub UE1_EXTRA="$t" UE2_EXTRA="$t" "$root/tools/lab-up.sh" >"$run/lab-up.log" 2>&1
  v1_labstart "$run/lab-up.log" || stop_here "lab start failed, see $run/lab-up.log"
  v2_mode "$1" "$root/results/core/mode" || stop_here "wrong core mode"
  v4_influence start || stop_here "old TI data in the core: tools/lab-down.sh all, then start again"
  [[ $(v_serving 1) == du1 && $(v_serving 2) == du2 ]] || stop_here "start state: UE1 on $(v_serving 1), UE2 on $(v_serving 2)"
  m_chain_add || stop_here "packet counters not set"
}
stop_here() { VERDICT="== INVALID: $1"; echo "INVALID $1" >>"$VALID_LOG"; exit 1; }

# xapp_start [NAME=value ...]: RAN controller. Files: ran.csv, ran_state.csv, ran_decide.csv, xapp.log.
# ("ctrl.log" is the name of the log of the core controller.) Then wait for both neighbour reports.
xapp_start() {
  local i n
  n=$(grep -aoE 'E2 setups at RIC: [0-9]+' "$run/lab-up.log" | tail -1 | grep -oE '[0-9]+$')
  [[ ${n:-0} == 3 ]] || stop_here "E2 setups at the RIC: ${n:-none} (want 3)"
  pgrep -x e2e_ctrl >/dev/null && stop_here "e2e_ctrl runs already"
  ip netns exec "$RAN_NS" env E2E_CSV="$run/ran.csv" XAPP_DURATION=3600 "$@" "$xapp" >"$run/xapp.log" 2>&1 &
  XAPP_PID=$!
  for ((i = 0; i < 20; i++)); do
    grep -qF 'neighbour PCI 1 ADDED' "$(ue_log 1)" && grep -qF 'neighbour PCI 0 ADDED' "$(ue_log 2)" && break
    sleep 1
  done
  ((i < 20)) || stop_here "neighbour cell not reported within 20 s"
  sleep 10   # as SETTLE_S of tools/scenario.sh
  kill -0 "$XAPP_PID" 2>/dev/null || { XAPP_PID=""; stop_here "xApp stopped, see $run/xapp.log"; }
}

# Timeline: timeline_start sets $t0; "at <s> <command ...>" waits for t0 + s, runs the command and logs it.
timeline_start() { H0=$(nlines "$hub_out"); t0=$(now); echo "t0=$t0" >>"$run/settings.txt"; }
at() {
  local s=$1 rc; shift
  sleep "$(awk -v a="$t0" -v t="$s" -v n="$(now)" 'BEGIN { d = a + t - n; printf "%.3f", (d > 0 ? d : 0) }')"
  "$@" >>"$run/steps.txt" 2>&1; rc=$?
  echo "$(now) t=$s $* $([[ $rc == 0 ]] && echo ok || echo FAILED)" | tee -a "$run/timeline.log"
  return $rc
}
# timeline_end <s>: wait for the end, the flows and the hub rt line that covers the end (one line per 10 s)
timeline_end() {
  at "$1" true
  tend=$(awk -v a="$t0" -v t="$1" 'BEGIN { printf "%.3f", a + t }')
  m_wait_traffic; sleep 11
  tail -n +"$((H0 + 1))" "$hub_out" | grep '\[hub\] rt' >"$run/rt.txt"
}

# pilot_verdict: PASS if no check failed. pilot_cleanup prints the verdict
pilot_verdict() {
  echo "== checks"; sed 's/^/   /' "$VALID_LOG"
  grep -qE ' FAIL |^INVALID' "$VALID_LOG" && VERDICT="== FAIL" || VERDICT="== PASS"
}
