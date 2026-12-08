#!/usr/bin/env bash
# Sets the GPSI (MSISDN form, "msisdn-<digits>") of each lab UE in subscriptionData.identityData (MongoDB), from
# lib/common.sh SUBSCRIBERS. The NEF GPSI path (free5gc-nef-ti-gpsi.patch) asks the UDM for the SUPI of a GPSI, and the
# UDR finds it in this collection (udr query_identity_data_by_supi_or_gpsi_document.go:23-48). The webconsole writes
# "msisdn-" with no digits when no MSISDN is given. GPSI form: util v1.4.0 validator/gpsi.go:10.
# Usage: Core/exp/setup-gpsi.sh        (no sudo; changes only the gpsi field; check V11 tests the result)
set -uo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
source "$root/Core/exp/lib/common.sh"
while read -r supi gpsi _; do
  [[ $gpsi =~ ^msisdn-[0-9]{5,15}$ ]] || { echo "$supi: GPSI '$gpsi' has not the form msisdn-<5 to 15 digits>"; exit 1; }
  mongosh free5gc --quiet --eval '
    const r = db.getCollection("subscriptionData.identityData").updateOne({ueId: "'"$supi"'"}, {$set: {gpsi: "'"$gpsi"'"}});
    print("'"$supi"' -> '"$gpsi"': matched " + r.matchedCount + ", changed " + r.modifiedCount);' || exit 1
done <<<"$SUBSCRIBERS"
