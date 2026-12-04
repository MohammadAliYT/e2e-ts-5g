#!/usr/bin/env bash
# S4 pre-measurement: how does noise at the DU1 receiver change the uplink of the UE on DU1?
# The hub adds the noise at the receiver of a node ("noise du1 <dBFS>", tools/rfsim-hub/rfsim-hub.cpp), so the
# uplink of DU1 gets worse while the downlink (RSRP) stays the same. UE2 on DU2 is the reference (no change expected).
# Result: the noise levels at which UL MCS, UL BLER and UL throughput change. These levels give the S4 timeline
# and the thresholds of the degradation rule (no guessed values).
# Needs: lab up in hub mode with UE1 on DU1, UE2 on DU2, A3_MODE=ctrl (no automatic handover):
#   HUB_DUS=2 HUB_UES=2 HUB_INIT='loss ue1 du2 10;loss ue2 du1 10' LAB_MODE=hub tools/lab-up.sh
# Settings (environment variables): LEVELS (default "-75 -70 -65 -60 -55 -50" dBFS; -75 = lab default,
#   tools/lab-up.sh HUB_NOISE), STEP_S (default 20), UL_RATE (UDP uplink per UE, default 5M)
# Usage (runs in the background, survives an SSH drop):
#   sudo -v && (sudo setsid nohup tools/ul-noise-test.sh > /tmp/ulnoise.log 2>&1 < /dev/null &)
#   Done when /tmp/ulnoise.log ends with "== done".
# Result: results/ul-noise/run-<time>/ (link: results/ul-noise/latest): steps.csv, ctrl.csv, ctrl.log, rt.txt,
#   traffic-*.txt, summary.txt (medians per step and UE, the first 5 s of each step left out)
set -uo pipefail
export LC_ALL=C
root=$(cd "$(dirname "$0")/.." && pwd)
source "$root/RAN/interfaces/lab.env"
ctrl="$root/upstream/oai/openair2/E2AP/flexric/build/examples/xApp/c/e2e_ctrl/e2e_ctrl"
LEVELS=${LEVELS:--75 -70 -65 -60 -55 -50}
STEP_S=${STEP_S:-20}
UL_RATE=${UL_RATE:-5M}
user=${SUDO_USER:-root}
ctrl_pid=""

[[ $EUID -eq 0 ]] || { echo "start the script with sudo (see usage)"; exit 1; }
[[ -x $ctrl ]] || { echo "controller not built: $ctrl"; exit 1; }
pgrep -x e2e_ctrl >/dev/null && { echo "e2e_ctrl runs already - stop it first (one xApp at a time)"; exit 1; }

run="$root/results/ul-noise/run-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$run" && ln -sfn "$run" "$root/results/ul-noise/latest"
exec > >(tee "$run/run.log") 2>&1
printf '%s\n' "LEVELS=$LEVELS" "STEP_S=$STEP_S" "UL_RATE=$UL_RATE" \
  "git $(sudo -u "$user" git -C "$root" rev-parse --short HEAD)" >"$run/settings.txt"
hub_line0=$(wc -l <"$root/results/lab/hub.out" 2>/dev/null || echo 0)

hub() { echo "$*" | ip netns exec "$RAN_NS" nc -q 1 127.0.0.1 4099 >/dev/null; }
serving() { # DUs on which CU UE ID $1 is in-sync
  local s=""
  for d in du1 du2; do
    grep -q "CU-UE-ID $1 in-sync" "$root/results/f1-smoke/$d/nrMAC_stats.log" 2>/dev/null && s+="$d,"
  done
  s=${s%,}; echo "${s:-none}"; }
reest() { # re-establishments started by UE $1 (OAI w46 rrc_UE.c)
  local n; n=$(grep -c 'Initiating RRC re-establishment' "$root/results/f1-smoke/ue$1/ue$1.log" 2>/dev/null); echo "${n:-0}"; }

cleanup() {
  hub noise du1 "${HUB_NOISE:--75}"   # back to the lab default
  pkill -INT -f "iperf3 -c [^ ]+ -p 520[24] " 2>/dev/null
  if [[ -n $ctrl_pid ]]; then
    kill -TERM "$ctrl_pid" 2>/dev/null   # e2e_ctrl stops on one SIGTERM
    wait "$ctrl_pid" 2>/dev/null
    ctrl_pid=""
  fi
  tail -n +"$((hub_line0 + 1))" "$root/results/lab/hub.out" 2>/dev/null | grep "\[hub\] rt" >"$run/rt.txt"
  chown -R "$user": "$run" "$root/results/traffic" 2>/dev/null
  chown -h "$user": "$root/results/ul-noise/latest" 2>/dev/null
}
trap cleanup EXIT

[[ $(serving 1) == du1 && $(serving 2) == du2 ]] || {
  echo "start state wrong: UE1 on $(serving 1), UE2 on $(serving 2) (need UE1 du1, UE2 du2)"; exit 1; }

echo "== start controller ($run)"
E2E_CSV="$run/ctrl.csv" XAPP_DURATION=3600 ip netns exec "$RAN_NS" "$ctrl" >"$run/ctrl.log" 2>&1 &
ctrl_pid=$!
sleep 5
kill -0 "$ctrl_pid" 2>/dev/null || { echo "controller stopped - see $run/ctrl.log"; exit 1; }

n=$(wc -w <<<"$LEVELS")
dur=$((n * STEP_S + 10))
echo "== UL traffic $UL_RATE per UE for $dur s"
"$root/tools/traffic.sh" ue1 ul "$UL_RATE" "$dur" >"$run/traffic-ue1.txt" 2>&1 &
t1p=$!
"$root/tools/traffic.sh" ue2 ul "$UL_RATE" "$dur" >"$run/traffic-ue2.txt" 2>&1 &
t2p=$!
sleep 5

echo "level_dbfs,t_start,t_end,ue1_du_start,ue2_du_start,ue1_du_end,ue2_du_end,ue1_reest,ue2_reest" >"$run/steps.csv"
for l in $LEVELS; do
  r1=$(reest 1); r2=$(reest 2); s1=$(serving 1); s2=$(serving 2)
  hub noise du1 "$l"
  t0=$(date +%s)
  sleep "$STEP_S"
  t1=$(date +%s)
  echo "$l,$t0,$t1,$s1,$s2,$(serving 1),$(serving 2),$(($(reest 1) - r1)),$(($(reest 2) - r2))" >>"$run/steps.csv"
  echo "  noise du1 $l dBFS: ue1 $s1 -> $(serving 1), ue2 $s2 -> $(serving 2), re-establishments ue1 $(($(reest 1) - r1)) ue2 $(($(reest 2) - r2))"
done
hub noise du1 "${HUB_NOISE:--75}"
# The traffic ends about now. A UE that lost its link keeps its iperf3 waiting for ever (4 Dec, UE1 at -40 dBFS):
# wait at most 30 s, then stop iperf3. Only the two traffic runs (a plain wait would also wait for the controller).
for ((i = 0; i < 30; i++)); do
  kill -0 "$t1p" 2>/dev/null || kill -0 "$t2p" 2>/dev/null || break
  sleep 1
done
pkill -INT -f "iperf3 -c [^ ]+ -p 520[24] " 2>/dev/null
wait "$t1p" "$t2p"

echo "== summary (medians per step, first 5 s of each step left out)"
python3 -I - "$run" <<'EOF' | tee "$run/summary.txt"
import csv, statistics, sys, os
run = sys.argv[1]
steps = list(csv.DictReader(open(os.path.join(run, "steps.csv"))))
rows = list(csv.DictReader(l for l in open(os.path.join(run, "ctrl.csv")) if not l.startswith('#')))
cols = ["ul_mcs", "ul_bler", "ul_mbps", "pusch_snr", "srv_rsrp_dbm"]
def med(v):
    v = [float(x) for x in v if x not in ("", "nan", "-nan")]
    return f"{statistics.median(v):.2f}" if v else "-"
print(f"{'noise_dBFS':>10} {'ue':>3} {'du':>3} " + " ".join(f"{c:>12}" for c in cols))
for s in steps:
    a, b = int(s["t_start"]) + 5, int(s["t_end"])
    for ue in ("1", "2"):
        sel = [r for r in rows if r["cu_ue_id"] == ue and a <= int(r["t_unix"]) <= b]
        du = ",".join(sorted({r["du"] for r in sel})) or "-"
        print(f"{s['level_dbfs']:>10} {ue:>3} {du:>3} " + " ".join(f"{med(r[c] for r in sel):>12}" for c in cols))
EOF
echo "== done"
