#!/usr/bin/env bash
# URLLC test: irtt one-way delay between one UE and the data network (W5, 2 Dec).
# Usage: tools/urllc.sh <ue1|ue2> <seconds> [load]
#   load (optional): a tools/traffic.sh flow that runs at the same time and for the same time,
#   for example "ue1 ul 15M". Without it, only the irtt flow runs.
# irtt: 227-byte payload (255-byte IP packet) every 10 ms to $DN_IP:2112, the 5QI 82 flow of D2
#   (change with IRTT_INTERVAL, IRTT_LEN). 300 s gives 30,000 packets, enough to judge 1e-4.
# Server: irtt in the DN namespace on port 2112 (option -i 0, else irtt drops a 10 ms interval).
#   Started here if it does not run; it stays up for the next test.
# Route: the UE namespaces have no route to the DN (lab-up uses ping -I). irtt needs one, so this script
#   sets a host route $DN_IP/32 dev <ue> (lost at a UE restart, set again on each call).
# Result: results/urllc/<time>-<ue>[-load].json (irtt JSON) and the summary of tools/irtt-summary.py
#   (UL/DL one-way delay percentiles and the share within 9 ms, the RAN part of the 5QI 82 PDB).
# Run in the background (survives an SSH drop), several tests one after the other:
#   sudo -v && (sudo setsid nohup bash -c 'tools/urllc.sh ue2 300; tools/urllc.sh ue2 300 "ue1 ul 15M"' \
#     > /tmp/urllc-run.log 2>&1 < /dev/null &)
set -uo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
source "$root/RAN/interfaces/lab.env"
[[ $# -ge 2 ]] || { echo "usage: $0 <ue1|ue2> <seconds> [\"<ue> <dl|ul> <rate>\"]"; exit 1; }
ue=$1 dur=$2 load=${3:-}
case $ue in ue1) ns=$UE1_NS ;; ue2) ns=$UE2_NS ;; *) echo "ue1|ue2"; exit 1 ;; esac
port=2112 interval=${IRTT_INTERVAL:-10ms} len=${IRTT_LEN:-227}

sudo ip netns exec "$ns" ip -4 -o addr show dev "$ue" 2>/dev/null | grep -q inet || { echo "$ue has no IP"; exit 1; }
out="$root/results/urllc"; mkdir -p "$out"
tag=""; [[ -n $load ]] && tag="-load-$(tr ' ' '-' <<<"$load")"
f="$out/$(date +%Y%m%d-%H%M%S)-$ue$tag.json"

# irtt server in the DN namespace (start once)
if ! sudo ip netns exec "$DN_NS" ss -Hlun "sport = :$port" | grep -q .; then
  sudo ip netns exec "$DN_NS" setsid nohup irtt server -b "$DN_IP:$port" -i 0 >"$out/irtt-server.log" 2>&1 </dev/null &
  sleep 1
  sudo ip netns exec "$DN_NS" ss -Hlun "sport = :$port" | grep -q . || { echo "irtt server did not start, see $out/irtt-server.log"; exit 1; }
  echo "irtt server started in $DN_NS on $DN_IP:$port"
fi

# host route to the DN in the UE namespace
sudo ip netns exec "$ns" ip route replace "$DN_IP/32" dev "$ue" || { echo "route to $DN_IP in $ns failed"; exit 1; }

# optional load flow, same duration (started first, so it runs during the whole irtt test)
load_pid=""
if [[ -n $load ]]; then
  read -r -a l <<<"$load"
  [[ ${#l[@]} -eq 3 ]] || { echo "load must be \"<ue> <dl|ul> <rate>\""; exit 1; }
  "$root/tools/traffic.sh" "${l[@]}" "$((dur + 2))" & load_pid=$!
  sleep 2
fi

echo "# $(date -Is) urllc $ue ${dur}s, irtt every $interval, $len bytes${load:+, load: $load}"
sudo ip netns exec "$ns" irtt client -i "$interval" -d "${dur}s" -l "$len" -q -o "$f" "$DN_IP:$port"
rc=$?
[[ -n $load_pid ]] && wait "$load_pid"
[[ $rc -eq 0 && -s $f ]] || { echo "irtt failed (exit $rc), no result in $f"; exit 1; }
python3 -I "$root/tools/irtt-summary.py" "$f"
echo "result: $f"
