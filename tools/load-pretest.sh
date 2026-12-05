#!/usr/bin/env bash
# W8 load pre-test: does a load move to the weaker co-channel cell help?
# UE1 stays on DU1 (DU2 10 dB weaker for UE1). UE2 is near DU1; DU2 is <gap> dB weaker for UE2.
# Config A: UE2 on DU2 (the "load move"). Config B: both UEs on DU1.
# For each point: UDP DL to UE1 and UE2 at the same rate for STEP_S seconds.
# Order (only one handover, toward the stronger cell):
#   A: UE2 stays on DU2, gap 0 -> 3 -> 6 -> 10 dB;  then tools/ho.sh moves UE2 to DU1;
#   B: UE2 on DU1, gap 10 -> 6 -> 3 -> 0 dB.
# Needs: lab up in hub mode with UE1 on DU1 and UE2 on DU2, A3_MODE=ctrl (no automatic handover):
#   HUB_DUS=2 HUB_UES=2 HUB_INIT='loss ue1 du2 10;loss ue2 du1 10' LAB_MODE=hub tools/lab-up.sh
# Settings (environment variables): GAPS (default "0 3 6 10"), RATES (default "20M 40M"),
#   STEP_S (default 30), PAUSE_S (default 5), DIR (dl or ul, default dl: the traffic direction; ul = the
#   UL version of W8, load scenario choice C of 4 Dec: the UL cell can be filled at real time, the DL cell cannot)
# Usage (runs in the background, survives an SSH drop):
#   sudo -v && (sudo setsid nohup tools/load-pretest.sh > /tmp/load-run.log 2>&1 < /dev/null &)
# Result: results/load/run-<time>/ (link: results/load/latest): run.log, points.csv, ctrl.csv, ctrl.log,
#   rt.txt (hub real-time lines during the run), traffic-*.txt
# Summary: python3 -I tools/load-summary.py
set -uo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
source "$root/RAN/interfaces/lab.env"
ctrl="$root/upstream/oai/openair2/E2AP/flexric/build/examples/xApp/c/e2e_ctrl/e2e_ctrl"
GAPS=${GAPS:-0 3 6 10}
RATES=${RATES:-20M 40M}
STEP_S=${STEP_S:-30}
PAUSE_S=${PAUSE_S:-5}
DIR=${DIR:-dl}
[[ $DIR == dl || $DIR == ul ]] || { echo "DIR must be dl or ul"; exit 1; }
user=${SUDO_USER:-root}
ctrl_pid=""

[[ $EUID -eq 0 ]] || { echo "start the script with sudo (see usage)"; exit 1; }
[[ -x $ctrl ]] || { echo "controller not built: $ctrl"; exit 1; }
pgrep -x e2e_ctrl >/dev/null && { echo "e2e_ctrl runs already - stop it first (one xApp at a time)"; exit 1; }

run="$root/results/load/run-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$run" && ln -sfn "$run" "$root/results/load/latest"
exec > >(tee "$run/run.log") 2>&1
printf '%s\n' "GAPS=$GAPS" "RATES=$RATES" "STEP_S=$STEP_S" "PAUSE_S=$PAUSE_S" "DIR=$DIR" >"$run/settings.txt"
hub_line0=$(wc -l <"$root/results/lab/hub.out" 2>/dev/null || echo 0)

hub()     { echo "$*" | ip netns exec "$RAN_NS" nc -q 1 127.0.0.1 4099 >/dev/null; }
serving() { # DUs on which CU UE ID $1 is in-sync
  local s=""
  for d in du1 du2; do
    grep -q "CU-UE-ID $1 in-sync" "$root/results/f1-smoke/$d/nrMAC_stats.log" 2>/dev/null && s+="$d,"
  done
  s=${s%,}; echo "${s:-none}"; }
reest()   { # number of re-establishments in UE $1's log
  local n; n=$(grep -c 'Received RRCReestablishment' "$root/results/f1-smoke/ue$1/ue$1.log" 2>/dev/null); echo "${n:-0}"; }

cleanup() {
  pkill -INT -f "iperf3 -c [^ ]+ -p 520[13] " 2>/dev/null
  if [[ -n $ctrl_pid ]]; then
    kill -INT "$ctrl_pid" 2>/dev/null
    wait "$ctrl_pid" 2>/dev/null
    ctrl_pid=""
  fi
  tail -n +"$((hub_line0 + 1))" "$root/results/lab/hub.out" 2>/dev/null | grep "\[hub\] rt" >"$run/rt.txt"
  chown -R "$user": "$run" "$root/results/traffic" 2>/dev/null
  chown -h "$user": "$root/results/load/latest" 2>/dev/null
}
trap cleanup EXIT

# One point: DL to both UEs at the same rate. Arguments: <config A|B> <gap dB> <rate>.
point() {
  local cfg=$1 gap=$2 rate=$3 r1 r2 t0 t1 s1 s2 p1 p2
  r1=$(reest 1); r2=$(reest 2)
  s1=$(serving 1); s2=$(serving 2)
  t0=$(date +%s)
  "$root/tools/traffic.sh" ue1 "$DIR" "$rate" "$STEP_S" >"$run/traffic-$cfg-$gap-$rate-ue1.txt" 2>&1 &
  p1=$!
  "$root/tools/traffic.sh" ue2 "$DIR" "$rate" "$STEP_S" >"$run/traffic-$cfg-$gap-$rate-ue2.txt" 2>&1 &
  p2=$!
  wait "$p1" "$p2"   # only the two traffic runs (a plain wait would also wait for the controller)
  t1=$(date +%s)
  echo "$cfg,$gap,$rate,$t0,$t1,$s1,$s2,$(serving 1),$(serving 2),$(($(reest 1) - r1)),$(($(reest 2) - r2))" >>"$run/points.csv"
  echo "  $cfg gap $gap dB rate $rate: ue1 $s1 -> $(serving 1), ue2 $s2 -> $(serving 2)"
  # UE1 stays on DU1 in both configs. If it lost its link, all later points measure a broken lab
  # (4 Dec, DIR=ul: UE1 lost at A gap 0 8M and never came back; 15 points wasted). Stop the run; the result
  # "UE1 lost" stays in points.csv and in the summary.
  [[ $(serving 1) == du1 ]] || { echo "UE1 lost its link (serving: $(serving 1)) at $cfg gap $gap dB rate $rate - run stopped"; exit 2; }
  sleep "$PAUSE_S"
}

echo "cfg,gap_db,rate,t_start,t_end,ue1_du_start,ue2_du_start,ue1_du_end,ue2_du_end,ue1_reest,ue2_reest" >"$run/points.csv"
[[ $(serving 1) == du1 && $(serving 2) == du2 ]] || {
  echo "start state wrong: UE1 on $(serving 1), UE2 on $(serving 2) (need UE1 du1, UE2 du2)"; exit 1; }

echo "== start controller ($run)"
E2E_CSV="$run/ctrl.csv" XAPP_DURATION=7200 ip netns exec "$RAN_NS" "$ctrl" >"$run/ctrl.log" 2>&1 &
ctrl_pid=$!
sleep 5
kill -0 "$ctrl_pid" 2>/dev/null || { echo "controller stopped - see $run/ctrl.log"; exit 1; }

echo "== geometry: UE1 at DU1 (DU2 10 dB weaker); UE2 near DU1"
hub loss ue1 du1 0; hub loss ue1 du2 10; hub loss ue2 du1 0

echo "== config A: UE2 on DU2 (the weaker cell)"
for g in $GAPS; do
  hub loss ue2 du2 "$g"; sleep 3
  for r in $RATES; do
    # If UE2 left DU2 (link failure, re-establishment on DU1), more A points would measure config B: stop config A.
    [[ $(serving 2) == du2 ]] || { echo "  UE2 left DU2 (serving: $(serving 2)) - rest of config A skipped"; break 2; }
    point A "$g" "$r"
  done
done

echo "== handover: UE2 to DU1"
# tools/ho.sh always moves the UE to the other DU. If UE2 already fell back to DU1 (link failure on DU2
# during config A), a handover would send it to DU2. So hand over only if UE2 is on DU2.
case $(serving 2) in
  du2) "$root/tools/ho.sh" 2 ;;
  du1) echo "  UE2 is already on DU1 (fell back during config A) - no handover" ;;
  *)   echo "  UE2 serving DU unknown ($(serving 2)) - config B skipped"; exit 1 ;;
esac
[[ $(serving 2) == du1 ]] || { echo "UE2 not on DU1 after the handover (serving: $(serving 2)) - config B skipped"; exit 1; }

echo "== config B: both UEs on DU1"
for g in $(echo "$GAPS" | tr ' ' '\n' | sort -rn); do
  hub loss ue2 du2 "$g"; sleep 3
  for r in $RATES; do point B "$g" "$r"; done
done

echo "== done. Summary: python3 -I tools/load-summary.py"
