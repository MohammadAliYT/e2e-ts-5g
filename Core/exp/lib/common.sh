# Core experiment runner (phase 5, Stage 3): values that the runner, the checks and the measurements share.
# Design: notes/phase5-stage3-core-runner.md. Source this file; it sets variables and functions only.
# Needs: $root (repo folder) set before.

source "$root/RAN/interfaces/lab.env"

# Flows (note section 2). Robot: UE2, irtt to $DN_IP:2112 (tools/urllc.sh). Camera: UE1, iperf3 UDP to
# $DN_IP:5201 (DL, iperf3 -R) and 5202 (UL) (tools/traffic.sh).
FLOWS="rob cam"
flow_ue() { case $1 in rob) echo 2 ;; cam) echo 1 ;; esac; }
flow_ports() { case $1 in rob) echo 2112 ;; cam) echo 5201:5202 ;; esac; }

# Per-flow counter file (lib/measure.sh writes it, check V5 reads it): one row per second, cumulative packets
# of the E2E_CORE chain in the DN namespace. ul = into the DN (PREROUTING -i), dl = out of the DN
# (POSTROUTING -o); a = link v-dn-a (PSA-A), b = link v-dn-b (PSA-B).
# cam_psa_a, cam_psa_b: camera UL into PSA-A / PSA-B after the gtp5g decapsulation, before the qdisc of N6
# (chain E2E_CORE_PSA in the PSA namespace, FORWARD -i upfgtp): sent count of rule C2 without the radio.
COUNTER_HEADER="t rob_ul_a rob_ul_b rob_dl_a rob_dl_b cam_ul_a cam_ul_b cam_dl_a cam_dl_b cam_psa_a cam_psa_b"

# Expected exit at t = 0 (note section 4): exp_exit <mode> <flow> -> a | b
exp_exit() {
  case $1:$2 in
    b0:*) echo a ;;
    static:rob) echo b ;;
    static:cam) echo a ;;
    edge:*) echo b ;;
    ctrl:*) echo a ;;
    *) return 1 ;;
  esac
}
# Content of results/core/mode for each mode (Core/run-core.sh writes "$mode $UEROUTING")
mode_file_want() {
  case $1 in
    b0 | ctrl) echo "ulcl " ;;
    static) echo "ulcl uerouting.static.yaml" ;;
    edge) echo "ulcl uerouting.edge.yaml" ;;
    *) return 1 ;;
  esac
}

# N9 delay (note section 4.1): "<namespace>:<device>:<peer UPF address>" for each end of the I-UPF - PSA-A link.
# Device names: RAN/interfaces/netns.sh link_br() makes "v-<suffix>-core" (suffix upf, psaa).
N9_ENDS="$UPF_NS:v-upf-core:$PSA_A_CORE_IP $PSA_A_NS:v-psaa-core:$UPF_CORE_IP"
# The same for the I-UPF - PSA-B link (joint tests with a slow PSA-B, 14 Dec). The I-UPF end is the same device.
N9_ENDS_B="$UPF_NS:v-upf-core:$PSA_B_CORE_IP $PSA_B_NS:v-psab-core:$UPF_CORE_IP"

# Expected subscriber data (note section 2, check V11). One line per UE:
#   <SUPI> <GPSI> <flow filter> <precedence> <5QI>
SUBSCRIBERS="imsi-208930000000001 msisdn-0900000001 10.150.0.2/32_5201-5202 128 4
imsi-208930000000002 msisdn-0900000002 10.150.0.2/32_2112-2112 128 82"
SNSSAI=01010203
DNN=internet
# GPSI of the UE of a flow (line <UE number> of $SUBSCRIBERS)
flow_gpsi() { awk -v n="$(flow_ue "$1")" 'NR == n { print $2 }' <<<"$SUBSCRIBERS"; }
# 5QI of a flow (line <UE number> of $SUBSCRIBERS): input of the flow order of the controller (Core/ctrl/config.py)
flow_5qi() { awk -v n="$(flow_ue "$1")" 'NR == n { print $5 }' <<<"$SUBSCRIBERS"; }
# flow description of a flow for a TI request (AF -> NEF), in the form of tools/h3-ti-test.sh. Camera: hypothesis
# (note section 3): the PCF attach patch matches the port range as it matches the robot port; not tested yet.
flow_desc() {
  case $1 in
    rob) echo "permit out ip from $DN_IP/32 2112 to assigned" ;;
    cam) echo "permit out ip from $DN_IP/32 5201-5202 to assigned" ;;
  esac
}
