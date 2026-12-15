#!/usr/bin/env bash
# Batch of the ML timelines (ML/timelines/ml-r*.txt, made by gen.py) in the joint runner, with the raw radio log on.
# It copies each timeline to Joint/exp/scenarios/ (the runner reads a timeline only from there, Joint/exp/joint-run.sh:44),
# then starts Joint/exp/batch.sh. It changes no file of Joint/ except these copies.
#   Pilot (2 timelines, about 16 min):
#   sudo -v && (sudo setsid nohup env END_BY="<date> <time>" ML_TESTS="ml-r01 ml-r02" ML/timelines/batch.sh > /tmp/ml-batch.log 2>&1 < /dev/null &)
#   Night (30 timelines x 2 modes, about 4 h + repeats of invalid runs):
#   sudo -v && (sudo setsid nohup env END_BY="2026-12-16 08:00" ML/timelines/batch.sh > /tmp/ml-batch.log 2>&1 < /dev/null &)
#   The batch is done when the last line of /tmp/ml-batch.log is "== batch done". Stop: sudo kill -TERM <PID of the line "batch PID">.
# Settings (environment variables):
#   END_BY     date and time (required, Joint/exp/batch.sh: no new run later than 10 minutes before it)
#   ML_TESTS   timelines (default: all ml-r*.txt in this folder, in name order)
#   MODES      modes (default: none joint-new)
#   ROUNDS     rounds (default 1: one valid run of each timeline and mode)
#   RAW_LOG    1 (default) = mac_raw.csv and rlc_raw.csv in each run (A/B test of 15 Dec: no effect on rt)
# The other settings of Joint/exp/joint-run.sh (for example RATE_B_MBIT) pass through. gen.py checks the files with RATE_B_MBIT 6.
set -uo pipefail
ml=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$ml/../.." && pwd)
scen=$root/Joint/exp/scenarios
[[ $EUID -eq 0 ]] || { echo "run with sudo (usage: header of the script)"; exit 1; }
tests=${ML_TESTS:-$(cd "$ml" && ls ml-r*.txt 2>/dev/null | sed 's/\.txt$//' | paste -sd ' ')}
[[ -n $tests ]] || { echo "no timelines in $ml (make them: python3 ML/timelines/gen.py)"; exit 1; }
for t in $tests; do
  src=$ml/$t.txt dst=$scen/$t.txt
  [[ $t == ml-* && -s $src ]] || { echo "no ML timeline: $src"; exit 1; }
  python3 -I -B "$root/Joint/exp/timeline.py" "$src" "${RATE_B_MBIT:-6}" >/dev/null || exit 1
  if [[ -e $dst ]] && ! cmp -s "$src" "$dst"; then echo "another file with this name: $dst (remove it first)"; exit 1; fi
  cp "$src" "$dst" && chown "${SUDO_UID:-0}:${SUDO_GID:-0}" "$dst" || exit 1
done
echo "copied to $scen: $tests"
export RAW_LOG=${RAW_LOG:-1}
exec env TESTS="$tests" MODES="${MODES:-none joint-new}" ROUNDS="${ROUNDS:-1}" "$root/Joint/exp/batch.sh"
