"""Actuation of the core controller (phase 5, Stage 5): Nnef_TrafficInfluence requests to the NEF (TS 29.522), and
the confirmation of each move. Equivalent of Controller/xapp/e2e_ctrl/act/ (RAN controller).

Confirmation: after an accepted MOVE or RETURN, the counters must show at least 80 % of the packets of the flow on
the new exit within confirm_s, else the move failed (check_pending: status wait, confirmed or failed).

Design: notes/adr/ADR-001-core-only-controller.md, section 2.3 (AF in the trusted domain, UDR path with the GPSI
of one UE, DNAI "edge" = PSA-B). Same request body as Core/exp/core-run.sh ti_post (tested on 8 Dec,
results/core-exp/ti-rob-b0-20261208-114310 and ti-cam-b0-20261208-121917).

TI log: one line per request, the form of Core/exp/core-run.sh and check V9 (Core/exp/lib/valid.sh):
    "<epoch> POST <flow> <HTTP code> <subscription ID>"   and   "<epoch> DELETE <subscription ID> <HTTP code>"
The NEF keeps its subscriptions in memory only (Core/run-core.sh:73-74), so the controller deletes each open
subscription when it stops.
"""
import json
import time

from snapshot import Pending
import urllib.error
import urllib.request


class Nef:
    def __init__(self, url, ti_log, flows):
        """url: subscription collection of the AF; flows: flow -> dict(gpsi, desc, dnn, sst, sd)."""
        self.url = url.rstrip("/")
        self.ti_log = ti_log
        self.flows = flows
        self.sub = {}   # flow -> subscription ID (open subscriptions)
        self.pending = {}   # flow -> (action, time) until the counters confirm the new exit

    def move(self, flow, t):
        """MOVE to PSA-B at window time t. True if the NEF accepted; then the move waits for its confirmation."""
        ok = self.post(flow)
        if ok:
            self.pending[flow] = ("MOVE", t)
        return ok

    def ret(self, flow, t):
        """RETURN to PSA-A at window time t (DELETE of the TI subscription)."""
        ok = self.delete(flow)
        if ok:
            self.pending[flow] = ("RETURN", t)
        return ok

    def check_pending(self, flow, a, b, t, confirm_s):
        """Confirmation of the pending move of the flow with its packets on PSA-A (a) and PSA-B (b) in this window.
        Returns None (no pending move) or a Pending with status confirmed, wait or failed. A confirmed or failed
        move is no longer pending."""
        if flow not in self.pending:
            return None
        act, t_act = self.pending[flow]
        want, other = (b, a) if act == "MOVE" else (a, b)
        if want is not None and other is not None and want + other > 0 and want >= 0.8 * (want + other):
            del self.pending[flow]
            return Pending(act, t_act, "confirmed")
        if t - t_act <= confirm_s:
            return Pending(act, t_act, "wait")
        del self.pending[flow]
        return Pending(act, t_act, "failed")

    def _log(self, line):
        with open(self.ti_log, "a", encoding="ascii") as f:
            f.write(line + "\n")

    def post(self, flow):
        """TI request: move the flow to PSA-B. Returns True if the NEF answered 201 with a Location header."""
        p = self.flows[flow]
        body = {"afServiceId": "core-ctrl-" + flow, "dnn": p["dnn"], "snssai": {"sst": p["sst"], "sd": p["sd"]},
                "gpsi": p["gpsi"], "notificationDestination": "http://127.0.0.1:9099/ti-notify",
                "trafficFilters": [{"flowId": 1, "flowDescriptions": [p["desc"]]}],
                "trafficRoutes": [{"dnai": "edge"}]}
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        t, code, sid = time.time(), 0, ""
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                code = r.status
                sid = (r.headers.get("Location") or "").rstrip("/").rsplit("/", 1)[-1]
        except urllib.error.HTTPError as e:
            code = e.code
        except (urllib.error.URLError, OSError):
            code = 0
        self._log(f"{t:.3f} POST {flow} {code} {sid}")
        if code == 201 and sid:
            self.sub[flow] = sid
            return True
        return False

    def delete(self, flow):
        """DELETE of the subscription of the flow: back to PSA-A. Returns True on 204."""
        sid = self.sub.get(flow)
        if not sid:
            return False
        req = urllib.request.Request(f"{self.url}/{sid}", method="DELETE")
        t, code = time.time(), 0
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                code = r.status
        except urllib.error.HTTPError as e:
            code = e.code
        except (urllib.error.URLError, OSError):
            code = 0
        self._log(f"{t:.3f} DELETE {sid} {code}")
        if code == 204:
            del self.sub[flow]
            return True
        return False

    def delete_all(self):
        for f in list(self.sub):
            self.delete(f)
