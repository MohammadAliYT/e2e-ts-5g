#!/usr/bin/env bash
# Live test of Core/exp/lib (phase 5, Stage 3, before core-run.sh exists), and N9 delay pre-test
# (notes/phase5-stage3-core-runner.md, section 10, step 4). One mode-b0 run:
#   t = 0: per-flow counters, N4 capture, robot irtt (UE2) and camera DL 1 Mbit/s (UE1) start
#   t = dur/3: TI request for the robot flow (GPSI of UE2, UDR path, as tools/h3-ti-test.sh gpsi) -> PSA-B
#   t = 2*dur/3: DELETE -> PSA-A again
# With the N9 delay, the robot delay must be about <delay> ms longer per direction on PSA-A, and must not change
# on PSA-B (compare with the 0 ms values of results/h3/20261207-223822-udr: UL p50 5.4 ms, DL p50 3.6 ms).
# Usage: sudo Core/exp/test/lib-test.sh [N9 delay ms, default 10] [seconds, default 60]
# Needs: a lab started with CORE_MODE=ulcl, no UEROUTING, A3_MODE=none, and its output in $LABUP_LOG
#   (default results/core-exp/lab-up.log).
# Result: results/core-exp/libtest-<time>/ (valid.txt, kpi.txt, counters.csv, n4.pcap, n9-*.txt, ti.log, logs).
set -uo pipefail
root=$(cd "$(dirname "$0")/../../.." && pwd)
source "$root/Core/exp/lib/common.sh"
source "$root/Core/exp/lib/valid.sh"
source "$root/Core/exp/lib/measure.sh"
source "$root/Core/exp/lib/n9delay.sh"
delay=${1:-10} dur=${2:-60}
[[ $EUID -eq 0 ]] || { echo "run with sudo"; exit 1; }
((dur >= 45)) || { echo "seconds >= 45"; exit 1; }
labup=${LABUP_LOG:-$root/results/core-exp/lab-up.log}
out="$root/results/core-exp/libtest-$(date +%Y%m%d-%H%M%S)"; mkdir -p "$out"
export VALID_LOG=$out/valid.txt
echo "lib test: mode b0, N9 delay $delay ms, $dur s, results in $out"
echo "N9_DELAY_MS=$delay dur=$dur" >"$out/settings.txt"

# guard: no test without a passed lab start (V1) in the right mode (V2)
v1_labstart "$labup" || { echo "lab start not passed: no test"; exit 1; }
v2_mode b0 "$root/results/core/mode" || { echo "wrong core mode: no test"; exit 1; }
v3_oauth "$root/results/core/nrfcfg.effective.yaml" "$root/results/core/nef.log"
v4_influence start
v11_subscriber
du0=(x "$(v_serving 1)" "$(v_serving 2)")

cleanup() {
  m_stop_all
  n9_show >"$out/n9-end.txt" 2>&1
  n9_del; m_chain_del
  v12_n9 gone
  chown -R "${SUDO_UID:-0}:${SUDO_GID:-0}" "$out" 2>/dev/null
}
trap cleanup EXIT

m_chain_add || { echo "E2E_CORE chains failed"; exit 1; }
n9_set "$delay" || exit 1
v12_n9 pre "$delay"
n9_show >"$out/n9-pre.txt" 2>&1

ueip() { ip netns exec "$1" ip -4 -o addr show dev "$2" 2>/dev/null | awk '{print $4}' | cut -d/ -f1; }
echo "UE1 $(ueip "$UE1_NS" ue1) UE2 $(ueip "$UE2_NS" ue2)" >"$out/ue-ip-before.txt"
u0=(x "$(wc -l <"$root/results/f1-smoke/ue1/ue1.log")" "$(wc -l <"$root/results/f1-smoke/ue2/ue2.log")")
hub_out=$root/results/lab/hub.out; h0=$(wc -l <"$hub_out")
m_n4_start "$out/n4.pcap"
m_sampler_start "$out/counters.csv"
sleep 1

t0=$(date +%s.%N | cut -c1-14)
m_robot "$dur" "$out/robot-irtt.txt"
m_camera dl 1M "$dur" "$out/camera-dl.txt"

# TI request: same body as tools/h3-ti-test.sh gpsi; log in the V9 form "<epoch> POST <flow> <code> <id>"
nef=http://127.0.0.5:8000/3gpp-traffic-influence/v1/e2e-af/subscriptions
body='{"afServiceId":"robot","dnn":"internet","snssai":{"sst":1,"sd":"010203"},"gpsi":"msisdn-0900000002",
"notificationDestination":"http://127.0.0.1:9099/ti-notify",
"trafficFilters":[{"flowId":1,"flowDescriptions":["permit out ip from 10.150.0.2/32 2112 to assigned"]}],
"trafficRoutes":[{"dnai":"edge"}]}'
sleep $((dur / 3))
tpost=$(date +%s.%N | cut -c1-14)
code=$(curl -s -m 5 -D "$out/post-headers.txt" -o "$out/post-response.json" -w '%{http_code}' \
  -H 'Content-Type: application/json' -d "$body" "$nef")
loc=$(awk 'tolower($1) == "location:" {print $2}' "$out/post-headers.txt" 2>/dev/null | tr -d '\r')
echo "$tpost POST rob $code ${loc##*/}" >>"$out/ti.log"
sleep $((dur / 3))
tdel=$(date +%s.%N | cut -c1-14)
if [[ -n $loc ]]; then
  dcode=$(curl -s -m 5 -o "$out/delete-response.json" -w '%{http_code}' -X DELETE "$nef/${loc##*/}")
  echo "$tdel DELETE ${loc##*/} $dcode" >>"$out/ti.log"
fi

m_wait_traffic
tend=$(date +%s.%N | cut -c1-14)
v12_n9 post "$delay"
n9_show >"$out/n9-post.txt" 2>&1
echo "UE1 $(ueip "$UE1_NS" ue1) UE2 $(ueip "$UE2_NS" ue2)" >"$out/ue-ip-after.txt"
sleep 11   # the hub rt line that covers the end
tail -n +"$((h0 + 1))" "$hub_out" | grep '\[hub\] rt' >"$out/rt.txt"
m_stop_all

# checks after the run
v5_exit "$out/counters.csv" "$t0" rob ul "$(exp_exit b0 rob)" 500
v5_exit "$out/counters.csv" "$t0" rob dl "$(exp_exit b0 rob)" 500
v5_exit "$out/counters.csv" "$t0" cam dl "$(exp_exit b0 cam)" 500
v6_rt "$out/rt.txt" "$tend"
v7_session "$out/ue-ip-before.txt" "$out/ue-ip-after.txt" "$out/n4.pcap" "$t0" "$tend"
v8_results "$out/robot-irtt.txt" "$out/camera-dl.txt"
echo "decision log: not used in this test" >"$out/decision.log"
v9_ctrl yes "$out/decision.log" "$out/ti.log"
v4_influence end
for u in 1 2; do
  v10_radio "$u" "$root/results/f1-smoke/ue$u/ue$u.log" "$((u0[u] + 1))" "${du0[u]}" "$(v_serving "$u")" "du$u"
done

# KPIs: whole run, and the robot share on PSA-B before, during and after the TI
{
  echo "t0=$t0 tpost=$tpost tdel=$tdel tend=$tend"
  m_kpi_robot "$out/robot-irtt.txt"
  m_kpi_camera "$out/camera-dl.txt"
  for w in "before $t0 $tpost" "ti $(LC_ALL=C awk -v t="$tpost" 'BEGIN { printf "%.3f", t + 2 }') $tdel" \
           "after $(LC_ALL=C awk -v t="$tdel" 'BEGIN { printf "%.3f", t + 2 }') $tend"; do
    set -- $w
    echo "$1: $(m_share "$out/counters.csv" rob ul "$2" "$3") $(m_share "$out/counters.csv" rob dl "$2" "$3")" \
         "$(m_share "$out/counters.csv" cam dl "$2" "$3")"
  done
} >"$out/kpi.txt"
cat "$out/kpi.txt"
cp "$root"/results/core/{smf,pcf,nef,udr}.log "$out/" 2>/dev/null
cp "$root/results/core/mode" "$out/"
echo "lib test: $(grep -c ' PASS ' "$VALID_LOG") PASS, $(grep -c ' FAIL ' "$VALID_LOG") FAIL (before the exit trap; V12 gone follows) == done"
