#!/usr/bin/env bash
# Usage: sudo [CORE_MODE=single|ulcl] ./netns.sh up|down|status
#   CORE_MODE=single (default): one UPF in $UPF_NS with N6 to $DN_NS (unchanged since phase 1).
#   CORE_MODE=ulcl: $UPF_NS is the I-UPF (no N6). PSA-A and PSA-B have their own namespaces and one N6 link
#     each to $DN_NS. $DN_IP is on lo in $DN_NS. Downlink return (option c, phase 5): a reply leaves the DN on the
#     link where the last uplink packet of the same connection came in (connmark), new flows start via PSA-A.
#   To change the mode: netns.sh down, then netns.sh up with the new CORE_MODE.
set -euo pipefail
source "$(dirname "$0")/lab.env"
mode=${CORE_MODE:-single}
[[ $mode == single || $mode == ulcl ]] || { echo "unknown CORE_MODE: $mode (single, ulcl)" >&2; exit 1; }

mkns() { ip netns list | grep -qw "$1" || ip netns add "$1"; ip netns exec "$1" ip link set lo up; }

# veth between two namespaces: $1 nsA $2 ifA $3 ipA/len  $4 nsB $5 ifB $6 ipB/len
link_ns() {
  if ! ip netns exec "$1" ip link show "$2" &>/dev/null; then
    ip link add "$2" type veth peer name "$5"
    ip link set "$2" netns "$1"; ip link set "$5" netns "$4"
    ip netns exec "$1" ip addr add "$3" dev "$2"
    ip netns exec "$4" ip addr add "$6" dev "$5"
  fi
  ip netns exec "$1" ip link set "$2" up; ip netns exec "$4" ip link set "$5" up
}

# veth from a namespace to the core bridge: $1 ns  $2 suffix  $3 ip/len
link_br() {
  if ! ip link show "v-br-$2" &>/dev/null; then
    ip link add "v-br-$2" type veth peer name "v-$2-core"
    ip link set "v-$2-core" netns "$1"
    ip link set "v-br-$2" master "$CORE_BR"
    ip netns exec "$1" ip addr add "$3" dev "v-$2-core"
  fi
  ip link set "v-br-$2" up; ip netns exec "$1" ip link set "v-$2-core" up
}

# the other mode must not be set up already (netns.sh up only adds, it does not remove)
mode_guard() {
  local psa=no n6=no
  ip netns list | grep -qw "$PSA_A_NS" && psa=yes
  ip netns exec "$UPF_NS" ip link show v-upf-dn &>/dev/null && n6=yes
  if [[ $mode == single && $psa == yes ]] || [[ $mode == ulcl && $n6 == yes ]]; then
    echo "namespaces are set up for the other core mode - run: sudo $0 down, then up with CORE_MODE=$mode" >&2
    exit 1
  fi
}

# ulcl: DN with two N6 links. Replies follow the link of the last uplink packet of the same connection:
# PREROUTING saves the input link in the connection mark (each packet), OUTPUT copies it to the packet mark,
# and a policy rule per mark selects the table with the route to the UE pool via that PSA.
# rp_filter off: after a switch the uplink comes in on the link that is not the main-table route back.
# Evidence: CONNMARK --set-mark/--restore-mark (man iptables-extensions, CONNMARK); ip rule fwmark selector
# (man ip-rule); the mangle OUTPUT chain reroutes a local packet when skb->mark changed (linux v6.8
# net/ipv4/netfilter/iptable_mangle.c ipt_mangle_out -> ip_route_me_harder); rp_filter uses the max of
# conf/all and conf/<if> (docs.kernel.org/networking/ip-sysctl.html), so both are set to 0.
# Not yet tested in this lab (hypothesis H8): Stage 2 path check, reply counters on v-dn-b after a switch.
dn_ulcl() {
  local d="ip netns exec $DN_NS"
  $d ip addr replace "$DN_IP/32" dev lo
  $d sysctl -qw net.ipv4.conf.all.rp_filter=0 net.ipv4.conf.default.rp_filter=0 \
    net.ipv4.conf.v-dn-a.rp_filter=0 net.ipv4.conf.v-dn-b.rp_filter=0
  # src $DN_IP: else a socket not bound to an address (iperf3 -s) sends from 10.150.1.2/10.150.2.2, and the
  # client's connected UDP socket drops it ("the only address from which datagrams are received", man 2
  # connect; iperf3 "unable to read from stream socket", 7 Dec). "src: the source address to prefer when
  # sending to the destinations covered by the route prefix" (man ip-route). irtt binds $DN_IP (-b) and worked.
  $d ip route replace "$UE_POOL" via "$PSA_A_N6_IP" src "$DN_IP"               # main table: new flows via PSA-A
  $d ip route replace "$UE_POOL" via "$PSA_A_N6_IP" src "$DN_IP" table 101
  $d ip route replace "$UE_POOL" via "$PSA_B_N6_IP" src "$DN_IP" table 102
  $d ip rule show | grep -q 'fwmark 0x1 lookup 101' || $d ip rule add fwmark 1 table 101
  $d ip rule show | grep -q 'fwmark 0x2 lookup 102' || $d ip rule add fwmark 2 table 102
  $d iptables -t mangle -C PREROUTING -i v-dn-a -j CONNMARK --set-mark 1 2>/dev/null \
    || $d iptables -t mangle -A PREROUTING -i v-dn-a -j CONNMARK --set-mark 1
  $d iptables -t mangle -C PREROUTING -i v-dn-b -j CONNMARK --set-mark 2 2>/dev/null \
    || $d iptables -t mangle -A PREROUTING -i v-dn-b -j CONNMARK --set-mark 2
  $d iptables -t mangle -C OUTPUT -j CONNMARK --restore-mark 2>/dev/null \
    || $d iptables -t mangle -A OUTPUT -j CONNMARK --restore-mark
  # counters per exit (no target: count only). Uplink = the PREROUTING rules above, downlink = these.
  for i in v-dn-a v-dn-b; do
    $d iptables -t mangle -C POSTROUTING -o "$i" 2>/dev/null || $d iptables -t mangle -A POSTROUTING -o "$i"
  done
}

case "${1:-}" in
  up)
    mkns "$RAN_NS"; mkns "$UE1_NS"; mkns "$UE2_NS"; mkns "$UPF_NS"; mkns "$DN_NS"
    mode_guard
    # UE <-> RAN (RFsim "air")
    link_ns "$RAN_NS" v-ran-ue1 "$UE1_RAN_IP/24" "$UE1_NS" v-ue1 "$UE1_IP/24"
    link_ns "$RAN_NS" v-ran-ue2 "$UE2_RAN_IP/24" "$UE2_NS" v-ue2 "$UE2_IP/24"
    # core bridge on host (AMF N2, SMF N4)
    ip link show "$CORE_BR" &>/dev/null || ip link add "$CORE_BR" type bridge
    ip addr show dev "$CORE_BR" | grep -q "$CORE_BR_IP/" || ip addr add "$CORE_BR_IP/24" dev "$CORE_BR"
    ip link set "$CORE_BR" up
    link_br "$RAN_NS" ran "$RAN_CORE_IP/24"      # CU N2/N3
    link_br "$UPF_NS" upf "$UPF_CORE_IP/24"      # UPF (ulcl: I-UPF) N3/N4 (ulcl: also N9)
    ip netns exec "$UPF_NS" sysctl -qw net.ipv4.ip_forward=1
    if [[ $mode == single ]]; then
      # UPF <-> DN (N6)
      link_ns "$UPF_NS" v-upf-dn "$UPF_N6_IP/24" "$DN_NS" v-dn "$DN_IP/24"
      ip netns exec "$DN_NS"  ip route replace "$UE_POOL" via "$UPF_N6_IP"
    else
      mkns "$PSA_A_NS"; mkns "$PSA_B_NS"
      link_br "$PSA_A_NS" psaa "$PSA_A_CORE_IP/24"   # PSA-A N4/N9
      link_br "$PSA_B_NS" psab "$PSA_B_CORE_IP/24"   # PSA-B N4/N9
      link_ns "$PSA_A_NS" v-psaa-dn "$PSA_A_N6_IP/24" "$DN_NS" v-dn-a "$DN_A_IP/24"   # PSA-A N6
      link_ns "$PSA_B_NS" v-psab-dn "$PSA_B_N6_IP/24" "$DN_NS" v-dn-b "$DN_B_IP/24"   # PSA-B N6
      for ns in "$PSA_A_NS" "$PSA_B_NS"; do ip netns exec "$ns" sysctl -qw net.ipv4.ip_forward=1; done
      ip netns exec "$PSA_A_NS" ip route replace "$DN_IP/32" via "$DN_A_IP"
      ip netns exec "$PSA_B_NS" ip route replace "$DN_IP/32" via "$DN_B_IP"
      dn_ulcl
    fi
    # Docker/br_netfilter: let traffic pass within br-core
    if [[ "$(sysctl -n net.bridge.bridge-nf-call-iptables 2>/dev/null || echo 0)" == 1 ]]; then
      iptables -C FORWARD -i "$CORE_BR" -o "$CORE_BR" -j ACCEPT 2>/dev/null \
        || iptables -I FORWARD -i "$CORE_BR" -o "$CORE_BR" -j ACCEPT
    fi
    ;;
  down)   # RAN ns is kept; deleting a ns removes its veths
    # A process left in a namespace keeps it alive after "ip netns delete" ("the network namespace persists until
    # it has no more users", man ip-netns), with its veth, so the next "up" fails (7 Dec: two pings of an aborted
    # scenario run held the UE namespaces). Stop such processes first, as the man page example does
    # ("ip netns pids net0 | xargs kill"), and delete the RAN ends of the UE links directly.
    for ns in "$UE1_NS" "$UE2_NS" "$UPF_NS" "$DN_NS" "$PSA_A_NS" "$PSA_B_NS"; do
      ip netns list | grep -qw "$ns" || continue
      pids=$(ip netns pids "$ns" 2>/dev/null | xargs)   # one line, separated by spaces
      if [[ -n $pids ]]; then
        echo "  $ns: stop leftover processes: $(ps -o comm= -p ${pids// /,} | sort | uniq -c | xargs)"
        kill $pids 2>/dev/null || true; sleep 1
      fi
      ip netns del "$ns" 2>/dev/null || true
    done
    for i in v-ran-ue1 v-ran-ue2; do ip netns exec "$RAN_NS" ip link del "$i" 2>/dev/null || true; done
    ip link del v-br-ran 2>/dev/null || true
    ip link del "$CORE_BR" 2>/dev/null || true
    ;;
  status)
    ip netns list
    echo "== host $CORE_BR"; ip -br addr show dev "$CORE_BR" 2>/dev/null || echo "  missing"
    for ns in "$RAN_NS" "$UE1_NS" "$UE2_NS" "$UPF_NS" "$PSA_A_NS" "$PSA_B_NS" "$DN_NS"; do
      ip netns list | grep -qw "$ns" || continue
      echo "== $ns"; ip netns exec "$ns" ip -br addr | grep -v '^lo'
    done
    echo "== $DN_NS routes"; ip netns exec "$DN_NS" ip route
    if ip netns list | grep -qw "$PSA_A_NS"; then
      echo "== $DN_NS rules"; ip netns exec "$DN_NS" ip rule
      echo "== $DN_NS table 101/102"; ip netns exec "$DN_NS" ip route show table 101; ip netns exec "$DN_NS" ip route show table 102
    fi
    ;;
  *) echo "Usage: $0 up|down|status" >&2; exit 1 ;;
esac
