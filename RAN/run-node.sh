#!/usr/bin/env bash
# Start the CU (central unit) or a DU (distributed unit) in the RAN namespace, in hub mode.
# Usage: RAN/run-node.sh <cu|du1|du2>
#   CU:  RAN/cu/cu.conf (includes neighbour.conf: both DUs on the same frequency).
#   DU:  RAN/du/<du>.conf, RFsim (RF simulator) client of tools/rfsim-hub, which runs in the
#        same namespace: DU1 -> port 4043, DU2 -> port 4044.
#   WITH_E2=1: append an e2_agent section to a copy of the config (runtime.conf).
# The old modes (normal, gate, gate-samefreq, gate-samefreq-ssb0) are in the git history.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
source "$root/RAN/interfaces/lab.env"

node="${1:?Pass cu, du1, or du2}"

case "$node" in
  cu)
    config=cu/cu.conf
    args=(
      '--gNBs.[0].local_s_address' "$F1_CU_IP"
      '--gNBs.[0].amf_ip_address.[0].ipv4' "$AMF_IP"
      '--gNBs.[0].NETWORK_INTERFACES.GNB_IPV4_ADDRESS_FOR_NG_AMF' "$CU_N2_N3_CIDR"
      '--gNBs.[0].NETWORK_INTERFACES.GNB_IPV4_ADDRESS_FOR_NGU' "$CU_N2_N3_CIDR"
      --telnetsrv --telnetsrv.shrmod ci --telnetsrv.listenaddr "$F1_CU_IP"
    )
    ;;
  du1|du2)
    config="du/$node.conf"
    ip=$F1_DU1_IP; hub_port=4043
    if [[ "$node" == du2 ]]; then ip=$F1_DU2_IP; hub_port=4044; fi
    args=(
      --rfsim
      -E
      # No thread pool: LDPC and other pool tasks run in the calling thread. OAI help text for --thread-pool
      # (executables/softmodem-common.h): "use N for no pool ... recommended with rfsim". Measured 3 Dec 2026
      # (2 UEs, DL load per UE): rt 0.98 at 10 + 10 Mbit/s with N, 0.73-0.75 with the default pool (8 threads).
      --thread-pool N
      '--MACRLCs.[0].local_n_address' "$ip"
      '--MACRLCs.[0].remote_n_address' "$F1_CU_IP"
      '--rfsimulator.[0].serveraddr' 127.0.0.1
      '--rfsimulator.[0].serverport' "$hub_port"
      --telnetsrv --telnetsrv.shrmod ci --telnetsrv.listenaddr "$ip"   # OAI CI commands (port 9090), e.g. ci force_reestab
    )
    ;;
  *) printf 'Unknown node: %s\n' "$node" >&2; exit 1 ;;
esac

# DU_EXTRA (DUs only): extra nr-softmodem options, e.g. DU_EXTRA='--MACRLCs.[0].ulsch_max_frame_inactivity 0'
if [[ $node == du* && -n ${DU_EXTRA:-} ]]; then
  read -r -a du_extra <<<"$DU_EXTRA"
  args+=("${du_extra[@]}")
  echo "DU extra options: $DU_EXTRA"
fi

work="$root/results/f1-smoke/$node"
mkdir -p "$work"
cd "$work"
config="$root/RAN/$config"

if [[ "${WITH_E2:-0}" == 1 ]]; then
  cp "$config" runtime.conf
  printf '\ne2_agent = { near_ric_ip_addr = "%s"; sm_dir = "/usr/local/lib/flexric/"; };\n' \
    "$E2_RIC_IP" >> runtime.conf
  config="$work/runtime.conf"
fi

# A3_MODE (CU only): ctrl (default) = neighbour.conf as it is (offset 15 dB, no automatic handover; the controller decides).
# 3GPP baselines, TR 36.839 handover parameter sets (the CU hands over on the UE's A3 report):
#   set1 = A3 offset 3 dB (offset = 6), time to trigger 480 ms (index 9): fewer ping-pongs
#   set5 = A3 offset -1 dB (offset = -2), time to trigger 40 ms (index 1): fewer handover failures
#   none = no A3 block: the CU builds no A3 report config (gnb_config.c: empty A3 list), so the UE sends no A3 reports
#   report = Set-5 A3 values + A3_report_only (oai-cu-a3-report-only.patch): the UE sends A3 reports, the CU does not
#            hand over, the controller decides. Fallback: no RIC subscription, or coverage emergency
#            (A3_FLOOR dBm, default -120; A3_MARGIN dB, default 8)
case ${A3_MODE:-ctrl} in
  set1) a3_off=6;  a3_ttt=9 ;;
  set5) a3_off=-2; a3_ttt=1 ;;
  report) a3_off=-2; a3_ttt=1 ;;
  none) a3_off=none ;;
  ctrl) a3_off="" ;;
  *)    echo "unknown A3_MODE: ${A3_MODE} (ctrl, set1, set5, report, none)" >&2; exit 1 ;;
esac
if [[ $node == cu && -n $a3_off ]]; then
  cp "$root/RAN/cu/"*.conf "$work/"
  if [[ $a3_off == none ]]; then
    sed -i '/^ *A3 *= *(/,/})/d' "$work/neighbour.conf"
    echo "A3 none: A3 block removed ($(grep -c 'A3 *= *(' "$work/neighbour.conf" || true) A3 blocks left)"
  else
    sed -i "/^ *A3 *= *(/,/})/{s/offset *= *[-0-9]*/offset = $a3_off/; s/time_to_trigger *= *[0-9]*/time_to_trigger = $a3_ttt/}" \
      "$work/neighbour.conf"
    if [[ $A3_MODE == report ]]; then
      sed -i "/^ *A3 *= *(/i\\  A3_report_only = 1;\\n  A3_report_only_rsrp_floor = ${A3_FLOOR:--120};\\n  A3_report_only_margin = ${A3_MARGIN:-8};" \
        "$work/neighbour.conf"
      echo "A3 report only: $(grep -E 'A3_report_only' "$work/neighbour.conf" | tr -s ' ' | tr '\n' ' ')"
    fi
    echo "A3 $A3_MODE: $(sed -n '/^ *A3 *= *(/,/})/p' "$work/neighbour.conf" | tr -s ' ' | tr '\n' ' ')"
  fi
  config="$work/$(basename "$config")"
fi

# CU_BIN (CU only): another nr-softmodem, made by tools/build-cu-variant.sh. Default: the binary of the lab.
# E2E_SRB_SN_LOG=1 (CU only): log lines of oai-cu-srb1-sn-log.patch. E2E_SRB1_REORDER_MS=100 (CU only): the CU waits
# at most 100 ms for a missing number on SRB1 (oai-cu-srb1-reorder-limit.patch); 0 = no limit. The binary of the lab does not read them.
bin=$root/upstream/oai/cmake_targets/ran_build/build/nr-softmodem
if [[ $node == cu && -n ${CU_BIN:-} ]]; then
  [[ -x $CU_BIN ]] || { echo "CU_BIN not found: $CU_BIN" >&2; exit 1; }
  bin=$CU_BIN; echo "CU binary: $CU_BIN"
fi
# DU_BIN (both DUs): the same for the DUs. E2E_HARQ_LOG=1: log lines of oai-du-harq-log.patch (pilot P7).
if [[ $node == du* && -n ${DU_BIN:-} ]]; then
  [[ -x $DU_BIN ]] || { echo "DU_BIN not found: $DU_BIN" >&2; exit 1; }
  bin=$DU_BIN; echo "DU binary: $DU_BIN"
fi

sudo ip netns exec "$RAN_NS" env E2E_SRB_SN_LOG="${E2E_SRB_SN_LOG:-0}" \
  E2E_SRB1_REORDER_MS="${E2E_SRB1_REORDER_MS:-0}" E2E_HARQ_LOG="${E2E_HARQ_LOG:-0}" \
  "$bin" \
  -O "$config" "${args[@]}" 2>&1 | tee "$node.log"