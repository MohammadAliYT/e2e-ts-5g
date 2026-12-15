# Core experiment runner (phase 5, Stage 3): fixed delay on the N9 link between the I-UPF and a PSA (functions only).
# Design and sources: notes/phase5-stage3-core-runner.md, section 4.1. Source lib/common.sh first. Needs root.
# On each end ($N9_ENDS): a prio qdisc with 5 bands, netem on band 1:4, and a u32 filter that sends only GTP-U
# (UDP 2152) to the other UPF to band 1:4. The default priomap of prio (tc-prio(8)) uses bands 1:1 to 1:3 only,
# so other packets (N3, N9 to the other PSA, PFCP) do not go through this netem.
# PSA-B (argument "b", 14 Dec; default "a"): the same with band 1:5 and its own netem (41:) on $N9_ENDS_B. Both links use
# the same device of the I-UPF, so each PSA has its own band there, and the two delays are independent. netem delays egress packets (tc-netem(8)),
# so both ends get the qdisc: uplink on the I-UPF end, downlink on the PSA-A end.
# Hypotheses (test plan step 4 decides): the gtp5g packets go through the qdisc of the veth; they have no IP
# options (the u32 "ip dport" match needs a 20-byte IP header).

N9_PRIOMAP="1 2 2 2 1 2 0 0 1 1 1 1 1 1 1 1"   # default priomap of prio (tc-prio(8))

# link ends, band and netem handle of a PSA
n9_psa() { # <a|b>: sets N9_E, N9_BAND, N9_H
  case $1 in
    a) N9_E=$N9_ENDS N9_BAND=4 N9_H=40 ;;
    b) N9_E=$N9_ENDS_B N9_BAND=5 N9_H=41 ;;
    *) echo "N9 delay: '$1' is not a or b"; return 1 ;;
  esac
}
n9_has() { ip netns exec "$1" tc qdisc show dev "$2" 2>/dev/null | grep -q "^qdisc $3:"; }   # <namespace> <device> <"prio 1" | "netem 40" ...>
# n9_add <delay ms> <a|b>: what is missing for the delay of this PSA; the other PSA is not touched. On an error: remove all, return 1.
n9_add() {
  local d=$1 e ns dev peer N9_E N9_BAND N9_H
  n9_psa "$2" || return 1
  for e in $N9_E; do
    IFS=: read -r ns dev peer <<<"$e"
    n9_has "$ns" "$dev" "netem $N9_H" && continue
    # shellcheck disable=SC2086 # N9_PRIOMAP is a list of 16 numbers
    { n9_has "$ns" "$dev" "prio 1" || ip netns exec "$ns" tc qdisc add dev "$dev" root handle 1: prio bands 5 priomap $N9_PRIOMAP; } &&
    ip netns exec "$ns" tc qdisc add dev "$dev" parent "1:$N9_BAND" handle "$N9_H:" netem delay "${d}ms" limit 1000 &&
    ip netns exec "$ns" tc filter add dev "$dev" parent 1: protocol ip prio 1 u32 \
      match ip dst "$peer/32" match ip protocol 17 0xff match ip dport 2152 0xffff flowid "1:$N9_BAND" ||
      { echo "N9 delay: tc failed in $ns on $dev"; n9_del; return 1; }
  done
}
# n9_set <delay ms>: delay of PSA-A, 0 = no qdisc. It first removes all (also the delay of PSA-B). On an error: remove all and return 1.
n9_set() {
  local d=$1
  [[ $d =~ ^[0-9]+$ ]] || { echo "N9 delay: '$d' is not a whole number of ms"; return 1; }
  n9_del || return 1
  ((d == 0)) || n9_add "$d" a
}
# n9_del: remove the root qdisc on all ends of both PSAs (the device gets its default qdisc again); no error if none is set.
# Each end is checked after the removal and tried a second time: on 15 Dec one removal failed without a message and the delay
# stayed on PSA-A (V12 of joint-story-joint-new-20261215-045725). Return 1 if a delay stays on an end.
n9_del() {
  local e ns dev try rc=0
  for e in $N9_ENDS $N9_ENDS_B; do
    IFS=: read -r ns dev _ <<<"$e"
    for try in 1 2; do
      n9_has "$ns" "$dev" "prio 1" || break
      ip netns exec "$ns" tc qdisc del dev "$dev" root || echo "N9 delay: tc del failed in $ns on $dev (try $try)"
    done
    n9_has "$ns" "$dev" "prio 1" && { echo "N9 delay: the delay stays in $ns on $dev"; rc=1; }
  done
  return $rc
}
# n9_show: qdiscs with counters and filters of both ends of PSA-A (for the run folder), and of the PSA-B end if it has a delay
n9_show() {
  local e ns dev
  for e in $N9_ENDS ${N9_ENDS_B##* }; do
    IFS=: read -r ns dev _ <<<"$e"
    [[ $e == "${N9_ENDS_B##* }" ]] && ! n9_has "$ns" "$dev" "prio 1" && continue
    echo "== $ns $dev"
    ip netns exec "$ns" tc -s qdisc show dev "$dev"
    ip netns exec "$ns" tc filter show dev "$dev"
  done
}
# n9_step <delay ms|cut> [a|b]: change the delay of a PSA (default a) during a timeline (step "n9 <ms>" of Core/exp/core-run.sh, rule C1
# tests; "n9 b <ms>" and "cut" only in the joint timelines).
# cut = 100 % loss of GTP-U on N9 in both directions (tc-netem(8) "loss random", as lib/fault.sh on N6): user packets and the GTP-U echo
# are lost, PFCP (N4) is not. A later step with a delay ends the cut: a change sets all values of netem again.
# If the qdisc is set: "tc qdisc change" of the netem qdisc on both ends. tc(8): "change: Some entities can be
# modified 'in place'" (handle and parent stay), so the prio qdisc, the filter and the queued packets stay.
# Hypothesis: netem drops no queued packet at a change; check: "dropped 0" of the netem qdisc in n9-post.txt.
# If no qdisc is set (start value 0 ms): n9_add. A step to 0 ms keeps the qdisc with "delay 0ms".
n9_step() {
  local d=$1 x=${2:-a} e ns dev loss=() N9_E N9_BAND N9_H
  [[ $d == cut ]] && d=0 loss=(loss 100%)
  [[ $d =~ ^[0-9]+$ ]] || { echo "N9 delay: '$d' is not a whole number of ms"; return 1; }
  n9_psa "$x" || return 1
  for e in $N9_E; do
    IFS=: read -r ns dev _ <<<"$e"
    if ! n9_has "$ns" "$dev" "netem $N9_H"; then
      ((d == 0 && ${#loss[@]} == 0)) && continue
      n9_add "$d" "$x" || return 1
    fi
  done
  for e in $N9_E; do
    IFS=: read -r ns dev _ <<<"$e"
    n9_has "$ns" "$dev" "netem $N9_H" || continue
    ip netns exec "$ns" tc qdisc change dev "$dev" parent "1:$N9_BAND" handle "$N9_H:" netem delay "${d}ms" "${loss[@]}" limit 1000 ||
      { echo "N9 delay: tc change failed in $ns on $dev"; return 1; }
  done
}
