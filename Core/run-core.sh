#!/usr/bin/env bash
# Baseline free5GC core (start order follows upstream run.sh v4.3.0). Ctrl+C stops all.
#   CORE_MODE=single (default): one UPF in $UPF_NS, Core/config/smfcfg.yaml.
#   CORE_MODE=ulcl (phase 5): I-UPF in $UPF_NS, PSA-A and PSA-B in their own namespaces
#     (RAN/interfaces/netns.sh up with the same CORE_MODE), Core/config/smfcfg.ulcl.yaml.
#   UEROUTING=<file in Core/config> (ulcl only): default uerouting.ulcl.yaml (no UE group: B0 and core controller);
#     uerouting.static.yaml = static baseline. In single mode the SMF reads ./config/uerouting.yaml as before.
#   SMF_LEVEL=<level> (optional): SMF log level for this start (info for single tests such as H3, warn for batch
#     runs); the SMF config is copied to results/core/smfcfg.effective.yaml with this level. Unset: level of the file.
#   ulcl: the NRF runs with "oauth: false" (copy in results/core/nrfcfg.effective.yaml). The AF (core controller)
#     calls the NEF traffic influence API; with OAuth the NEF needs a token (nef_context.go:186-195), and the NRF
#     gives one only to a registered NF profile with a certificate (nrf access_token.go:98-170). The NFs take the
#     setting from the NRF ("OAuth2 setting receive from NRF", nef.log). Single mode keeps the stock "oauth: true".
# The mode is written to results/core/mode; tools/lab-up.sh compares it with its own CORE_MODE.
# Logs: each start moves <name>.log to <name>.log.prev (one old copy is kept). The NFs open the log with
# O_CREATE|O_APPEND (free5gc util logger.go:140-141), so without this the logs grow over all starts.
set -uo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
source "$root/RAN/interfaces/lab.env"
F5=$root/upstream/free5gc; CFG=$root/Core/config
LOG=$root/results/core; mkdir -p "$LOG"
mode=${CORE_MODE:-single}
case $mode in
  single) upfs=("$UPF_NS:upfcfg.yaml:upf"); smf_args=(-c "$CFG/smfcfg.yaml") ;;
  ulcl)   upfs=("$UPF_NS:upfcfg.iupf.yaml:upf" "$PSA_A_NS:upfcfg.psa-a.yaml:upf-psa-a" "$PSA_B_NS:upfcfg.psa-b.yaml:upf-psa-b")
          smf_args=(-c "$CFG/smfcfg.ulcl.yaml" -u "$CFG/${UEROUTING:-uerouting.ulcl.yaml}") ;;
  *) echo "unknown CORE_MODE: $mode (single, ulcl)"; exit 1 ;;
esac
if [[ -n ${SMF_LEVEL:-} ]]; then
  [[ $SMF_LEVEL =~ ^(trace|debug|info|warn|error|fatal|panic)$ ]] || { echo "unknown SMF_LEVEL: $SMF_LEVEL"; exit 1; }
  # the logger block is the last part of the SMF config: replace its "level:" line (smf pkg/service/init.go:166-178)
  sed -E "/^logger:/,\$ s/^(  level: )[a-z]+/\1$SMF_LEVEL/" "${smf_args[1]}" >"$LOG/smfcfg.effective.yaml"
  smf_args[1]=$LOG/smfcfg.effective.yaml
fi
nrf_cfg=$CFG/nrfcfg.yaml
if [[ $mode == ulcl ]]; then
  sed -E 's/^( +oauth: )true/\1false/' "$nrf_cfg" >"$LOG/nrfcfg.effective.yaml"
  grep -qE '^ +oauth: false' "$LOG/nrfcfg.effective.yaml" || { echo "nrfcfg: no oauth line to change"; exit 1; }
  nrf_cfg=$LOG/nrfcfg.effective.yaml
fi
# rotate: keep one old copy (rename only needs write access to $LOG, also for the root-owned UPF logs)
for f in "$LOG"/*.log; do [[ -e $f ]] && mv -f "$f" "$f.prev"; done
cd "$F5"          # NFs read cert/* relative to the free5gc folder
sudo -v
pids=()
stop() {
  echo "stopping core"
  kill -INT "${pids[@]}" 2>/dev/null
  sudo pkill -INT -f "$F5/bin/upf" 2>/dev/null
  sleep 2         # let the UPF remove upfgtp
  rm -f "$LOG/mode"
  wait; exit 0
}
trap stop INT TERM

# UPF(s): remove a stale gtp5g link from an earlier run, then start each in its namespace
for u in "${upfs[@]}"; do
  IFS=: read -r ns cfg log <<<"$u"
  ip netns list | grep -qw "$ns" || { echo "namespace $ns missing - run: sudo CORE_MODE=$mode RAN/interfaces/netns.sh up"; exit 1; }
  sudo ip netns exec "$ns" ip link del upfgtp 2>/dev/null
  sudo ip netns exec "$ns" "$F5/bin/upf" -c "$CFG/$cfg" -l "$LOG/$log.log" &
done
sleep 2
for u in "${upfs[@]}"; do
  IFS=: read -r ns cfg log <<<"$u"
  if ! sudo ip netns exec "$ns" ss -Hlnu | grep -q ':8805'; then
    echo "UPF in $ns failed to start - see $LOG/$log.log"; sudo pkill -INT -f "$F5/bin/upf"; exit 1
  fi
  echo "UPF up on PFCP 8805 in $ns ($cfg)"
done

mongosh free5gc --quiet --eval 'for (c of ["NfProfile","applicationData.influenceData.subsToNotify","applicationData.subsToNotify","policyData.subsToNotify","exposureData.subsToNotify"]) db.getCollection(c).drop()' >/dev/null
# ulcl: also drop traffic influence data. The NEF keeps its subscriptions in memory only, so after a restart an old
# entry cannot be deleted through the NEF, and the PCF applies it at the next PDU session (pcf smpolicy.go:471).
[[ $mode == ulcl ]] && mongosh free5gc --quiet --eval 'db.getCollection("applicationData.influenceData").drop()' >/dev/null

export GIN_MODE=release
for nf in nrf amf smf udr pcf udm nssf ausf chf nef; do
  if [[ $nf == smf ]]; then args=("${smf_args[@]}"); elif [[ $nf == nrf ]]; then args=(-c "$nrf_cfg")
  else args=(-c "$CFG/${nf}cfg.yaml"); fi
  "$F5/bin/$nf" "${args[@]}" -l "$LOG/$nf.log" &
  pids+=($!); echo "started $nf"; sleep 0.2
done
echo "$mode $([[ $mode == ulcl ]] && echo "${UEROUTING:-}")" >"$LOG/mode"   # same form as "want" in tools/lab-up.sh
echo "core up ($mode) - logs in $LOG - Ctrl+C to stop"
wait
