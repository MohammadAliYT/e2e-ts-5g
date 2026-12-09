# Core experiment runner (phase 5, Stage 5 step 4): rate limit of an exit for rule C2 (functions only).
# Source lib/common.sh and lib/fault.sh first (same link ends). Needs root.
# Rate limit = token bucket filter (tbf) as root qdisc on the N6 link of PSA-A or PSA-B, both ends: the PSA end
# (uplink to the DN) and the DN end (downlink to the PSA). Same links as lib/fault.sh (fault_ends). Design:
# notes/phase5-stage5-two-flow.md section 5.
#   tc-tbf(8): "latency ... specifies the maximum amount of time a packet can sit in the TBF": the queue is bounded
#   in time (RATE_LATENCY, default 50ms), for camera (1200 bytes) and robot (227 bytes) packets alike.
#   tc-tbf(8) "burst": "The minimum buffer size can be calculated by dividing the rate by HZ" and "For 10mbit/s on
#   Intel, you need at least 10kbyte buffer". CONFIG_HZ=1000 on this host: 6 Mbit/s needs >= 750 bytes; RATE_BURST
#   default 10kb.
# The uplink limit is on the PSA end, so the DN counters (lib/measure.sh, PREROUTING on v-dn-a/v-dn-b) count the
# packets that passed the limit (delivered packets).
# A fault (lib/fault.sh) and a rate limit use the root qdisc of the same devices: the runner refuses a timeline that
# has both steps for the same exit (core-run.sh).
RATE_BURST=${RATE_BURST:-10kb}
RATE_LATENCY=${RATE_LATENCY:-50ms}

# rate_set <a|b> <Mbit/s>: set or change the limit (tc qdisc replace). On an error: remove it and return 1.
rate_set() {
  local e ns dev
  [[ $1 == a || $1 == b ]] || { echo "rate: exit '$1' is not a or b"; return 1; }
  [[ $2 =~ ^[0-9]+(\.[0-9]+)?$ ]] || { echo "rate: '$2' is not Mbit/s"; return 1; }
  for e in $(fault_ends "$1"); do
    IFS=: read -r ns dev <<<"$e"
    ip netns exec "$ns" tc qdisc replace dev "$dev" root handle 60: tbf rate "${2}mbit" burst "$RATE_BURST" \
      latency "$RATE_LATENCY" || { echo "rate: tc failed in $ns on $dev"; rate_del "$1"; return 1; }
  done
}
# rate_del [a|b]: remove the limit of one exit, or of both (no argument); no error if none is set
rate_del() {
  local x e ns dev
  for x in ${1:-a b}; do
    for e in $(fault_ends "$x"); do
      IFS=: read -r ns dev <<<"$e"
      ip netns exec "$ns" tc qdisc show dev "$dev" 2>/dev/null | grep -q '^qdisc tbf 60:' &&
        ip netns exec "$ns" tc qdisc del dev "$dev" root
    done
  done
  return 0
}
# rate_show: tbf qdiscs with counters (sent, dropped, overlimits) of the four N6 ends
rate_show() {
  local x e ns dev
  for x in a b; do
    for e in $(fault_ends "$x"); do
      IFS=: read -r ns dev <<<"$e"
      echo "== $ns $dev"; ip netns exec "$ns" tc -s qdisc show dev "$dev" | grep -A3 '^qdisc tbf 60:' || echo "(no tbf)"
    done
  done
}
