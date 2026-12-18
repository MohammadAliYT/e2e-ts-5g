#!/usr/bin/env bash
# Replay the new rt filter of tools/scenario.sh on saved runs: tend = t0 (from ping1.txt, as rt_recompute.py) + end.
# Usage: tools/analysis/rt_replay.sh [midnight]     Expected: the same valid runs as rt_recompute.py
cd "$(dirname "$0")/../../results/scenario" || exit 1
filt() { # $1 = tend, $2 = rt file  (same code as tools/scenario.sh)
  local tend=$1 tsod
  tsod=$(awk -v e="$tend" -v m="$(date -d "$(date -d "@${tend%.*}" +%F) 00:00" +%s)" 'BEGIN { printf "%.3f", e - m }')
  awk -v e="$tsod" '{ split($1, c, ":"); d = c[1] * 3600 + c[2] * 60 + c[3] - e
      if (d > 43200) d -= 86400; else if (d < -43200) d += 86400
      if (d <= 0) print $4 }' "$2" | sort -n | head -1
}
if [[ ${1:-} == midnight ]]; then
  mid=$(mktemp); trap 'rm -f "$mid"' EXIT
  printf '23:59:55.000 [hub] rt 0.990 x\n00:00:05.000 [hub] rt 0.950 x\n00:00:15.000 [hub] rt 0.900 x\n' > "$mid"
  te=$(date -d '2026-12-06 00:00:08' +%s).000   # end at 00:00:08: expect min 0.950 (0.900 is after the end)
  echo "midnight case: $(filt "$te" "$mid") (expect 0.950)"
  te=$(date -d '2026-12-05 23:59:58' +%s).000   # end before midnight: expect 0.990
  echo "before midnight: $(filt "$te" "$mid") (expect 0.990)"
  exit
fi
tail -n +2 summary.csv | while IFS=, read -r _ scen mode _ valid why rest; do
  dir=${rest##*,}
  [[ $dir == *-2026120[56]-* ]] || continue
  [[ $valid == yes || $why == '"rt '* ]] || { echo "$scen $mode $valid"; continue; }
  t0=$(python3 -I -c "
import re,sys
for l in open('$dir/ping1.txt', errors='ignore'):
    m = re.match(r'\[(\d+\.\d+)\].*icmp_seq=(\d+).*time=([\d.]+) ms', l)
    if m: print(float(m.group(1)) - (int(m.group(2)) - 1) * 0.2 - float(m.group(3)) / 1000 + 1.0); break")
  end=$(sed 's/#.*//' "$dir/$scen.txt" | awk '$2=="end"{print $1}')
  r=$(filt "$(awk -v a="$t0" -v t="$end" 'BEGIN{printf "%.3f", a+t}')" "$dir/rt.txt")
  awk -v r="$r" 'BEGIN { exit !(r != "" && r >= 0.98) }' && echo "$scen $mode yes" || echo "$scen $mode no"
done | sort | uniq -c | awk '$4=="yes"{v[$2" "$3]+=$1} {n[$2" "$3]+=$1} END{for(k in n) printf "%-18s runs %3d valid(new) %3d\n", k, n[k], v[k]}' | sort
