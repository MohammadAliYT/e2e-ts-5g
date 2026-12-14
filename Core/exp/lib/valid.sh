# Core experiment runner (phase 5, Stage 3): run validity checks V1-V12 (functions only).
# Design and sources: notes/phase5-stage3-core-runner.md, section 5 (checks) and section 4.1 (N9 delay).
# Source lib/common.sh first. Each check writes one line "Vn PASS|FAIL <detail>" to stdout, and also to
# $VALID_LOG if it is set. Return value: 0 = PASS, 1 = FAIL.
# Live checks need the running lab: V3 (core logs), V4 and V11 (MongoDB), V12 (tc, root).
# Checks on a run folder can also run later on saved data: V1, V2 (mode file copy), V5-V10.
# All awk and sort calls run with LC_ALL=C: with LC_NUMERIC=de_DE (this host), mawk converts an input field such as
# "1796679503.185" or "0.97" with a decimal comma (result 1796679503 or 0), and printf writes "0,97" (seen on 8 Dec).

_vres() { # <check> <0 = pass> <detail>
  local r=PASS; [[ $2 == 0 ]] || r=FAIL
  echo "$1 $r $3"
  [[ -n ${VALID_LOG:-} ]] && echo "$1 $r $3" >>"$VALID_LOG"
  [[ $2 == 0 ]]
}

# V1: lab start passed: both "ok UEn has IP" lines (tools/scenario.sh:211).  v1_labstart <lab-up log>
v1_labstart() {
  local n; n=$(grep -cE 'ok +UE[12] has IP' "$1" 2>/dev/null)
  _vres V1 $(( ${n:-0} == 2 ? 0 : 1 )) "lab start: ${n:-0} of 2 'ok UEn has IP' lines ($1)"
}

# V2: core mode file is the value for the mode (Core/run-core.sh writes it, tools/lab-up.sh:47-53 compares it).
# v2_mode <mode> <mode file>
v2_mode() {
  local want have; want=$(mode_file_want "$1") || { _vres V2 1 "unknown mode $1"; return; }
  have=$(cat "$2" 2>/dev/null) || { _vres V2 1 "no mode file $2"; return; }
  [[ $have == "$want" ]]; _vres V2 $? "mode $1: file '$have', expected '$want'"
}

# V3: NRF with "oauth: false", and the NFs of this core start got that setting.
# Core/run-core.sh writes nrfcfg.effective.yaml in ulcl mode; nef.log is new at each core start (run-core.sh
# moves the old log) and has "OAuth2 setting receive from NRF: <value>".  v3_oauth <nrfcfg.effective.yaml> <nef.log>
v3_oauth() {
  local cfg=no nef
  grep -qE '^ +oauth: false' "$1" 2>/dev/null && cfg=yes
  nef=$(grep -aoE 'OAuth2 setting receive from NRF: [a-z]+' "$2" 2>/dev/null | tail -1 | LC_ALL=C awk '{print $NF}')
  [[ $cfg == yes && $nef == false ]]; _vres V3 $? "nrf config oauth false: $cfg; NEF got: ${nef:-no line}"
}

# V4: no traffic influence data in the UDR (applicationData.influenceData). Run core-start data is dropped only at
# core start (Core/run-core.sh:72-75); stored data moved the robot flow from t = 0 in
# results/h3/20261207-230136-gpsi-preuse.  v4_influence [label]
v4_influence() {
  local n
  n=$(mongosh free5gc --quiet --eval 'print(db.getCollection("applicationData.influenceData").countDocuments())' 2>/dev/null)
  [[ $n =~ ^[0-9]+$ ]] || { _vres V4 1 "${1:-} MongoDB query failed"; return; }
  _vres V4 $(( n == 0 ? 0 : 1 )) "${1:+$1: }influenceData count $n (expected 0)"
}

# V5: a flow is on its expected exit in the first 10 s of the timeline: >= 80 % of its packets (pass rule of
# tools/core-precheck.sh:16), and the flow is present (>= <min packets> in total).
# v5_exit <counters.csv> <t0 epoch> <flow rob|cam> <dir ul|dl> <expected exit a|b> <min packets> [window s, 10]
v5_exit() {
  local f=$1 t0=$2 flow=$3 dir=$4 exp=$5 min=$6 w=${7:-10} out
  out=$(LC_ALL=C awk -v t0="$t0" -v w="$w" -v ca="${flow}_${dir}_a" -v cb="${flow}_${dir}_b" '
    NR == 1 { for (i = 1; i <= NF; i++) { if ($i == ca) ia = i; if ($i == cb) ib = i }; next }
    !ia || !ib { exit }
    $1 <= t0 || !s { sa = $ia; sb = $ib; s = 1 }
    $1 >= t0 + w && !e { ea = $ia; eb = $ib; e = 1 }
    { la = $ia; lb = $ib }
    END { if (!ia || !ib) { print "nocol"; exit }
          if (!e) { ea = la; eb = lb }
          print ea - sa, eb - sb }' "$f" 2>/dev/null)
  [[ $out == nocol || -z $out ]] && { _vres V5 1 "$flow $dir: no columns ${flow}_${dir}_a/b in $f"; return; }
  local da db x tot; read -r da db <<<"$out"
  x=$da; [[ $exp == b ]] && x=$db
  tot=$((da + db))
  local ok=1 pct="-"
  ((tot > 0)) && pct=$(LC_ALL=C awk -v x="$x" -v t="$tot" 'BEGIN { printf "%.1f", 100 * x / t }')
  ((tot >= min && x * 100 >= tot * 80)) && ok=0
  _vres V5 $ok "$flow $dir first ${w} s: A $da B $db, expected ${exp^^} $pct % (>= 80 %), total $tot (>= $min)"
}

# V6: hub rt >= 0.98 in the rt lines up to the timeline end (test plan D11 and item 27; same rule as
# tools/scenario.sh:323-333). Hub time stamps are local HH:MM:SS.mmm.  v6_rt <rt.txt> <tend epoch> [min, 0.98]
v6_rt() {
  local f=$1 tend=$2 min=${3:-0.98} tsod rt_min
  tsod=$(LC_ALL=C awk -v e="$tend" -v m="$(date -d "$(date -d "@${tend%.*}" +%F) 00:00" +%s)" 'BEGIN { printf "%.3f", e - m }')
  rt_min=$(LC_ALL=C awk -v e="$tsod" '/\[hub\] rt/ { split($1, c, ":"); d = c[1] * 3600 + c[2] * 60 + c[3] - e
      if (d > 43200) d -= 86400; else if (d < -43200) d += 86400
      if (d <= 0) print $4 }' "$f" 2>/dev/null | LC_ALL=C sort -n | head -1)
  [[ -n $rt_min ]] || { _vres V6 1 "no hub rt line up to the timeline end ($f)"; return; }
  LC_ALL=C awk -v r="$rt_min" -v m="$min" 'BEGIN { exit !(r >= m) }'; _vres V6 $? "hub rt min $rt_min (>= $min)"
}

# V7: session kept. (1) The same UE IP addresses before and after (tools/h3-ti-test.sh). (2) No PFCP session
# establishment request (message type 50) to the I-UPF during the timeline. Hypothesis for (2): a new PDU session
# starts with a session establishment at the I-UPF; the first dry run decides.
# v7_session <ue-ip-before.txt> <ue-ip-after.txt> <n4.pcap> <t0 epoch> <tend epoch>
v7_session() {
  local b a n
  b=$(cat "$1" 2>/dev/null); a=$(cat "$2" 2>/dev/null)
  n=$(tshark -r "$3" -Y "pfcp.msg_type == 50 && ip.dst == $UPF_CORE_IP && frame.time_epoch >= $4 && frame.time_epoch <= $5" \
      2>/dev/null | wc -l)
  local ok=1
  [[ -n $b && $b == "$a" && -r $3 ]] && ((n == 0)) && ok=0
  _vres V7 $ok "UE IP before '$b' after '$a'; PFCP session establishment to I-UPF in the timeline: $n$([[ -r $3 ]] || echo ' (no N4 capture)')"
}

# V8: flow results exist (the flow KPIs are the result of a run). irtt: "result: <json>" (tools/urllc.sh) and the
# file; iperf3: "received <rate> Mbit/s" (tools/traffic.sh).  v8_results <robot irtt output> <camera iperf3 output>
# Mode ctrl: also the probe irtt result (3rd argument; Core/exp/lib/measure.sh m_probe).
v8_results() { # <robot output> <camera output> [probe output]
  local j ok=1 rob=no cam=no prb=- jp
  j=$(sed -n 's/^result: //p' "$1" 2>/dev/null | tail -1)
  [[ -n $j && -s $j ]] && rob=yes
  grep -qE 'received [0-9.]+ Mbit/s' "$2" 2>/dev/null && cam=yes
  if [[ -n ${3:-} ]]; then
    prb=no; jp=$(sed -n 's/^result: //p' "$3" 2>/dev/null | tail -1); [[ -n $jp && -s $jp ]] && prb=yes
  fi
  [[ $rob == yes && $cam == yes && $prb != no ]] && ok=0
  _vres V8 $ok "robot irtt result: $rob${j:+ ($j)}; camera iperf3 result: $cam${3:+; probe irtt result: $prb}"
}

# V9 (mode ctrl): the controller ran to the end, its decision log exists, each TI subscription it made has a DELETE
# with answer 204, and no influence data stays (V4 after the stop). The NEF keeps its subscriptions in memory only
# (Core/run-core.sh:73-74).
# TI log form (Core/ctrl/act.py, the same as Core/exp/core-run.sh): one line per request,
#   "<epoch> POST <flow> <HTTP code> <subscription ID>" and "<epoch> DELETE <subscription ID> <HTTP code>".
# Decision log (Core/ctrl/decision_log.py): "# name=value" lines, the column line, then one row per flow and window. The
# log fills if it has at least <minimum rows> rows (the runner gives (timeline length - 2 s) x number of flows).
# v9_ctrl <controller ran to the end: yes|no> <decision log> <TI log> [minimum rows]   (call v4_influence after it)
v9_ctrl() {
  local open rows
  [[ $1 == yes ]] || { _vres V9 1 "controller stopped before the end"; return; }
  [[ -s $2 ]] || { _vres V9 1 "no decision log $2"; return; }
  [[ -r $3 ]] || { _vres V9 1 "no TI log $3"; return; }
  rows=$(grep -v '^#' "$2" | tail -n +2 | wc -l)
  ((rows >= ${4:-1})) || { _vres V9 1 "decision log: $rows rows, expected >= ${4:-1}"; return; }
  open=$(LC_ALL=C awk '$2 == "POST" && $4 == 201 { o[$5] = $3 } $2 == "DELETE" && $4 == 204 { delete o[$3] }
    END { for (i in o) printf "%s(%s) ", i, o[i] }' "$3")
  local posts dels per; posts=$(LC_ALL=C awk '$2 == "POST" && $4 == 201' "$3" | wc -l); dels=$(LC_ALL=C awk '$2 == "DELETE" && $4 == 204' "$3" | wc -l)
  # per flow: a DELETE line has the subscription ID only; its flow comes from the POST line of that ID
  per=$(LC_ALL=C awk '$2 == "POST" && $4 == 201 { f[$5] = $3; p[$3]++ } $2 == "DELETE" && $4 == 204 && ($3 in f) { d[f[$3]]++ }
    END { for (x in p) printf "%s%s %d/%d", (n++ ? ", " : ""), x, p[x], d[x] + 0 }' "$3")
  [[ -z $open ]]; _vres V9 $? "decision log $rows rows; TI subscriptions: $posts made, $dels deleted with 204${per:+ (made/deleted per flow: $per)}${open:+; not deleted: $open}"
}

# V14 (mode ctrl): the calibration window of the controller is clean (items a-f: Core/exp/lib/v14_cal.py; approved
# by Ali on 8 Dec, notes/phase5-stage5-core-ctrl.md section 8). Needs the line "core_ctrl: calibration ..." in
# ctrl.log, robot-irtt.json, probe-irtt.json and counters.csv of the run.
# v14_cal <run folder> <t0> <time of the first timeline step s> <N9 start delay ms>
v14_cal() {
  local out rc
  out=$(python3 -I -B "$(dirname "${BASH_SOURCE[0]}")/v14_cal.py" "$@" 2>&1); rc=$?
  _vres V14 $rc "$out"
}

# V10: radio fixed: 0 handovers, 0 RRC re-establishments (UE log lines of tools/scenario.sh:310-311), and the same
# serving DU at the start and at the end (expected DU of the UE).
# v10_radio <UE number> <UE log> <first line of the run> <DU at start> <DU at end> <expected DU>
v10_radio() {
  local h d
  h=$(tail -n +"$3" "$2" 2>/dev/null | grep -cF 'Processing reconfigurationWithSync')
  d=$(tail -n +"$3" "$2" 2>/dev/null | grep -cF 'Initiating RRC re-establishment')
  local ok=1
  [[ -r $2 ]] && ((h == 0 && d == 0)) && [[ $4 == "$6" && $5 == "$6" ]] && ok=0
  _vres V10 $ok "UE$1: handovers ${h:-?}, re-establishments ${d:-?}, DU start $4 end $5 (expected $6)"
}
# serving DU now: DUs on which CU UE ID <id> is in-sync (tools/scenario.sh serving()). In a fresh lab the CU UE
# IDs 1 and 2 are UE1 and UE2 (assumption of tools/scenario.sh). The DU clears the file when it stops: read it
# while the lab runs.  v_serving <CU UE ID> [f1-smoke folder, default results/f1-smoke]
v_serving() {
  local s="" du f1=${2:-$root/results/f1-smoke}
  for du in du1 du2; do
    grep -q "CU-UE-ID $1 in-sync" "$f1/$du/nrMAC_stats.log" 2>/dev/null && s+="$du,"
  done
  s=${s%,}; echo "${s:-none}"
}

# V11: subscriber data as expected (note section 2): for each lab UE exactly one flow rule (filter, precedence,
# S-NSSAI, DNN as in $SUBSCRIBERS) with its 5QI, no flow rule with precedence < 128 or another S-NSSAI, and the
# GPSI. The PCF reads the rules by UE, S-NSSAI and DNN (pcf smpolicy.go:176).  v11_subscriber
v11_subscriber() {
  local js out
  js=$(LC_ALL=C awk '{ printf "{supi:\"%s\",gpsi:\"%s\",filter:\"%s\",prec:%s,qi:%s},", $1, $2, $3, $4, $5 }' <<<"$SUBSCRIBERS" | sed 's/_/ /g')
  out=$(mongosh free5gc --quiet --eval '
    const want = ['"$js"'], snssai = "'"$SNSSAI"'", dnn = "'"$DNN"'"; let bad = [];
    for (const w of want) {
      const fr = db.policyData.ues.flowRule.find({ueId: w.supi}).toArray();
      if (fr.length != 1) bad.push(w.supi + ": " + fr.length + " flow rules");
      for (const r of fr) {
        if (r.precedence < 128 || r.snssai != snssai) bad.push(w.supi + ": rule " + r.filter + " precedence " + r.precedence + " snssai " + r.snssai);
        else if (r.filter != w.filter || r.precedence != w.prec || r.dnn != dnn) bad.push(w.supi + ": rule " + r.filter + " precedence " + r.precedence + " dnn " + r.dnn);
        else {
          const q = db.policyData.ues.qosFlow.findOne({ueId: w.supi, snssai: snssai, dnn: dnn, qosRef: r.qosRef});
          if (!q || q["5qi"] != w.qi) bad.push(w.supi + ": 5QI " + (q ? q["5qi"] : "none") + " (expected " + w.qi + ")");
        }
      }
      const id = db.getCollection("subscriptionData.identityData").findOne({ueId: w.supi});
      if (!id || id.gpsi != w.gpsi) bad.push(w.supi + ": GPSI " + (id ? id.gpsi : "none") + " (expected " + w.gpsi + ")");
    }
    print(bad.length ? bad.join("; ") : "ok");' 2>/dev/null)
  [[ -n $out ]] || { _vres V11 1 "MongoDB query failed"; return; }
  [[ $out == ok ]]; _vres V11 $? "subscriber data: $out"
}

# V12: N9 delay as planned (note section 4.1). Needs root (ip netns exec).
#   v12_n9 pre <delay ms>: netem with this delay on both ends (0: no netem on any end)
#   v12_n9 post <delay ms> [nouse]: the netem class sent packets on both ends (0: nothing to check, PASS; nouse:
#     no flow uses PSA-A, for example mode edge: no packet check)
#   v12_n9 gone: no netem on any end (after the exit trap)
v12_n9() {
  local phase=$1 d=${2:-0} e ns dev q txt="" ok=0 ends=$N9_ENDS
  [[ $phase == gone || $d == 0 && $phase == pre ]] && ends+=" ${N9_ENDS_B##* }"   # no delay of PSA-B may stay (joint timelines)
  for e in $ends; do
    IFS=: read -r ns dev _ <<<"$e"
    q=$(ip netns exec "$ns" tc -s qdisc show dev "$dev" 2>/dev/null)
    local line pk
    line=$(grep -m1 '^qdisc netem' <<<"$q")
    pk=$(LC_ALL=C awk '/^qdisc netem/ { f = 1; next } f && /Sent/ { for (i = 1; i <= NF; i++) if ($i == "pkt") print $(i - 1); exit }' <<<"$q")
    case $phase in
      pre)
        if ((d == 0)); then [[ -z $line ]] || ok=1; txt+="$ns/$dev: ${line:-no netem}; "
        else grep -qE "delay ${d}(\.0)?ms" <<<"$line" || ok=1; txt+="$ns/$dev: ${line:-no netem}; "; fi ;;
      post)
        if ((d != 0)) && [[ ${3:-} == nouse ]]; then txt+="$ns/$dev: ${pk:-0} pkt via netem (no flow on PSA-A: no check); "
        elif ((d != 0)); then ((${pk:-0} > 0)) || ok=1; txt+="$ns/$dev: ${pk:-0} pkt via netem; "
        else txt+="$ns/$dev: delay 0, no check; "; fi ;;
      gone) [[ -z $line ]] || ok=1; txt+="$ns/$dev: ${line:-no netem}; " ;;
      *) _vres V12 1 "unknown phase $phase"; return ;;
    esac
  done
  _vres V12 $ok "$phase (N9_DELAY_MS=$d): ${txt%; }"
}

# V13 (Stage 5 step 3): no exit fault stays after the run (lib/fault.sh: no "qdisc netem 50:" on the four N6 ends),
# and each fault step of the timeline worked (a failed step writes "V13 FAIL" in the runner).  v13_fault
v13_fault() {
  local x e ns dev left=""
  for x in a b; do
    for e in $(fault_ends "$x"); do
      IFS=: read -r ns dev <<<"$e"
      ip netns exec "$ns" tc qdisc show dev "$dev" 2>/dev/null | grep -q '^qdisc netem 50:' && left+="$ns/$dev "
    done
  done
  [[ -z $left ]]; _vres V13 $? "exit faults after the run: ${left:-none}"
}

# V15 (rate step, lib/rate.sh): each rate step worked (a failed step calls _vres V15 1 at the step), and no rate limit
# stays after the run.
v15_rate() {
  local x e ns dev left=""
  for x in a b; do
    for e in $(fault_ends "$x"); do
      IFS=: read -r ns dev <<<"$e"
      ip netns exec "$ns" tc qdisc show dev "$dev" 2>/dev/null | grep -q '^qdisc tbf 60:' && left+="$ns/$dev "
    done
  done
  [[ -z $left ]]; _vres V15 $? "rate limits after the run: ${left:-none}"
}
