#!/usr/bin/env bash
# Refactor check of the core controller: replay (replay_ctrl.py) of the code of git revision <rev> and of the
# working copy of Core/ctrl on the same recorded runs; the decision logs and TI logs must be identical.
# Also compares the actions of the replay of the working copy with the live decision log of each run (fidelity of
# the replay, for information: the replay is not the lab).
# Each run is replayed in 5 variants (replay_ctrl.py): as recorded; REPLAY_NEF=fail; REPLAY_COUNTERS=none;
# E2E_POLICY=stay; the other delay rule (min <-> share). The variants reach the branches that the runs do not reach.
# ROWS=<flow ...> (for example ROWS=rob): compare only the rows of these flows, on the columns of the log of <rev>
# (a change that adds columns or rules for another flow; the TI logs are still compared in full).
# Usage: [ROWS=rob] Core/ctrl/test/refactor_check.sh <rev> <run folder>...     (no lab, no sudo)
# Output: "IDENTICAL" or "DIFFERENT" per run, and a sum line. Exit code 0 only if all runs are identical.
set -uo pipefail
export LC_ALL=C
root=$(cd "$(dirname "$0")/../../.." && pwd)
rev=${1:?usage: refactor_check.sh <rev> <run folder>...}; shift
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/old"
for f in $(git -C "$root" ls-tree -r --name-only "$rev" Core/ctrl/ | grep '\.py$' | grep -v '^Core/ctrl/test/'); do
  mkdir -p "$tmp/old/$(dirname "${f#Core/ctrl/}")"
  git -C "$root" show "$rev:$f" >"$tmp/old/${f#Core/ctrl/}"
done
same=0 diff=0 live_ok=0 live_bad=0 r=""
acts() { grep -v '^#' "$1" | python3 -I -c '
import csv, sys
r = csv.DictReader(sys.stdin)
for x in r:
    if x["action"] != "STAY": print(x["t"], x["flow"], x["rule"], x["action"], x["target"], x["result"])'; }
# rows_of <log of rev> <log>: the rows of the flows in $ROWS of <log>, on the columns of <log of rev>
rows_of() { python3 -I - "$1" "$2" <<'PY'
import csv, os, sys
cols = next(csv.reader(l for l in open(sys.argv[1]) if not l.startswith("#")))
keep = os.environ["ROWS"].split()
w = csv.writer(sys.stdout)
for x in csv.DictReader(l for l in open(sys.argv[2]) if not l.startswith("#")):
    if x["flow"] in keep:
        w.writerow([x.get(c, "<missing>") for c in cols])
PY
}
for run in "$@"; do
  n=$(basename "$run")
  other=$(grep -q '^# delay_rule=share' "$run/decisions.csv" && echo min || echo share)
  for v in rec nef counters stay rule; do
    case $v in
      rec) e=() ;; nef) e=(REPLAY_NEF=fail) ;; counters) e=(REPLAY_COUNTERS=none) ;;
      stay) e=(REPLAY_SET=E2E_POLICY=stay) ;; rule) e=(REPLAY_SET=E2E_DELAY_RULE=$other) ;;
    esac
    o="$tmp/$n-$v"
    env "${e[@]}" python3 -I -B "$root/Core/ctrl/test/replay_ctrl.py" "$tmp/old" "$run" "$o-old" >/dev/null 2>"$o-old.err" || { echo "$n $v: replay of $rev failed: $(tail -1 "$o-old.err")"; diff=$((diff+1)); continue; }
    env "${e[@]}" python3 -I -B "$root/Core/ctrl/test/replay_ctrl.py" "$root/Core/ctrl" "$run" "$o-new" >/dev/null 2>"$o-new.err" || { echo "$n $v: replay of the working copy failed: $(tail -1 "$o-new.err")"; diff=$((diff+1)); continue; }
    if [[ -n ${ROWS:-} ]]; then
      rows_of "$o-old/decisions.csv" "$o-old/decisions.csv" >"$o-old.rows"; rows_of "$o-old/decisions.csv" "$o-new/decisions.csv" >"$o-new.rows"
    else
      cp "$o-old/decisions.csv" "$o-old.rows"; cp "$o-new/decisions.csv" "$o-new.rows"
    fi
    if [[ -s $o-old.rows ]] && cmp -s "$o-old.rows" "$o-new.rows" && cmp -s "$o-old/ctrl-ti.log" "$o-new/ctrl-ti.log"; then
      same=$((same+1)); r="$r $v=same"
    else
      diff=$((diff+1)); r="$r $v=DIFFERENT"; diff "$o-old.rows" "$o-new.rows" | head -4
    fi
    acts_v=$(acts "$o-new/decisions.csv" | awk '{print $3"/"$4"/"$6}' | sort | uniq -c | awk '{printf "%s%s:%s", (NR>1?",":""), $2, $1}')
    r="$r($acts_v)"
  done
  if [[ "$(acts "$run/decisions.csv")" == "$(acts "$tmp/$n-rec-new/decisions.csv")" ]]; then l="same actions as live"; live_ok=$((live_ok+1))
  else l="actions differ from live"; live_bad=$((live_bad+1)); fi
  echo "$n:$r; $l"; r=""
done
echo "sum: $same identical, $diff different (run x variant); replay against live: $live_ok same actions, $live_bad different"
[[ $diff -eq 0 ]]
