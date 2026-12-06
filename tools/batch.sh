#!/usr/bin/env bash
# Batch of scenario runs: runs tools/scenario.sh once per line of a plan file, one after the other.
# A scenario that fails or stops (for example "core not running") does not stop the batch: the next line runs.
# Plan file lines: <scenario> <runs> <max retry> <modes...>   ("#" starts a comment), for example:
#   s5 5 2 decide-base set1 set5 none
# Usage (background, survives a closed terminal or SSH drop):
#   cd ~/e2e-ts-5g && sudo -v && (sudo setsid nohup tools/batch.sh <plan file> > ~/batch-<name>.log 2>&1 < /dev/null &)
# Progress: grep -a "^\[batch\]\|   valid" ~/batch-<name>.log   (one line per run; the end: "[batch] done")
# Stop: sudo pkill -f tools/batch.sh; then sudo pkill -f tools/scenario.sh (its exit trap stops the controller);
#   then tools/lab-down.sh
set -u
root=$(cd "$(dirname "$0")/.." && pwd)
plan=${1:?usage: tools/batch.sh <plan file>}
[[ $EUID -eq 0 ]] || { echo "start the script with sudo (see usage)"; exit 1; }
[[ -f $plan ]] || { echo "no plan file: $plan"; exit 1; }
cd "$root" || exit 1

n=$(sed 's/#.*//' "$plan" | awk 'NF >= 4' | wc -l)
i=0
echo "[batch] $(date '+%F %T') start: $n lines from $plan"
while read -r scen runs retry modes; do
  i=$((i + 1))
  echo "[batch] $(date '+%T') line $i of $n: $scen, RUNS=$runs MAX_RETRY=$retry MODES=\"$modes\""
  MODES="$modes" RUNS="$runs" MAX_RETRY="$retry" "$root/tools/scenario.sh" "$scen" </dev/null
  rc=$? # save it here: the $(date) in the next line would reset $?
  echo "[batch] $(date '+%T') line $i of $n: $scen ended (exit $rc)"
done < <(sed 's/#.*//' "$plan" | awk 'NF >= 4')
"$root/tools/lab-down.sh" >/dev/null 2>&1
echo "[batch] $(date '+%F %T') done"
