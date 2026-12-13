"""Join early, leave late (phase 6, Ali 13 Dec 2026; E2E_SHARE_DU=on): the margin of the coverage rule for each UE. Pure module.

Both DUs use the same channel. UEs on one DU do not disturb each other, because its scheduler separates them. UEs on two DUs
disturb each other when one of them is near the border. Measured on 13 Dec 2026 (ran.csv, one run each):
  joint-story 20:40   UE1 on DU1 came near DU2: UL SNR of UE2 on DU2 33 -> 8 dB, and the controller moved UE2 (wrong).
  joint-story 20:40   UE1 left DU2 at 4 dB: 76 % retransmissions of UE2 in the next second, and UE2 lost its link.
  t1-walk 19:51       UE2 left DU1 at 3 dB: 69 % retransmissions of UE1. UE2 joined UE1 on DU1: 0 %.
The controller of one UE cannot see this; it needs the DU of the other UE.
  join   the other UE is on the neighbour DU: the handover makes them share it     join_margin_db (both UEs)
  leave  the other UE is on the same DU, and UE1 wants to go                        leave_margin_db
  leave  the same, but UE2 wants to go                                              cov_margin_db as before: UE2 has the deadline
Start values: join 0 dB (UE2 still had 33 dB SNR at that point), leave 8 dB. Both UEs at 0 dB on two DUs: UE2 moves first
(order.py), then they share a DU and UE1 stays."""


def margins(snap, cfg):
    """dB for each UE of the radio snapshot that has another UE in it, else nothing (the normal margin)."""
    du = {u: e.serving for u, e in snap.entities.items()}
    out = {}
    for u in du:
        others = [d for v, d in du.items() if v != u]
        if others and du[u] not in others:
            out[u] = cfg["join_margin_db"]
        elif others and u == "ue1":
            out[u] = cfg["leave_margin_db"]
    return out
