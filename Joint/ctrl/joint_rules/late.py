"""Early handover of UE2 in the joint controller (phase 6, Ali 13 Dec 2026; E2E_EARLY_HO=on). Pure module.

The degradation rule (radio.py) looks at the radio only: UL SNR below 10 dB. UE2 misses its 10 ms deadline already at 13 dB
(runs of 13 Dec: 41 to 68 % of its UL packets on time for 20 s before the handover, 90 to 100 % after it). This rule uses what
only the joint controller has. Handover of UE2 if all of this is true in early_windows windows in a row:
  1. fewer than early_share_pct of its UL packets were within the deadline over early_win_s: the service is bad;
  2. the last echoes of its PSA are fast: the core path is not the cause;
  3. the UL SNR median is below early_snr_db: the radio is weak, so it is the probable cause;
  4. the neighbour is at most deg_max_gap_db weaker, in a report that is not old, and not blocked (as degradation).
The left DU is then blocked as a target, as after a degradation move (E2E_NOISE_BLOCK=on: left_du.py). The degradation rule stays as a backup.
No echo data, no reference, no packets: no early handover.
Start values from the runs of test 5 only: early_share_pct 80, early_snr_db 13.
Limit: a queue on N6 behind the PSA is not in the echo. If PSA-A is full and the SNR is below the limit, the rule can ask for
a handover although the queue is the larger problem."""
import echo

from .radio import _gap, _move, _stay


class LateMem:
    def __init__(self):
        self.n, self.serving = 0, None


def run(snap, ran, mem, radio_mem, cfg):
    """snap: core snapshot; ran: radio Entity of UE2; mem: LateMem; radio_mem: RadioMem of UE2 (block of the left DU).
    Returns a decision in the format of radio.rules, or None if the condition is not met."""
    m, rob = ran.metrics, snap.entities["rob"]
    share, snr, nb = rob.metrics.get("ul_share_w"), m["ul_snr"], m["nb_du"]
    if ran.serving != mem.serving:
        mem.serving, mem.n = ran.serving, 0
    if (snap.ref is None or share is None or snr is None or share >= cfg["early_share_pct"] or snr >= cfg["early_snr_db"]
            or echo.fast(snap.points[rob.serving].metrics, cfg) is not True):
        mem.n = 0
        return None
    mem.n += 1
    txt = f"UE2 late: {share:.0f} % of UL in {cfg['early_win_s']:g} s, UL SNR {snr:.1f} dB, echo fast"
    if mem.n < cfg["early_windows"]:
        return _stay("late", f"{txt} ({mem.n} of {cfg['early_windows']} windows)", True)
    if nb is None or m["nb_age_s"] is None:
        return _stay("late", f"{txt} but no neighbour reported")
    if m["nb_age_s"] > cfg["cov_max_age_s"]:
        return _stay("late", f"{txt} but last report too old ({m['nb_age_s']:.1f} s)")
    if -_gap(m) > cfg["deg_max_gap_db"]:
        return _stay("late", f"{txt} but {nb.upper()} {_gap(m):+d} dB (limit -{cfg['deg_max_gap_db']:g})")
    left = radio_mem.block_left(nb, snap.t)
    if left > 0:
        return _stay("late", f"{txt} but {nb.upper()} degraded ({radio_mem.block_txt(left, snap.t)})")
    radio_mem.set_block(ran.serving, snap.t, _gap(m), cfg)
    return _move("late", nb, f"{txt} in {mem.n} windows; {nb.upper()} {_gap(m):+d} dB")
