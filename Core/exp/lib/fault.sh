# Core experiment runner (phase 5, Stage 5 step 3): fault of an exit for rule C3 (functions only).
# Source lib/common.sh first. Needs root.
# Fault = 100 % packet loss on the N6 link of PSA-A or PSA-B, both directions: a root netem qdisc "loss 100%" on the
# PSA end (uplink to the DN) and on the DN end (downlink to the PSA). tc-netem(8): "loss random adds an independent
# loss probability to the packets outgoing from the chosen network interface".
# Not "ip link set down": the kernel deletes the routes through a device that goes down, and "up" does not add them
# again (test on 8 Dec in a user network namespace: route in table 102 before down, none after down, none after up).
# That would delete DN table 101/102 and the PSA route to the DN (RAN/interfaces/netns.sh:66-68, :108-109).
# The uplink loss is on the PSA end, so the lost packets do not reach the DN counters (lib/measure.sh): the counter
# of the faulty exit stays at 0. The downlink counter (POSTROUTING) still counts packets that netem then drops.
# Links (RAN/interfaces/netns.sh:105-106): PSA-A v-psaa-dn <-> DN v-dn-a, PSA-B v-psab-dn <-> DN v-dn-b.

fault_ends() { case $1 in a) echo "$PSA_A_NS:v-psaa-dn $DN_NS:v-dn-a" ;; b) echo "$PSA_B_NS:v-psab-dn $DN_NS:v-dn-b" ;; esac; }

# fault_set <a|b>: start the fault. On an error: remove it and return 1.
fault_set() {
  local e ns dev
  [[ $1 == a || $1 == b ]] || { echo "fault: exit '$1' is not a or b"; return 1; }
  for e in $(fault_ends "$1"); do
    IFS=: read -r ns dev <<<"$e"
    ip netns exec "$ns" tc qdisc replace dev "$dev" root handle 50: netem loss 100% ||
      { echo "fault: tc failed in $ns on $dev"; fault_del "$1"; return 1; }
  done
}
# fault_del [a|b]: end the fault of one exit, or of both (no argument); no error if none is set
fault_del() {
  local x e ns dev
  for x in ${1:-a b}; do
    for e in $(fault_ends "$x"); do
      IFS=: read -r ns dev <<<"$e"
      ip netns exec "$ns" tc qdisc show dev "$dev" 2>/dev/null | grep -q '^qdisc netem 50:' &&
        ip netns exec "$ns" tc qdisc del dev "$dev" root
    done
  done
  return 0
}
# fault_show: qdiscs with counters of the four N6 ends (for the run folder)
fault_show() {
  local x e ns dev
  for x in a b; do
    for e in $(fault_ends "$x"); do
      IFS=: read -r ns dev <<<"$e"
      echo "== $ns $dev"; ip netns exec "$ns" tc -s qdisc show dev "$dev"
    done
  done
}
