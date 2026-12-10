"""Snapshot of the core controller (phase 5, Stage 5): what the policy sees in one window. A copy, made once per
window from state.py, act.py (pending moves) and decide/stability.py. The policy reads only the snapshot (and its own
rule memory); it does not read files, the clock or the NEF.

Common format (also for a later joint RAN + core controller; RAN equivalent: Controller/xapp/e2e_ctrl/decide/
snapshot.h, ue_snap_t with cell[]):
  Snapshot: t (s, epoch), layer ("core" | "ran"), entities (id -> Entity), points (id -> Point), ref (calibration
            values or None).
  Entity:   one thing that the controller can move.
            id        "rob", "cam" (core flow) | "ue<CU UE ID>" (RAN UE)
            kind      "flow" | "ue"
            owner     the UE that sends the entity ("ue1", "ue2"); for kind "ue" the UE itself
            serving   serving point: "a" | "b" (core exit PSA-A, PSA-B) | "du1" | "du2" (RAN)
            targets   the points the entity can use (tuple, serving point included)
            metrics   name -> value of this window; None = unknown (RAN: NAN or has_ flag false). Names carry the
                      unit (_ms, _pct, _mbps) or are counts.
            stability Stability: cause and time of the last move, blocked points, pending move (confirmation).
  Point:    one place that serves entities: a core exit or a RAN cell. id, layer, metrics (as Entity.metrics).
Time is in seconds (float, epoch); the RAN controller uses int64 µs (an adapter converts).

Metric names in the core controller:
  entity "rob": n, lost, ul_p50, ul_p90, ul_in, ul_min, dl_p50, dl_p90, dl_in, dl_min, seq_lo, seq_hi (robot replies
    read in this window: one-way delays in ms, in = share in % within the deadline), ul_min_w (UL minimum over the
    last min_ul_win_s), pkts_a, pkts_b (packets of the flow on PSA-A and PSA-B in this window, counters)
  entity "cam": pkts_a, pkts_b (packets at the DN), psa_a, psa_b (camera UL packets into PSA-A and PSA-B after the
    gtp5g decapsulation, counters cam_psa_a and cam_psa_b), and for each exit x over the last c2_win_s (rule C2):
    sent_w_x, got_w_x (packets into the PSA, at the DN), share_w_x (got / sent in %; None with fewer than c2_min_pkts
    sent, or without the PSA counters, or for a DL camera)
  point "a": probe statistics of this window (same names as the robot), win_n, win_ul_in, win_dl_in, win_ul_min,
    win_dl_min (probe over the last c4_probe_s)
  point "b": none yet
Stability of the camera also has block_len (block time of each exit after a C2 full mark), last_full_t (time of the
last full mark of each exit), trial_t (time of an open trial return to PSA-A), arrive_x and arrive_t (exit and time
of the last camera move that the NEF accepted, until its first full mark or until c2_trial_s without one).
"""
from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple

OWNER = {"rob": "ue2", "cam": "ue1"}   # Core/exp/lib/common.sh: robot from UE2, camera from UE1
EXITS = ("a", "b")


@dataclass
class Pending:
    action: str        # MOVE | RETURN
    since_t: float     # time of the request, s
    status: str        # wait | confirmed | failed (result of this window, act.py)


@dataclass
class Stability:
    cause: str = ""                     # rule of the open move ("" if the entity is on its default point)
    last_move_t: Optional[float] = None  # time of the last move that was accepted
    blocked_until: Dict[str, float] = field(default_factory=dict)   # point -> time until it is not a target
    pending: Optional[Pending] = None
    block_len: Dict[str, float] = field(default_factory=dict)       # point -> block time after a C2 full mark, s
    last_full_t: Dict[str, Optional[float]] = field(default_factory=dict)   # point -> time of the last full mark
    trial_t: Optional[float] = None     # time of an open trial return to PSA-A
    arrive_x: Optional[str] = None      # exit of an open arrival (last accepted move), see stability.py
    arrive_t: Optional[float] = None    # time of that move


@dataclass
class Entity:
    id: str
    kind: str
    owner: str
    serving: str
    targets: Tuple[str, ...]
    metrics: dict
    stability: Stability


@dataclass
class Point:
    id: str
    layer: str
    metrics: dict


@dataclass
class Snapshot:
    t: float
    layer: str
    entities: Dict[str, Entity]
    points: Dict[str, Point]
    ref: Optional[dict]


def build(t, cfg, stats, cnt, st, stab, pending):
    """t: window time; stats: "rob"/"prb" -> window statistics (inputs.IrttTail.read); cnt: counters of the window
    (inputs.Counters.read); st: state.State; stab: flow -> decide.stability.FlowStab; pending: flow -> Pending or
    None (act.py)."""
    half = cfg["window_s"] / 2   # window edge half a window back: read times vary a little
    flow_dir = {"rob": "ul", "cam": cfg["cam_dir"]}
    ents = {}
    for f in cfg["flows"]:
        m = {"pkts_a": cnt.get(f"{f}_{flow_dir[f]}_a"), "pkts_b": cnt.get(f"{f}_{flow_dir[f]}_b")}
        if f == "rob":
            m.update(stats["rob"])
            m["ul_min_w"] = st.hist["rob"].min_since(t - cfg["min_ul_win_s"] + half)[1]
        if f == "cam":
            m["psa_a"], m["psa_b"] = cnt.get("cam_psa_a"), cnt.get("cam_psa_b")
            for x in EXITS:
                sent, got = (st.cnt.pair_since(t - cfg["c2_win_s"] + half, f"cam_psa_{x}", f"cam_ul_{x}")
                             if flow_dir["cam"] == "ul" else (None, None))
                m[f"sent_w_{x}"], m[f"got_w_{x}"] = sent, got
                m[f"share_w_{x}"] = (100.0 * got / sent if sent is not None and sent >= cfg["c2_min_pkts"]
                                     else None)
        s = stab[f]
        ents[f] = Entity(id=f, kind="flow", owner=OWNER[f], serving=st.serving[f], targets=EXITS, metrics=m,
                         stability=Stability(cause=s.cause, last_move_t=s.last_move_t,
                                             blocked_until=dict(s.blocked_until), pending=pending.get(f),
                                             block_len=dict(s.block_len), last_full_t=dict(s.last_full_t),
                                             trial_t=s.trial_t, arrive_x=s.arrive_x, arrive_t=s.arrive_t))
    pa = dict(stats["prb"])
    pa["win_n"], pa["win_ul_in"], pa["win_dl_in"] = st.hist["prb"].share_since(t - cfg["c4_probe_s"] + half)
    _, pa["win_ul_min"], pa["win_dl_min"] = st.hist["prb"].min_since(t - cfg["c4_probe_s"] + half)
    points = {"a": Point("a", "core", pa), "b": Point("b", "core", {})}
    return Snapshot(t=t, layer="core", entities=ents, points=points, ref=st.ref.value)
