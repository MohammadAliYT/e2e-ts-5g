# Core experiment runner (phase 5, Stage 3): measurements (functions only).
# Design: notes/phase5-stage3-core-runner.md, section 6 (measurements) and section 7 (KPIs).
# Source lib/common.sh first. Needs root (ip netns exec, iptables, tcpdump).
# Background processes go into the array M_PIDS. The caller stops them in its exit trap with m_stop_all.
# All awk calls run with LC_ALL=C (see lib/valid.sh: LC_NUMERIC=de_DE on this host).

M_PIDS=()

# --- Per-flow counters --------------------------------------------------------------------------------------
# Temporary mangle chains in the DN namespace, one counter rule (no target, count only) for each flow, direction
# and exit: 8 rules. Two chains, because iptables(8) allows "-i" only for packets in INPUT, FORWARD and PREROUTING,
# and "-o" only in FORWARD, OUTPUT and POSTROUTING:
#   E2E_CORE_UL, jump at the top of PREROUTING: uplink into the DN, "-i v-dn-a|v-dn-b", UDP destination port.
#   E2E_CORE_DL, jump at the top of POSTROUTING: downlink out of the DN, "-o v-dn-a|v-dn-b", UDP source port.
# A rule without a target returns to the calling chain, so the CONNMARK rules of RAN/interfaces/netns.sh dn_ulcl
# still see each packet. Each rule has the comment "<flow>_<dir>_<exit>" = a column of $COUNTER_HEADER.
# Robot: irtt to $DN_IP:2112 (tools/urllc.sh). Camera: iperf3 UDP, DN port 5201 (DL) and 5202 (UL)
# (tools/traffic.sh ue1). The iperf3 control connection is TCP and is not counted.
m_chain_add() {
  local d="ip netns exec $DN_NS iptables -t mangle" flow dir x if port
  m_chain_del
  $d -N E2E_CORE_UL && $d -N E2E_CORE_DL || return 1
  for flow in $FLOWS; do
    port=$(flow_ports "$flow")
    for x in a b; do
      if=v-dn-$x
      $d -A E2E_CORE_UL -i "$if" -p udp --dport "$port" -m comment --comment "${flow}_ul_$x" || return 1
      $d -A E2E_CORE_DL -o "$if" -p udp --sport "$port" -m comment --comment "${flow}_dl_$x" || return 1
    done
  done
  $d -I PREROUTING 1 -j E2E_CORE_UL && $d -I POSTROUTING 1 -j E2E_CORE_DL || return 1
  # Camera UL into each PSA, before the tbf of lib/rate.sh: gtp5g hands the decapsulated packet to the stack of
  # the PSA namespace with netif_rx() on its device upfgtp (upstream/gtp5g src/gtpu/encap.c:936,963; device name:
  # upstream/free5gc/NFs/upf/internal/forwarder/gtp5glink.go:92), so it passes FORWARD before the N6 egress qdisc.
  for x in a b; do
    d="ip netns exec $(psa_ns "$x") iptables -t mangle"
    $d -N E2E_CORE_PSA || return 1
    $d -A E2E_CORE_PSA -i upfgtp -p udp --dport "$(flow_ports cam)" -m comment --comment "cam_psa_$x" || return 1
    $d -I FORWARD 1 -j E2E_CORE_PSA || return 1
  done
}
psa_ns() { case $1 in a) echo "$PSA_A_NS" ;; b) echo "$PSA_B_NS" ;; esac; }
# remove the jumps and the chains (also the remains of an aborted run); no error if they do not exist
m_chain_del() {
  local d="ip netns exec $DN_NS iptables -t mangle"
  while $d -D PREROUTING -j E2E_CORE_UL 2>/dev/null; do :; done
  while $d -D POSTROUTING -j E2E_CORE_DL 2>/dev/null; do :; done
  $d -F E2E_CORE_UL 2>/dev/null; $d -X E2E_CORE_UL 2>/dev/null
  $d -F E2E_CORE_DL 2>/dev/null; $d -X E2E_CORE_DL 2>/dev/null
  local x
  for x in a b; do
    d="ip netns exec $(psa_ns "$x") iptables -t mangle"
    while $d -D FORWARD -j E2E_CORE_PSA 2>/dev/null; do :; done
    $d -F E2E_CORE_PSA 2>/dev/null; $d -X E2E_CORE_PSA 2>/dev/null
  done
  return 0
}
# one row: "<epoch> <packets in the order of $COUNTER_HEADER>". iptables-save -c gives "[packets:bytes] -A ...".
m_counters() {
  local t; t=$(date +%s.%N | cut -c1-14)
  { ip netns exec "$DN_NS" iptables-save -c -t mangle
    ip netns exec "$PSA_A_NS" iptables-save -c -t mangle; ip netns exec "$PSA_B_NS" iptables-save -c -t mangle; } |
    LC_ALL=C awk -v t="$t" -v h="$COUNTER_HEADER" '
    /-A E2E_CORE_(UL|DL|PSA) / && match($0, /--comment "?[a-z]+_[a-z]+_[ab]"?/) {
      c = substr($0, RSTART + 10, RLENGTH - 10); gsub(/"/, "", c)
      split($1, p, /[\[:\]]/); n[c] = p[2] }
    END { k = split(h, col, " "); line = t
          for (i = 2; i <= k; i++) line = line " " ((col[i] in n) ? n[col[i]] : "NA")
          print line }'
}
# m_sampler <file>: header, then one row each second until it is stopped (run it in the background)
m_sampler() {
  echo "$COUNTER_HEADER" >"$1"
  while :; do m_counters >>"$1"; sleep 1; done
}
m_sampler_start() { m_sampler "$1" & M_PIDS+=($!); }

# --- N4 capture -------------------------------------------------------------------------------------------
# PFCP (UDP 8805) on the core bridge in the host namespace, where the SMF (10.100.0.1) sends and receives
# (as tools/h3-ti-test.sh). Input for check V7 and for the time of each move.  m_n4_start <pcap>
m_n4_start() {
  tcpdump -i "$CORE_BR" -n -w "$1" udp port 8805 2>"${1%.pcap}.tcpdump.log" & M_PIDS+=($!)
}

# --- Traffic ----------------------------------------------------------------------------------------------
# Each flow runs at most <seconds> + 30 s (tools/core-precheck.sh: without a downlink, iperf3 waited about
# 2 min). Without --foreground, timeout also stops the children of the command (man timeout).
# m_robot <seconds> <output file>; m_probe <seconds> <output file>; m_camera <dl|ul> <rate> <seconds> <output file>.
# PIDs: M_ROB_PID, M_PRB_PID, M_CAM_PID.
#
# Robot and probe: irtt from UE2 (Stage 5, decided by Ali on 8 Dec: the runner starts irtt itself, without -q, so
# that the controller input and the KPIs come from the same packets; tools/urllc.sh does not change).
#   Robot: to $DN_IP:2112, 227-byte payload every 10 ms (as tools/urllc.sh:6, the 5QI 82 flow).
#   Probe: to $DN_IP:2113, 227-byte payload every $PROBE_MS ms (default 20; 100 before 9 Dec: decided by Ali on 9 Dec,
#     notes/phase5-stage5-core-ctrl.md section 10). No flow rule and no TI filter has port 2113, so the probe
#     always goes through PSA-A (default PDR). Input of rule C4: delay of PSA-A while the robot is on PSA-B.
# Files, with <p> = <output file> without the extension "-irtt.txt" (for example <run>/robot):
#   <p>-live.txt   irtt output, one line per reply "seq=<n> rtt=<d> rd=<DL one-way> sd=<UL one-way> ipdv=<d>"
#                  (format "seq=%d rtt=%s%s%s ipdv=%s%s" in irtt 0.9.0; seen on 8 Dec). No line for a lost packet.
#   <p>-irtt.json  irtt JSON result (input of tools/irtt-summary.py, m_kpi_robot, m_gap)
#   <output file>  "result: <json>" or "irtt failed ...", the form of tools/urllc.sh (read by m_kpi_robot, V8)
# --wait=3s: as tools/scenario.sh:173-178 (a signal in the default wait makes irtt 0.9.0 exit without a JSON).
# One-way delays are correct: client and server use the same host clock.
m_robot() { _m_irtt "$UE2_NS" ue2 2112 10ms "$1" "$2" & M_ROB_PID=$!; M_PIDS+=($!); }
PROBE_MS=${PROBE_MS:-20}
m_probe() { _m_irtt "$UE2_NS" ue2 2113 "${PROBE_MS}ms" "$1" "$2" & M_PRB_PID=$!; M_PIDS+=($!); }
_m_irtt() { # <UE namespace> <UE device> <DN port> <interval> <seconds> <output file>
  local p=${6%-irtt.txt} rc
  {
    m_irtt_server "$3" || { echo "irtt failed: server on port $3 did not start"; return 1; }
    # the UE namespaces have no route to the DN (tools/urllc.sh:12-13)
    ip netns exec "$1" ip route replace "$DN_IP/32" dev "$2" || { echo "irtt failed: route to $DN_IP in $1"; return 1; }
    echo "# $(date -Is) irtt $2 -> $DN_IP:$3 every $4 for $5 s, 227 bytes"
    timeout -k 5 $(($5 + 30)) ip netns exec "$1" irtt client -i "$4" -d "${5}s" --wait=3s -l 227 \
      -o "$p-irtt.json" "$DN_IP:$3" >"$p-live.txt" 2>&1
    rc=$?
    if [[ $rc -eq 0 && -s $p-irtt.json ]]; then echo "result: $p-irtt.json"; else echo "irtt failed (exit $rc)"; fi
  } >"$6" 2>&1
}
# irtt server in the DN namespace on <port>, started once; it stays up for the next run (as tools/urllc.sh:31-37).
# Option -i 0: else the server refuses a 10 ms interval (tools/urllc.sh:8).
m_irtt_server() {
  ip netns exec "$DN_NS" ss -Hlun "sport = :$1" | grep -q . && return 0
  ip netns exec "$DN_NS" setsid nohup irtt server -b "$DN_IP:$1" -i 0 >"$root/results/core-exp/irtt-server-$1.log" 2>&1 </dev/null &
  sleep 1
  ip netns exec "$DN_NS" ss -Hlun "sport = :$1" | grep -q .
}
m_camera() {
  timeout -k 5 $(($3 + 30)) "$root/tools/traffic.sh" ue1 "$1" "$2" "$3" >"$4" 2>&1 & M_CAM_PID=$!; M_PIDS+=($!)
}
# wait for the flows (the exact PIDs, never a plain "wait": the sampler and tcpdump run until the trap)
m_wait_traffic() { wait ${M_ROB_PID:-} ${M_CAM_PID:-} ${M_PRB_PID:-} 2>/dev/null; }

# stop all background processes of this file: SIGINT (tcpdump writes its buffer), then SIGKILL after 1 s
m_stop_all() {
  ((${#M_PIDS[@]})) || return 0
  kill -INT "${M_PIDS[@]}" 2>/dev/null; sleep 1; kill "${M_PIDS[@]}" 2>/dev/null
  wait "${M_PIDS[@]}" 2>/dev/null; M_PIDS=()
}

# --- KPIs -------------------------------------------------------------------------------------------------
# m_kpi_robot <irtt output>: "key=value" pairs. Deadline 10 ms (5QI 82 PDB) and 9 ms (RAN part, Phase 4).
# tools/irtt-summary.py: "UL: n=<rx>/<total> p50=.. p90=.. p99=.. max=.. ms; within <d> ms: <share> %"
# (lost packets count as misses).
m_kpi_robot() {
  local j d
  j=$(sed -n 's/^result: //p' "$1" 2>/dev/null | tail -1)
  [[ -s $j ]] || { echo "rob_result=none"; return 1; }
  for d in 10 9; do python3 -I "$root/tools/irtt-summary.py" "$j" "$d"; done | LC_ALL=C awk '
    /^(UL|DL): n=/ { dir = tolower(substr($1, 1, 2))
      for (i = 2; i <= NF; i++) if (split($i, kv, "=") == 2 && kv[1] ~ /^(n|p50|p90|p99|max)$/) v[dir "_" kv[1]] = kv[2]
      for (i = 1; i <= NF; i++) if ($i == "within") v[dir "_in" $(i + 1)] = $(i + 3) }
    END { for (k in v) printf "rob_%s=%s\n", k, v[k] }' | sort
}
# m_kpi_camera <iperf3 output>: tools/traffic.sh "received <r> Mbit/s, loss <l> %, jitter <j> ms"
m_kpi_camera() {
  LC_ALL=C awk '/received [0-9.]+ Mbit\/s/ { for (i = 1; i <= NF; i++) {
      if ($i == "received") r = $(i + 1); if ($i == "loss") l = $(i + 1); if ($i == "jitter") j = $(i + 1) }
      printf "cam_rate_mbps=%s\ncam_loss_pct=%s\ncam_jitter_ms=%s\n", r, l, j; f = 1 }
    END { if (!f) print "cam_result=none" }' "$1"
}
# m_gap <irtt JSON> <from epoch> <to epoch>: for the robot packets sent in the window: "gap_ms=<longest time
# between two received replies> lost=<lost packets> n=<packets>" (irtt round_trips: client send and receive wall
# time in ns; lost = "true", "true_up" or "true_down"). Use: the interruption at a move (TI request or DELETE).
m_gap() {
  python3 -I - "$1" "$2" "$3" <<'EOF'
import json, sys
f, t0, t1 = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
rt = [r for r in json.load(open(f))["round_trips"] if t0 <= r["timestamps"]["client"]["send"]["wall"] / 1e9 <= t1]
rx = sorted(r["timestamps"]["client"]["receive"]["wall"] / 1e9 for r in rt if r["lost"] == "false")
gap = max((b - a for a, b in zip(rx, rx[1:])), default=float("nan"))
print(f"gap_ms={gap * 1000:.1f} lost={sum(r['lost'] != 'false' for r in rt)} n={len(rt)}")
EOF
}
# m_share <counters file> <flow> <dir> <from epoch> <to epoch>: packets on A and B in the window and the share
# on PSA-B, as "<flow>_<dir>_a=.. <flow>_<dir>_b=.. <flow>_<dir>_share_b=.." (share "NA" with no packets)
m_share() {
  LC_ALL=C awk -v t0="$4" -v t1="$5" -v ca="$2_$3_a" -v cb="$2_$3_b" '
    NR == 1 { for (i = 1; i <= NF; i++) { if ($i == ca) ia = i; if ($i == cb) ib = i }; next }
    !ia || !ib { exit }
    $1 <= t0 || !s { sa = $ia; sb = $ib; s = 1 }
    $1 <= t1 { ea = $ia; eb = $ib }
    END { if (!ia || !ib) { print ca "=NA " cb "=NA"; exit }
          a = ea - sa; b = eb - sb
          printf "%s=%d %s=%d %s_share_b=%s\n", ca, a, cb, b, substr(ca, 1, length(ca) - 2),
            (a + b > 0) ? sprintf("%.3f", b / (a + b)) : "NA" }' "$1"
}
# m_outage <irtt JSON>: longest run of robot packets in a row that are lost or later than 100 ms one-way (UL or DL),
# as "rob_outage_max_ms=<run length x send interval> rob_outage_pkts=<n>". KPI for rule C3 (Stage 5 step 3): the
# share within the deadline counts a lost and a late packet the same, but a robot sees a long outage as a stop.
# The 100 ms limit is a proposal (8 Dec), 10 x the 5QI 82 PDB. In run c3-fault-static-20261208-131700, UL packets sent
# at 68.6 s arrived about 2 s late (after the end of the fault at 70 s); they count as outage.
m_outage() {
  python3 -I - "$1" <<'PY'
import json, sys
j = json.load(open(sys.argv[1]))
rt = j["round_trips"]
iv = j.get("config", {}).get("params", {}).get("interval", 10e6) / 1e6   # send interval in ms (irtt config.params)
best = cur = 0
for r in rt:
    d = r.get("delay", {})
    bad = r["lost"] != "false" or max(d.get("send", 0), d.get("receive", 0)) > 100e6
    cur = cur + 1 if bad else 0
    best = max(best, cur)
print(f"rob_outage_max_ms={best * iv:.0f} rob_outage_pkts={best}")
PY
}
