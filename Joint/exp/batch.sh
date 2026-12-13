#!/usr/bin/env bash
# Batch of joint runs, for example over night: several timelines and modes in rounds, until an end time.
# Each round has one valid run of each timeline and mode (joint-run.sh, RUNS=1), so a batch that stops early still has
# about the same number of runs for each mode. No new run starts later than 10 minutes before END_BY. At the end: lab and
# core down (tools/lab-down.sh all).
#   sudo -v && (sudo setsid nohup env END_BY="2026-12-14 08:45" Joint/exp/batch.sh > /tmp/joint-batch.log 2>&1 < /dev/null &)
#   The batch is done when the last line of /tmp/joint-batch.log is "== batch done". Stop: sudo kill -TERM <PID of line 1>.
# Settings (environment variables):
#   END_BY   date and time (required)
#   TESTS    timelines (default: tests 1 to 5)
#   MODES    modes (default: none ran core both joint joint-new)
#   ROUNDS   largest number of rounds (default 5)
# Results: one row per run in results/joint/summary.csv, one folder per run. About 4 to 5 minutes per run.
# Do not change the code of the controllers or of Joint/ while a batch runs: each run starts the files of that moment.
set -uo pipefail
exp=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$exp/../.." && pwd)
[[ $EUID -eq 0 ]] || { echo "run with sudo (usage: header of the script)"; exit 1; }
last=$(date -d "${END_BY:?END_BY=\"<date> <time>\"}" +%s) || exit 1
last=$((last - 600))
((last > $(date +%s))) || { echo "END_BY is less than 10 minutes from now"; exit 1; }
TESTS=${TESTS:-t1-walk t2-uplink-breaks t3-psa-slow t4-psa-full radio-then-core}
MODES=${MODES:-none ran core both joint joint-new}
ROUNDS=${ROUNDS:-5}
for t in $TESTS; do [[ -s $exp/scenarios/$t.txt ]] || { echo "no timeline: $t"; exit 1; }; done
echo "batch PID $$, start $(date '+%F %T'), last start before $(date -d "@$last" '+%F %T')"
echo "tests: $TESTS | modes: $MODES | rounds: $ROUNDS"

CHILD=""
on_stop() { trap - INT TERM; echo "== batch stopped"; [[ -n $CHILD ]] && { kill -TERM "$CHILD" 2>/dev/null; wait "$CHILD" 2>/dev/null; }
  "$root/tools/lab-down.sh" all; exit 130; }
trap on_stop INT TERM
n=0 bad=0
for ((r = 1; r <= ROUNDS; r++)); do
  for t in $TESTS; do
    for m in $MODES; do
      (($(date +%s) < last)) || { echo "== time limit in round $r"; break 3; }
      echo "== round $r, $t, $m, $(date +%T)"
      MODES=$m RUNS=1 "$exp/joint-run.sh" "$t" & CHILD=$!
      wait "$CHILD" || bad=$((bad + 1)); CHILD=""
      n=$((n + 1))
    done
  done
done
echo "$n tests started, $bad ended with an error code, $(date '+%F %T')"
"$root/tools/lab-down.sh" all
echo "== batch done"
