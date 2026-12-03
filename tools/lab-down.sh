#!/usr/bin/env bash
# Stop in order: xApps, controller -> UE1, UE2 -> DU2 -> DU1 -> hub -> CU -> RIC  (core keeps running)
# tools/lab-down.sh all  -> also webconsole + core
set -uo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
F5=$root/upstream/free5gc
sudo -v || exit 1

# stop <label> <pattern> [oldest]
# oldest: send TERM only to the oldest matching process. Use it for a program started as
# "sudo ip netns exec ... <program>": the pattern also matches the sudo wrapper and, for OAI, the forked
# helper child (start_background_system(), common/utils/system.c). sudo relays the TERM it receives to the
# program (sudo manual, "Signal handling"), so a TERM to all matches gives the program two TERMs.
# The OAI UE starts its NAS deregistration on the first TERM and stops at once on the second one
# (trigger_deregistration(), executables/nr-uesoftmodem.c), so the deregistration is lost and the core
# keeps a stale PDU session. The helper child exits by itself when the main process ends (read_pipe(), system.c).
stop() {
  pgrep -f "$2" >/dev/null || { echo "  -     $1 (not running)"; return; }
  if [[ ${3:-} == oldest ]]; then sudo pkill -TERM -o -f "$2"; else sudo pkill -TERM -f "$2"; fi
  for i in {1..10}; do pgrep -f "$2" >/dev/null || { echo "  stop  $1"; return; }; sleep 1; done
  sudo pkill -KILL -f "$2"; sleep 1; echo "  kill  $1 (ignored TERM)"; }

stop xApps '[x]app_'
stop controller 'xApp/c/[e]2e_ctrl/e2e_ctrl' oldest   # e2e_ctrl stops on one SIGTERM (Controller/xapp/e2e_ctrl/main.c)
stop UE1 'nr-uesoftmodem.*UE/ue1\.' oldest           # one TERM: the UE sends its deregistration, then stops (about 5 s)
stop UE2 'nr-uesoftmodem.*UE/ue2\.' oldest
stop DU2 'nr-softmodem.*du2\.'
stop DU1 'nr-softmodem.*du1\.'
stop HUB 'rfsim-[h]ub'
stop CU  'nr-softmodem.*cu\.'
stop RIC '[n]earRT-RIC'
if [[ ${1:-} == all ]]; then
  stop webconsole 'bin/[w]ebconsole'
  stop core "$F5/[b]in/"
fi