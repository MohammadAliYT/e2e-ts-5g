#!/usr/bin/env bash
# CPU per component, one line per ~2 s, while a test runs (W4).
# Values are the summed %CPU of all matching processes (100 = one full core).
# Usage: tools/cpu-log.sh <out.csv>   (stop with kill; cap-test.sh does this)
out=${1:?usage: cpu-log.sh <out.csv>}
echo "t,softmodem,ctrl,iperf3,irtt,hub,core" > "$out"
while :; do
  COLUMNS=200 top -b -n 2 -d 1 | awk -v t="$(date +%s)" '
    /^ *PID/ { n++; next }
    n == 2 && $1 ~ /^[0-9]+$/ {
      cmd = $12; c = $9
      if (cmd ~ /nr-softmodem/)                                  s["softmodem"] += c
      else if (cmd ~ /e2e_ctrl/)                                 s["ctrl"] += c
      else if (cmd ~ /iperf3/)                                   s["iperf3"] += c
      else if (cmd ~ /irtt/)                                     s["irtt"] += c
      else if (cmd ~ /hub/)                                      s["hub"] += c
      else if (cmd ~ /amf|smf|upf|pcf|udm|udr|nrf|ausf|nssf|chf|webui/) s["core"] += c
    }
    END { printf "%s,%.1f,%.1f,%.1f,%.1f,%.1f,%.1f\n", t, s["softmodem"], s["ctrl"], s["iperf3"], s["irtt"], s["hub"], s["core"] }
  ' >> "$out"
done
