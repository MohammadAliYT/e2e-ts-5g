#!/usr/bin/env bash
# Stage 2 path pre-check (phase 5, CORE_MODE=ulcl): 2 UEs x uplink/downlink through the exit that the running
# core config selects. Run it twice: once with the default routing (all via PSA-A), once with
# UEROUTING=uerouting.precheck-b.yaml (all via PSA-B). 2 runs x 4 checks = the 8 checks.
# Usage: sudo tools/core-precheck.sh [seconds per flow, default 5]
# Needs: a lab started with CORE_MODE=ulcl (both "ok UEn has IP" lines). The expected exit comes from
#   results/core/mode (run-core.sh): "ulcl " -> PSA-A, "ulcl uerouting.precheck-b.yaml" -> PSA-B.
# Flows (one after the other, so each counter delta belongs to one flow):
#   UE1 camera UL: iperf3 UDP 1 Mbit/s to $DN_IP:5202 (tools/traffic.sh ue1 ul)
#   UE1 camera DL: iperf3 UDP 1 Mbit/s from $DN_IP:5201 (tools/traffic.sh ue1 dl, iperf3 -R)
#   UE2 robot UL+DL: irtt every 10 ms to $DN_IP:2112 (tools/urllc.sh ue2); UL and DL counted apart
# Evidence per check (deltas over the flow):
#   DN mangle counters: uplink = PREROUTING -i v-dn-a|v-dn-b, downlink = POSTROUTING -o v-dn-a|v-dn-b
#     (RAN/interfaces/netns.sh dn_ulcl). Downlink through PSA-B also tests the connmark return (H8).
#   PSA N6 interface counters: uplink = tx of v-psaa-dn|v-psab-dn, downlink = rx (includes ARP; small).
# Pass: expected exit >= 80 % of the nominal packets in both counters, other exit <= max(10, 2 %) of nominal.
# Valid: hub rt >= 0.98 in all rt lines written during the flows and the next one (test plan D11; the hub
#   writes one line per 10 s, tools/rfsim-hub), and the same UE IP before and after (session kept).
# Result: results/core-precheck/<time>-<exit>/ (counters.txt, table.txt, tool output, copies of the logs).
set -uo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
source "$root/RAN/interfaces/lab.env"
dur=${1:-5}
[[ $EUID -eq 0 ]] || { echo "run with sudo"; exit 1; }
case "$(cat "$root/results/core/mode" 2>/dev/null)" in
  "ulcl ") exp=a ;;
  "ulcl uerouting.precheck-b.yaml") exp=b ;;
  *) echo "core mode '$(cat "$root/results/core/mode" 2>/dev/null)': start the lab with CORE_MODE=ulcl" \
          "(and UEROUTING=uerouting.precheck-b.yaml for PSA-B)"; exit 1 ;;
esac
oth=$([[ $exp == a ]] && echo b || echo a)
EXP=${exp^^}
for u in 1 2; do ns=UE${u}_NS
  ip netns exec "${!ns}" ip -4 -o addr show dev "ue$u" 2>/dev/null | grep -q inet || { echo "UE$u has no IP - lab start failed"; exit 1; }
done
out="$root/results/core-precheck/$(date +%Y%m%d-%H%M%S)-psa-$exp"; mkdir -p "$out"
echo "pre-check: expected exit PSA-$EXP, $dur s per flow, results in $out"

ueip() { ip netns exec "$1" ip -4 -o addr show dev "$2" | awk '{print $4}' | cut -d/ -f1; }
ip1=$(ueip "$UE1_NS" ue1); ip2=$(ueip "$UE2_NS" ue2)
# host route to the DN in the UE namespaces (tools/urllc.sh does the same; tools/traffic.sh does not)
ip netns exec "$UE1_NS" ip route replace "$DN_IP/32" dev ue1
ip netns exec "$UE2_NS" ip route replace "$DN_IP/32" dev ue2

# counters: "ul_a ul_b dl_a dl_b n6ul_a n6ul_b n6dl_a n6dl_b"
ctr() {
  local m p
  # one rule per link and chain; a rule without a target has an empty column, so match the link in any field
  local f='{for (i = 3; i <= NF; i++) { if ($i == "v-dn-a") a = $1; if ($i == "v-dn-b") b = $1 }} END { print a + 0, b + 0 }'
  m=$(ip netns exec "$DN_NS" iptables -t mangle -L PREROUTING -v -x -n | awk "$f")
  p=$(ip netns exec "$DN_NS" iptables -t mangle -L POSTROUTING -v -x -n | awk "$f")
  s() { ip netns exec "$1" cat "/sys/class/net/$2/statistics/$3"; }
  echo "$m $p $(s "$PSA_A_NS" v-psaa-dn tx_packets) $(s "$PSA_B_NS" v-psab-dn tx_packets)" \
       "$(s "$PSA_A_NS" v-psaa-dn rx_packets) $(s "$PSA_B_NS" v-psab-dn rx_packets)"
}
# check <label> <ue> <dir ul|dl> <nominal packets> <before> <after>
fails=0
check() {
  local label=$1 ue=$2 dir=$3 nom=$4 b=($5) a=($6) o=0 r=PASS
  [[ $dir == dl ]] && o=2
  local ma=$((a[o]-b[o])) mb=$((a[o+1]-b[o+1])) na=$((a[o+4]-b[o+4])) nb=$((a[o+5]-b[o+5]))
  local mx=$ma my=$mb nx=$na ny=$nb
  [[ $exp == b ]] && { mx=$mb my=$ma nx=$nb ny=$na; }
  local lo=$((nom * 80 / 100)) hi=$((nom * 2 / 100)); ((hi < 10)) && hi=10
  ((mx >= lo && nx >= lo && my <= hi && ny <= hi)) || { r=FAIL; fails=$((fails + 1)); }
  printf '%-12s %-4s %-3s PSA-%s  mangle A %6d B %6d | PSA N6 A %6d B %6d | nominal %5d | %s\n' \
    "$label" "$ue" "$dir" "$EXP" "$ma" "$mb" "$na" "$nb" "$nom" "$r" | tee -a "$out/table.txt"
}

printf 'check        UE   dir exit   DN counters (packets)       | PSA N6 interface counters | nominal | result\n' | tee "$out/table.txt"
hub_out=$root/results/lab/hub.out; h0=$(wc -l <"$hub_out")
c0=$(ctr); echo "start $c0" >"$out/counters.txt"
# each flow at most dur + 30 s: with no downlink, iperf3 waited about 2 min per flow (7 Dec). Without
# --foreground, timeout also stops the children of the command (man timeout), so the iperf3 client too.
lim() { timeout -k 5 $((dur + 30)) "$@"; }
lim "$root/tools/traffic.sh" ue1 ul 1M "$dur" >"$out/ue1-ul.txt" 2>&1
c1=$(ctr); echo "ue1-ul $c1" >>"$out/counters.txt"
lim "$root/tools/traffic.sh" ue1 dl 1M "$dur" >"$out/ue1-dl.txt" 2>&1
c2=$(ctr); echo "ue1-dl $c2" >>"$out/counters.txt"
lim "$root/tools/urllc.sh" ue2 "$dur" >"$out/ue2-irtt.txt" 2>&1
c3=$(ctr); echo "ue2-irtt $c3" >>"$out/counters.txt"
# nominal: iperf3 1 Mbit/s with 1200-byte payloads (1228-byte IP packets) = 101 packets/s; irtt 100 packets/s
camn=$((1000000 * dur / (1228 * 8))); robn=$((dur * 100))
check camera ue1 ul "$camn" "$c0" "$c1"
check camera ue1 dl "$camn" "$c1" "$c2"
check robot  ue2 ul "$robn" "$c2" "$c3"
check robot  ue2 dl "$robn" "$c2" "$c3"

# hub rt: lines written during the flows, plus the next one (wait at most 11 s for it)
h1=$(wc -l <"$hub_out")
for i in {1..11}; do (( $(tail -n +"$((h1 + 1))" "$hub_out" | grep -c '\[hub\] rt') > 0 )) && break; sleep 1; done
tail -n +"$((h0 + 1))" "$hub_out" | grep '\[hub\] rt' >"$out/rt.txt"
rt_min=$(awk '{print $4}' "$out/rt.txt" | sort -n | head -1)
if [[ -z $rt_min ]] || ! awk -v r="$rt_min" 'BEGIN { exit !(r >= 0.98) }'; then
  echo "INVALID: hub rt min ${rt_min:-none} < 0.98 (see rt.txt)" | tee -a "$out/table.txt"; fails=$((fails + 1))
else echo "hub rt min $rt_min (>= 0.98)" | tee -a "$out/table.txt"; fi

# session kept: same UE IP before and after
for u in 1 2; do ns=UE${u}_NS; v=ip$u
  now=$(ueip "${!ns}" "ue$u"); echo "UE$u IP before ${!v} after $now" | tee -a "$out/table.txt"
  [[ $now == "${!v}" ]] || { echo "  FAIL UE$u IP changed" | tee -a "$out/table.txt"; fails=$((fails + 1)); }
done
cp "$root/results/core/mode" "$root"/results/core/*.log "$out/" 2>/dev/null
cp -r "$root/results/lab" "$out/lab" 2>/dev/null
ip netns exec "$DN_NS" iptables -t mangle -L -v -x -n >"$out/dn-mangle.txt"
chown -R "${SUDO_UID:-0}:${SUDO_GID:-0}" "$out"
echo "pre-check PSA-$EXP: $((7 - fails)) of 7 checks passed (4 path checks, 2 session checks, rt) == done"
