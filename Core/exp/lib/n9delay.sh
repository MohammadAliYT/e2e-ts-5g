# Core experiment runner (phase 5, Stage 3): fixed delay on the N9 link between the I-UPF and PSA-A (functions only).
# Design and sources: notes/phase5-stage3-core-runner.md, section 4.1. Source lib/common.sh first. Needs root.
# On each end ($N9_ENDS): a 4-band prio qdisc, netem on band 1:4, and a u32 filter that sends only GTP-U
# (UDP 2152) to the other UPF to band 1:4. The default priomap of prio (tc-prio(8)) uses bands 1:1 to 1:3 only,
# so other packets (N3, N9 to PSA-B, PFCP) do not go through netem. netem delays egress packets (tc-netem(8)),
# so both ends get the qdisc: uplink on the I-UPF end, downlink on the PSA-A end.
# Hypotheses (test plan step 4 decides): the gtp5g packets go through the qdisc of the veth; they have no IP
# options (the u32 "ip dport" match needs a 20-byte IP header).

N9_PRIOMAP="1 2 2 2 1 2 0 0 1 1 1 1 1 1 1 1"   # default priomap of prio (tc-prio(8))

# n9_set <delay ms>: 0 = no qdisc (only remove). On an error: remove all and return 1.
n9_set() {
  local d=$1 e ns dev peer
  [[ $d =~ ^[0-9]+$ ]] || { echo "N9 delay: '$d' is not a whole number of ms"; return 1; }
  n9_del
  ((d == 0)) && return 0
  for e in $N9_ENDS; do
    IFS=: read -r ns dev peer <<<"$e"
    # shellcheck disable=SC2086 # N9_PRIOMAP is a list of 16 numbers
    ip netns exec "$ns" tc qdisc add dev "$dev" root handle 1: prio bands 4 priomap $N9_PRIOMAP &&
    ip netns exec "$ns" tc qdisc add dev "$dev" parent 1:4 handle 40: netem delay "${d}ms" limit 1000 &&
    ip netns exec "$ns" tc filter add dev "$dev" parent 1: protocol ip prio 1 u32 \
      match ip dst "$peer/32" match ip protocol 17 0xff match ip dport 2152 0xffff flowid 1:4 ||
      { echo "N9 delay: tc failed in $ns on $dev"; n9_del; return 1; }
  done
}
# n9_del: remove the root qdisc on both ends (the device gets its default qdisc again); no error if none is set
n9_del() {
  local e ns dev
  for e in $N9_ENDS; do
    IFS=: read -r ns dev _ <<<"$e"
    ip netns exec "$ns" tc qdisc show dev "$dev" 2>/dev/null | grep -q '^qdisc prio 1:' &&
      ip netns exec "$ns" tc qdisc del dev "$dev" root
  done
  return 0
}
# n9_show: qdiscs with counters and filters of both ends (for the run folder)
n9_show() {
  local e ns dev
  for e in $N9_ENDS; do
    IFS=: read -r ns dev _ <<<"$e"
    echo "== $ns $dev"
    ip netns exec "$ns" tc -s qdisc show dev "$dev"
    ip netns exec "$ns" tc filter show dev "$dev"
  done
}
# n9_step <delay ms>: change the delay during a timeline (step "n9 <ms>" of Core/exp/core-run.sh, rule C1 tests).
# If the qdisc is set: "tc qdisc change" of the netem qdisc on both ends. tc(8): "change: Some entities can be
# modified 'in place'" (handle and parent stay), so the prio qdisc, the filter and the queued packets stay.
# Hypothesis: netem drops no queued packet at a change; check: "dropped 0" of the netem qdisc in n9-post.txt.
# If no qdisc is set (start value 0 ms): n9_set (add). A step to 0 ms keeps the qdisc with "delay 0ms".
n9_step() {
  local d=$1 e ns dev
  [[ $d =~ ^[0-9]+$ ]] || { echo "N9 delay: '$d' is not a whole number of ms"; return 1; }
  for e in $N9_ENDS; do
    IFS=: read -r ns dev _ <<<"$e"
    if ! ip netns exec "$ns" tc qdisc show dev "$dev" 2>/dev/null | grep -q '^qdisc netem 40:'; then
      ((d == 0)) && continue
      n9_set "$d"; return
    fi
  done
  for e in $N9_ENDS; do
    IFS=: read -r ns dev _ <<<"$e"
    ip netns exec "$ns" tc qdisc show dev "$dev" 2>/dev/null | grep -q '^qdisc netem 40:' || continue
    ip netns exec "$ns" tc qdisc change dev "$dev" parent 1:4 handle 40: netem delay "${d}ms" limit 1000 ||
      { echo "N9 delay: tc change failed in $ns on $dev"; return 1; }
  done
}
