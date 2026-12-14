#!/usr/bin/env bash
# Pilot P5: why does the CU sometimes never complete a handover (mark J6, 3 of 198 handovers)?
# Hypothesis: the CU drops a late message of the old DU (upstream/oai/openair2/F1AP/f1ap_cu_rrc_message_transfer.c, "unexpected DU
# UE ID"). At a handover it restarts the numbers of SRB2 but not of SRB1 (openair2/RRC/NR/rrc_gNB_mobility.c, nr_rrc_f1_ho_acknowledge),
# and SRB1 waits for a missing number without a time limit (openair2/LAYER2/nr_pdcp/nr_pdcp_oai_api.c, add_srb). So it keeps all later
# messages, also "handover complete".
# First build the CU with the log lines (no sudo): tools/build-cu-variant.sh oai-cu-srb1-sn-log.patch srblog
#   sudo -v && (sudo setsid nohup Joint/pilots/p5-late-report.sh > /tmp/p5.log 2>&1 < /dev/null &)
#   Done when the last line of /tmp/p5.log starts with "== PASS", "== FAIL" or "== INVALID" (the lab is then down). 4 to 20 min.
# UE2 is 3 dB weaker at DU1 (after the start) and sends its normal traffic; UE1 only stays connected. p5_late.py asks for a handover of UE2 when
# its next report is expected at the moment of the command, until the CU drops a message. Only the CU has the other binary.
# Result of 14 Dec 11:08: confirmed (handover 3: numbers 434 and 435 dropped, 105 later messages kept).
# First fix (the CU accepts late messages of the old DU), 14 Dec 11:41: not enough. 2 handovers with a late message were complete, but
#   in handover 5 the reports, 2 ms before UE2 changed the cell, never reached the CU, and the CU waited for them all the same.
# FIX=1: test of the second fix, a time limit for a missing number (oai-cu-srb1-reorder-limit.patch, E2E_SRB1_REORDER_MS=100). Build:
#     tools/build-cu-variant.sh oai-cu-srb1-sn-log.patch oai-cu-srb1-reorder-limit.patch srb1limit
#   sudo -v && (sudo setsid nohup env FIX=1 Joint/pilots/p5-late-report.sh > /tmp/p5fix.log 2>&1 < /dev/null &)
#   PASS: LOST handovers with a dropped or lost message (default 5), and each handover of UE2 is complete and no message waits.
#   Probably 15 to 25 min, at most 50 min. A handover that is not complete ends the test.
# Without FIX - PASS: confirmed. FAIL: not confirmed, or no late message in MAX_S; the line P5 gives the reason. rt is only information here.
set -uo pipefail
source "$(dirname "$0")/lib.sh"
FIX=${FIX:-0}
if [[ $FIX == 1 ]]; then v=srb1limit mark='e2e-ts srb1-limit' what=eval-fix MAX_S=${MAX_S:-2700} LOST=${LOST:-5}
else v=srblog mark='e2e-ts srb1-sn' what=eval MAX_S=${MAX_S:-900} LOST=1; fi
export CU_BIN=${CU_BIN:-$root/build/cu-variant/$v/nr-softmodem-$v} E2E_SRB_SN_LOG=1 E2E_SRB1_REORDER_MS=$((FIX * 100)) A3_MARGIN=60
unset E2E_DECIDE
[[ -x $CU_BIN ]] && grep -q "$mark" "$CU_BIN" || { echo "no CU with the log lines: $CU_BIN (build: header of the script)"; exit 1; }

pilot_init "p5-late-report$([[ $FIX == 1 ]] && echo -fix)"
echo "CU_BIN=$CU_BIN sha256 $(sha256sum <"$CU_BIN" | cut -c1-16) MAX_S=$MAX_S FIX=$FIX LOST=$LOST" >>"$run/settings.txt"
# Start with 5 dB as the tests of Joint/exp: with 3 dB UE2 did not find its cell (run of 14 Dec 11:03, both DUs send their sync
# signal at the same time). Connected, 3 dB is fine: hub-ho-test.sh HO_GAP=3 HO_DWELL=10, 4 of 4 (notes/ue-ssb-cancel-design.md).
pilot_lab b0 report 'loss ue1 du2 10;loss ue2 du1 5'
xapp_start
hub loss ue2 du1 3
grep -q 'e2e-ts srb1-sn' "$root/results/lab/cu.out" || stop_here "the CU writes no numbers (CU_BIN or E2E_SRB_SN_LOG did not reach it)"
[[ $FIX == 0 ]] || [[ $(grep -c "$mark" "$root/results/lab/cu.out") -ge 2 ]] || stop_here "the CU has no time limit for SRB1 (E2E_SRB1_REORDER_MS did not reach it)"
timeline_start
m_robot "$((MAX_S + 60))" "$run/robot-irtt.txt"
sleep 5
python3 -I -B "$root/Joint/pilots/p5_late.py" drive "$(ue_log 2)" "$root/results/lab/cu.out" "$root/results/f1-smoke" \
  /tmp/e2e_ctrl.cmd "$run/tries.csv" "$MAX_S" "$LOST" || stop_here "p5_late.py stopped"
echo "end: UE1 on $(v_serving 1), UE2 on $(v_serving 2)" >>"$run/settings.txt"
tail -n +"$((H0 + 1))" "$hub_out" | grep '\[hub\] rt' >"$run/rt.txt"
stop_pid "$XAPP_PID"; XAPP_PID=""
m_stop_all
echo "rt min $(awk '{ print $4 }' "$run/rt.txt" | sort -n | head -1)" | tee -a "$run/settings.txt"
python3 -I -B "$root/Joint/pilots/p5_late.py" "$what" "$root/results/lab/cu.out" "$LOST" >>"$VALID_LOG" 2>&1
grep -q '^P5 ' "$VALID_LOG" || echo "P5 FAIL evaluation stopped" >>"$VALID_LOG"
pilot_verdict
