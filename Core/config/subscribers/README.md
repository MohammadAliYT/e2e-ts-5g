# Subscriber data of the lab core

`subscribers.json` is an export of the subscriber records in MongoDB (database `free5gc`), made on 18 Dec 2026. The lab needs it: the flow rules of UE1 and UE2, the 5QI 82 flow of UE2, the GPSIs for the NEF, and the keys.

Abbreviations: 5QI = 5G quality of service identifier, GPSI = generic public subscription identifier, NEF = network exposure function, OPc = operator code of a SIM, UDR = unified data repository, UE = user equipment.

| In the file (12 collections) | Not in the file |
|---|---|
| `policyData.ues.*` (5): filters, 5QIs, charging | `userData`, `tenantData`: accounts of the webconsole |
| `subscriptionData.identityData`: GPSI | `subscriptionData.contextData.*`: state of a running core |
| `subscriptionData.provisionedData.*` (3): slices, DNN | `applicationData.influenceData`: traffic influence requests, removed at each core start |
| `subscriptionData.authenticationData.*` (3): key, OPc, sequence number, last result | `_id` of each record: MongoDB makes a new one |

The key and the OPc are the same as in `UE/ue1.conf` and `UE/ue2.conf`. They are test values, not for a real network.

## Import on a new PC

Only into an empty database. The script stops if one of the collections has records, and it deletes nothing. Start it from the root of the repo:

```bash
cat > /tmp/import-subscribers.js <<'JS'
const o = EJSON.parse(require("fs").readFileSync("Core/config/subscribers/subscribers.json", "utf8"), {relaxed: false});
const full = Object.keys(o).filter(c => db.getCollection(c).countDocuments({}) > 0);
if (full.length) { print("STOP, not empty: " + full.join(", ")); quit(1); }
for (const c in o) { db.getCollection(c).insertMany(o[c]); print(c + " " + o[c].length); }
JS
mongosh free5gc --quiet /tmp/import-subscribers.js
```

Expected: 12 lines, 28 records in total. To try it first, use another database name in place of `free5gc`. A webconsole account is not in the file; the webconsole makes its default account at its first start.

Checked on 18 Dec 2026: the import into another database gives the same records as the lab database. Not checked: a lab start with the imported data (check V11 of `Core/exp/core-run.sh` tests the GPSIs and the flow rules).
