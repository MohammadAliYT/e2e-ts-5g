#!/usr/bin/env bash
# H3 test (phase 5, Stage 2): does a NEF traffic influence (TI) request move the robot flow to PSA-B, and does the
# moved flow keep its QoS flow (5QI 82)? One path per run.
# Usage: sudo tools/h3-ti-test.sh <udr|gpsi|n5> [seconds, default 60]
#   udr: anyUeInd + trafficFilters (robot 5-tuple) -> NEF writes UDR influenceData (nef ti.go:104-127), the UDR
#        notifies the PCF of each session with the same DNN and slice (udr callback.go:272-288), the PCF adds a new
#        PCC rule with the filters and RouteToLocs (pcf notifier.go:157-165, util/pcc_rule.go:243-251).
#   gpsi: as udr, but gpsi of UE2 (H3_GPSI, default msisdn-0900000002) in place of anyUeInd -> NEF asks the UDM
#        for the SUPI (patch free5gc-nef-ti-gpsi.patch) and writes the UDR influenceData with that SUPI; the UDR
#        notifies only the PCF subscription with that SUPI (udr callback.go:272-279). Needs the GPSI in
#        subscriptionData.identityData of UE2.
#   n5:  ipv4Addr of UE2 + afAppId "robot" -> NEF calls PCF PostAppSessions (nef ti.go:81-101); the SMF takes the
#        flow from the PFD "robot" in Core/config/uerouting.ulcl.yaml (smf sm_context_policy.go:508-528).
# Prediction (to be tested, H3): the PCF gives the TI rule precedence = highest + 1 = 129 (pcf
#   policyauthorization.go:1274-1285) and no QoS reference; the robot flow rule has 128 (policyData.ues.flowRule).
#   gtp5g keeps PDRs with the same TEID sorted by precedence, lowest first (gtp5g v0.9.13 pdr.c:405-418), so the
#   robot packets keep matching the 128 rule and the flow stays on PSA-A.
# Needs: lab started with CORE_MODE=ulcl and no UEROUTING (B0, mode file "ulcl "); the NRF with oauth off
#   (Core/run-core.sh does that in ulcl mode, else the NEF answers 401).
# Timeline: t=0 robot irtt (UE2, 10 ms) and camera DL 1 Mbit/s (UE1) start; t=15 s POST; t=dur-20 s DELETE;
#   t=dur end. Every 1 s: DN counters per exit.
# Evidence: counters.csv (DN mangle counters, as tools/core-precheck.sh), n4.pcap (PFCP on br-core, where the
#   SMF (10.100.0.1) sends: PDR precedence, SDF filter, QER/QFI, FAR), gtpu-robot.pcap (GTP-U of the robot flow
#   only, on v-br-upf = all N3 and N9 packets of the I-UPF, snaplen 128: QFI in the PDU session container),
#   irtt JSON (gap), core logs (SMF "Install/Modify PCCRule").
# Session start (PCF smpolicy.go, influence data read from the UDR when the SM policy is made):
#   H3_PRE=post  only the POST; the subscription ID goes to results/h3/pre-subscription. Then restart the RAN only
#                (tools/lab-down.sh, then lab-up with the same CORE_MODE: the core keeps the UDR data), so UE2
#                makes a new PDU session while the influence data exists.
#   H3_PRE=use   the normal timeline without the POST; the DELETE uses the saved ID. Expected: robot on PSA-B
#                from t=0, back on PSA-A after the DELETE.
# Valid: hub rt >= 0.98 in the rt lines written during the test, same UE IPs before and after.
set -uo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
source "$root/RAN/interfaces/lab.env"
path=${1:-} dur=${2:-60}
[[ $path == udr || $path == gpsi || $path == n5 ]] || { echo "usage: sudo $0 <udr|gpsi|n5> [seconds]"; exit 1; }
[[ $EUID -eq 0 ]] || { echo "run with sudo"; exit 1; }
((dur >= 45)) || { echo "seconds >= 45"; exit 1; }
[[ "$(cat "$root/results/core/mode" 2>/dev/null)" == "ulcl " ]] ||
  { echo "core mode '$(cat "$root/results/core/mode" 2>/dev/null)': start the lab with CORE_MODE=ulcl, no UEROUTING"; exit 1; }
grep -qE '^ +oauth: false' "$root/results/core/nrfcfg.effective.yaml" 2>/dev/null ||
  { echo "NRF runs with oauth on: restart the core (tools/lab-down.sh all, then lab-up with CORE_MODE=ulcl)"; exit 1; }

ueip() { ip netns exec "$1" ip -4 -o addr show dev "$2" 2>/dev/null | awk '{print $4}' | cut -d/ -f1; }
ip1=$(ueip "$UE1_NS" ue1); ip2=$(ueip "$UE2_NS" ue2)
[[ -n $ip1 && -n $ip2 ]] || { echo "a UE has no IP - lab start failed"; exit 1; }
pre=${H3_PRE:-}; [[ -z $pre || $pre == post || $pre == use ]] || { echo "H3_PRE: post or use"; exit 1; }
presub=$root/results/h3/pre-subscription
out="$root/results/h3/$(date +%Y%m%d-%H%M%S)-$path${pre:+-pre$pre}"; mkdir -p "$out"
echo "H3 test, path $path, $dur s, results in $out"
echo "UE1 $ip1 UE2 $ip2" >"$out/ue-ip-before.txt"

nef=http://127.0.0.5:8000/3gpp-traffic-influence/v1/e2e-af/subscriptions
if [[ $path == udr || $path == gpsi ]]; then
  target='"anyUeInd":true'
  [[ $path == gpsi ]] && target='"gpsi":"'"${H3_GPSI:-msisdn-0900000002}"'"'
  body='{"afServiceId":"robot","dnn":"internet","snssai":{"sst":1,"sd":"010203"},'"$target"',
"notificationDestination":"http://127.0.0.1:9099/ti-notify",
"trafficFilters":[{"flowId":1,"flowDescriptions":["permit out ip from 10.150.0.2/32 2112 to assigned"]}],
"trafficRoutes":[{"dnai":"edge"}]}'
else
  # suppFeat "1" = feature 1 InfluenceOnTrafficRouting (TS 29.514); without it the PCF answers "Traffic routing
  # not supported" (pcf policyauthorization.go:213-215 and 297-308). The NEF passes suppFeat on (nef ti.go:531).
  body='{"afServiceId":"robot","afAppId":"robot","dnn":"internet","snssai":{"sst":1,"sd":"010203"},
"ipv4Addr":"'"$ip2"'","suppFeat":"1","notificationDestination":"http://127.0.0.1:9099/ti-notify",
"trafficRoutes":[{"dnai":"edge"}]}'
fi
echo "$body" >"$out/request.json"
if [[ $pre == post ]]; then
  code=$(curl -s -m 5 -D "$out/post-headers.txt" -o "$out/post-response.json" -w '%{http_code}' \
    -H 'Content-Type: application/json' -d "$body" "$nef")
  loc=$(awk 'tolower($1) == "location:" {print $2}' "$out/post-headers.txt" | tr -d '\r')
  [[ $code == 201 && -n $loc ]] || { echo "POST failed: HTTP $code (see $out/post-response.json)"; exit 1; }
  echo "${loc##*/}" >"$presub"; chown -R --reference="$root" "$out" "$presub" 2>/dev/null
  echo "POST $code, subscription ${loc##*/} saved in $presub - now restart the RAN only, then H3_PRE=use == done"
  exit 0
fi
if [[ $pre == use ]]; then
  [[ -s $presub ]] || { echo "no $presub - run with H3_PRE=post first"; exit 1; }
fi

# background processes: all stopped by the exit trap (lesson of 7 Dec: a left-over process keeps a namespace)
bg=()
cleanup() {
  ((${#bg[@]})) && kill -INT "${bg[@]}" 2>/dev/null
  sleep 1; ((${#bg[@]})) && kill "${bg[@]}" 2>/dev/null
  chown -R "${SUDO_UID:-0}:${SUDO_GID:-0}" "$out" 2>/dev/null
}
trap cleanup EXIT

# captures (host namespace). N4: br-core, the SMF end. GTP-U: v-br-upf, the bridge port of the I-UPF. Filter: inner UDP port 2112 at the offsets
# with the PDU session container (8 + 8 + 8 + 20 = udp[44]) or without it (udp[36]). Hypothesis: both N3 and
# N9 packets carry the container; the check is the decoded QFI field in gtpu-robot.pcap.
tcpdump -i "$CORE_BR" -n -w "$out/n4.pcap" udp port 8805 2>"$out/tcpdump-n4.log" & bg+=($!)
tcpdump -i v-br-upf -n -s 128 -w "$out/gtpu-robot.pcap" \
  'udp port 2152 and (udp[44:2] = 2112 or udp[46:2] = 2112 or udp[36:2] = 2112 or udp[38:2] = 2112)' \
  2>"$out/tcpdump-gtpu.log" & bg+=($!)
sleep 1

# DN counters every second: epoch, ul_a ul_b dl_a dl_b (as tools/core-precheck.sh ctr())
f='{for (i = 3; i <= NF; i++) { if ($i == "v-dn-a") a = $1; if ($i == "v-dn-b") b = $1 }} END { print a + 0, b + 0 }'
sampler() {
  echo "t ul_a ul_b dl_a dl_b"
  while :; do
    echo "$(date +%s.%N | cut -c1-14) $(ip netns exec "$DN_NS" iptables -t mangle -L PREROUTING -v -x -n | awk "$f")" \
         "$(ip netns exec "$DN_NS" iptables -t mangle -L POSTROUTING -v -x -n | awk "$f")"
    sleep 1
  done
}
sampler >"$out/counters.csv" & bg+=($!)

hub_out=$root/results/lab/hub.out; h0=$(wc -l <"$hub_out")
t0=$(date +%s.%N)
ev() { echo "$(date +%s.%N | cut -c1-14) $*" | tee -a "$out/events.txt"; }
ev "start robot irtt and camera dl"
timeout -k 5 $((dur + 30)) "$root/tools/urllc.sh" ue2 "$dur" >"$out/robot-irtt.txt" 2>&1 & bg+=($!)
timeout -k 5 $((dur + 30)) "$root/tools/traffic.sh" ue1 dl 1M "$dur" >"$out/camera-dl.txt" 2>&1 & bg+=($!)

sleep 15
if [[ $pre == use ]]; then
  code=201; loc=$(cat "$presub"); rm -f "$presub"
  ev "no POST: subscription $loc was made before the session start (H3_PRE=use)"
else
ev "POST $path"
curl -s -m 5 -D "$out/post-headers.txt" -o "$out/post-response.json" -w '%{http_code}\n' \
  -H 'Content-Type: application/json' -d "$body" "$nef" >"$out/post-code.txt"
code=$(cat "$out/post-code.txt"); loc=$(awk 'tolower($1) == "location:" {print $2}' "$out/post-headers.txt" | tr -d '\r')
ev "POST answer $code $loc"
fi

sleep $((dur - 35))
if [[ -n $loc ]]; then
  ev "DELETE"
  # the Location URI uses the NEF service URI; send the DELETE to the same subscription ID on our address
  curl -s -m 5 -o "$out/delete-response.json" -w '%{http_code}\n' -X DELETE "$nef/${loc##*/}" >"$out/delete-code.txt"
  ev "DELETE answer $(cat "$out/delete-code.txt")"
else
  ev "no subscription to delete"
fi
wait "${bg[3]}" "${bg[4]}" 2>/dev/null   # irtt and iperf3 (bg: 0-1 tcpdump, 2 sampler, 3 irtt, 4 iperf3)
sleep 3
ev "end"

# validity
ip1b=$(ueip "$UE1_NS" ue1); ip2b=$(ueip "$UE2_NS" ue2); echo "UE1 $ip1b UE2 $ip2b" >"$out/ue-ip-after.txt"
sleep 11   # the rt line that covers the end
tail -n +"$((h0 + 1))" "$hub_out" | grep '\[hub\] rt' >"$out/rt.txt"
rtmin=$(awk '{print $4}' "$out/rt.txt" | sort -n | head -1)
cp "$root"/results/core/{smf,pcf,nef,udr}.log "$out/" 2>/dev/null
cp "$root/results/core/mode" "$out/"
ip netns exec "$DN_NS" iptables -t mangle -L -v -x -n >"$out/dn-mangle.txt"

ok=yes
[[ $code == 201 ]] || { echo "POST failed: HTTP $code (see post-response.json)"; ok=no; }
awk -v m="${rtmin:-0}" 'BEGIN { exit !(m >= 0.98) }' && echo "hub rt min $rtmin (>= 0.98)" ||
  { echo "hub rt min ${rtmin:-none}: INVALID"; ok=no; }
[[ $ip1 == "$ip1b" && $ip2 == "$ip2b" ]] && echo "UE IPs kept ($ip1, $ip2)" || { echo "UE IP changed: INVALID"; ok=no; }
echo "SMF PCC rule lines (whole log, session start included):"; grep -aoE '(Install|Modify|Remove) PCCRule\[[^]]*\].*supi="[^"]*"' "$out/smf.log" |
  sed -E 's/" CAT=.*supi=/ /' | sort | uniq -c
echo "run valid: $ok - analysis: counters.csv, n4.pcap, gtpu-robot.pcap, robot-irtt.txt == done"
