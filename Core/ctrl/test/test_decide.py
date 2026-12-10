#!/usr/bin/env python3
"""Unit tests of the decide step for two flows (notes/phase5-stage5-two-flow.md sections 3, 4, 6): rule C2 and the
trial return of the camera, the order of the flows and of the moves. Synthetic snapshots; no lab, no files.
Usage: python3 -I -B Core/ctrl/test/test_decide.py
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import decide                                                     # noqa: E402
from snapshot import Entity, Pending, Point, Snapshot, Stability  # noqa: E402

CFG = {"policy": "rules", "delay_rule": "min", "flows": ("rob", "cam"), "rank": ("rob", "cam"), "window_s": 1.0,
       "c1_low_pct": 50, "c1_windows": 3, "c4_high_pct": 70, "c4_probe_s": 5, "c4_dwell_s": 10, "hold_s": 10,
       "confirm_s": 3, "fail_block_s": 30, "probe_interval_s": 0.02, "c3_min_pct": 50, "c3_windows": 2,
       "rob_interval_s": 0.01, "min_dl_ms": 1, "min_ul_ms": 3, "min_ul_win_s": 5, "c2_win_s": 3, "c2_min_pct": 95,
       "c2_windows": 2, "c2_min_pkts": 100, "c2_block_s": 60, "c2_block_max_s": 480, "c2_trial_s": 10}
REF = {"rob_ul": 1.5, "rob_dl": 1.8, "prb_ul": 1.6, "prb_dl": 1.9}
T = 1000.0


def rob_metrics(slow=False):
    """Robot window: 100 replies; slow = DL minimum 10 ms above the reference (C1 flag)."""
    d = 12.0 if slow else 2.0
    return {"n": 100, "lost": 0, "ul_p50": 5.0, "ul_p90": 8.0, "ul_in": 95.0, "ul_min": 2.0, "dl_p50": d,
            "dl_p90": d, "dl_in": 0.0 if slow else 99.0, "dl_min": d, "ul_min_w": 2.0, "pkts_a": 100, "pkts_b": 0}


def cam_metrics(share_a=None, share_b=None):
    m = {"pkts_a": 400, "pkts_b": 0, "psa_a": 400, "psa_b": 0}
    for x, v in (("a", share_a), ("b", share_b)):
        m[f"sent_w_{x}"] = None if v is None else 1200
        m[f"got_w_{x}"] = None if v is None else round(12 * v)
        m[f"share_w_{x}"] = v
    return m


def stab(**kw):
    s = decide.FlowStab(CFG)
    for k, v in kw.items():
        if k in ("blocked_until", "block_len", "last_full_t"):
            getattr(s, k).update(v)
        else:
            setattr(s, k, v)
    return s


def snap(t, rob_serving="a", cam_serving="a", rob_m=None, cam_m=None, rob_stab=None, cam_stab=None,
         rob_pending=None, cam_pending=None):
    ents = {}
    for f, serv, m, s, p in (("rob", rob_serving, rob_m or rob_metrics(), rob_stab or stab(), rob_pending),
                             ("cam", cam_serving, cam_m or cam_metrics(), cam_stab or stab(), cam_pending)):
        ents[f] = Entity(f, "flow", {"rob": "ue2", "cam": "ue1"}[f], serv, ("a", "b"), m,
                         Stability(cause=s.cause, last_move_t=s.last_move_t, blocked_until=dict(s.blocked_until),
                                   pending=p, block_len=dict(s.block_len), last_full_t=dict(s.last_full_t),
                                   trial_t=s.trial_t, arrive_x=s.arrive_x, arrive_t=s.arrive_t))
    pa = {"n": 50, "lost": 0, "ul_p90": 3, "dl_p90": 3, "ul_in": 100, "dl_in": 100, "win_n": 250, "win_ul_in": 100,
          "win_dl_in": 100, "win_ul_min": 1.6, "win_dl_min": 1.9}
    return Snapshot(t, "core", ents, {"a": Point("a", "core", pa), "b": Point("b", "core", {})}, REF)


def mems():
    return {f: decide.new_mem(f) for f in ("rob", "cam")}


def by_flow(ds):
    return {d["flow"]: d for d in ds}


class C2(unittest.TestCase):
    def test_full_after_two_decisions(self):
        m = mems()
        d1 = by_flow(decide.run(snap(T, cam_m=cam_metrics(share_a=72.0)), m, CFG))["cam"]
        self.assertEqual(d1["action"], "STAY")
        d2 = by_flow(decide.run(snap(T + 1, cam_m=cam_metrics(share_a=72.0)), m, CFG))["cam"]
        self.assertEqual((d2["action"], d2["target"], d2["rule"], d2["full"], d2["block_len"]),
                         ("MOVE", "b", "C2", "a", 60))

    def test_good_share_resets_streak(self):
        m = mems()
        decide.run(snap(T, cam_m=cam_metrics(share_a=72.0)), m, CFG)
        decide.run(snap(T + 1, cam_m=cam_metrics(share_a=99.0)), m, CFG)
        d = by_flow(decide.run(snap(T + 2, cam_m=cam_metrics(share_a=72.0)), m, CFG))["cam"]
        self.assertEqual(d["action"], "STAY")
        self.assertEqual(m["cam"].c2_streak, 1)

    def test_no_value_no_flag(self):
        m = mems()
        for k in range(3):
            d = by_flow(decide.run(snap(T + k, cam_m=cam_metrics(share_a=None)), m, CFG))["cam"]
            self.assertEqual(d["action"], "STAY")
        self.assertEqual(m["cam"].c2_streak, 0)

    def test_full_b_return_to_a(self):
        m = mems()
        m["cam"].c2_streak = 1
        d = by_flow(decide.run(snap(T, rob_serving="b", cam_serving="b", cam_m=cam_metrics(share_b=70.0)),
                               m, CFG))["cam"]
        self.assertEqual((d["action"], d["target"], d["rule"], d["full"]), ("RETURN", "a", "C2", "b"))

    def test_both_blocked_stay(self):
        m = mems()
        m["cam"].c2_streak = 1
        s = stab(blocked_until={"a": T + 40})
        d = by_flow(decide.run(snap(T, rob_serving="a", cam_serving="b", cam_m=cam_metrics(share_b=70.0),
                                    cam_stab=s), m, CFG))["cam"]
        self.assertEqual((d["action"], d["rule"], d["full"]), ("STAY", "C2", "b"))

    def test_robot_on_full_exit_ignores_block(self):
        """B full with the robot on B: the camera leaves B also when PSA-A is blocked (robot first)."""
        m = mems()
        m["cam"].c2_streak = 1
        s = stab(blocked_until={"a": T + 40})
        d = by_flow(decide.run(snap(T, rob_serving="b", cam_serving="b", cam_m=cam_metrics(share_b=70.0),
                                    cam_stab=s), m, CFG))["cam"]
        self.assertEqual((d["action"], d["target"]), ("RETURN", "a"))
        self.assertIn("robot first", d["reason"])

    def test_c2_ignores_hold(self):
        m = mems()
        m["cam"].c2_streak = 1
        s = stab(last_move_t=T - 2)
        d = by_flow(decide.run(snap(T, cam_m=cam_metrics(share_a=70.0), cam_stab=s), m, CFG))["cam"]
        self.assertEqual(d["action"], "MOVE")


class Trial(unittest.TestCase):
    def test_no_trial_while_blocked(self):
        s = stab(blocked_until={"a": T + 5}, last_full_t={"a": T - 55})
        d = by_flow(decide.run(snap(T, rob_serving="b", cam_serving="b", cam_m=cam_metrics(share_b=100.0),
                                    cam_stab=s), mems(), CFG))["cam"]
        self.assertEqual(d["action"], "STAY")

    def test_trial_after_block(self):
        s = stab(blocked_until={"a": T - 1}, last_full_t={"a": T - 61}, last_move_t=T - 61)
        d = by_flow(decide.run(snap(T, rob_serving="b", cam_serving="b", cam_m=cam_metrics(share_b=100.0),
                                    cam_stab=s), mems(), CFG))["cam"]
        self.assertEqual((d["action"], d["target"], d["rule"], d.get("trial")), ("RETURN", "a", "C4", True))

    def test_no_trial_robot_on_a_recent_full(self):
        """Robot on PSA-A and PSA-A full 61 s ago (< 2 x 60 s): no trial."""
        s = stab(blocked_until={"a": T - 1}, last_full_t={"a": T - 61}, last_move_t=T - 61)
        d = by_flow(decide.run(snap(T, rob_serving="a", cam_serving="b", cam_m=cam_metrics(share_b=100.0),
                                    cam_stab=s), mems(), CFG))["cam"]
        self.assertEqual(d["action"], "STAY")
        d = by_flow(decide.run(snap(T + 60, rob_serving="a", cam_serving="b", cam_m=cam_metrics(share_b=100.0),
                                    cam_stab=s), mems(), CFG))["cam"]
        self.assertEqual(d["action"], "RETURN")

    def test_failed_trial_doubles(self):
        m = mems()
        m["cam"].c2_streak = 1
        s = stab(trial_t=T - 5, block_len={"a": 60})
        d = by_flow(decide.run(snap(T, cam_m=cam_metrics(share_a=70.0), cam_stab=s), m, CFG))["cam"]
        self.assertEqual((d["action"], d["block_len"]), ("MOVE", 120))
        s.apply(d, T, CFG)
        self.assertEqual((s.block_len["a"], s.blocked_until["a"], s.trial_t), (120, T + 120, None))

    def test_doubling_capped(self):
        m = mems()
        m["cam"].c2_streak = 1
        s = stab(trial_t=T - 5, block_len={"a": 480})
        d = by_flow(decide.run(snap(T, cam_m=cam_metrics(share_a=70.0), cam_stab=s), m, CFG))["cam"]
        self.assertEqual(d["block_len"], 480)

    def test_good_trial_resets(self):
        s = stab(trial_t=T - 11, block_len={"a": 240})
        d = by_flow(decide.run(snap(T, cam_m=cam_metrics(share_a=99.0), cam_stab=s), mems(), CFG))["cam"]
        self.assertTrue(d.get("trial_ok"))
        s.apply(d, T, CFG)
        self.assertEqual((s.block_len["a"], s.trial_t), (60, None))

    def test_late_full_mark_no_doubling(self):
        m = mems()
        m["cam"].c2_streak = 1
        s = stab(trial_t=None, block_len={"a": 120})
        d = by_flow(decide.run(snap(T, cam_m=cam_metrics(share_a=70.0), cam_stab=s), m, CFG))["cam"]
        self.assertEqual(d["block_len"], 120)


class Arrival(unittest.TestCase):
    """Fix of 10 Dec: a full mark within c2_trial_s after any camera arrival doubles the block time of that exit
    (run e-both-full-ctrl-min-20261209-213750: camera back and forth each 60 s between two full exits)."""
    def test_note_result_sets_arrival(self):
        s = stab()
        s.note_result("MOVE", True, "C2", T, CFG)
        self.assertEqual((s.arrive_x, s.arrive_t), ("b", T))
        s.note_result("RETURN", True, "C2", T + 5, CFG)
        self.assertEqual((s.arrive_x, s.arrive_t), ("a", T + 5))
        s.note_result("MOVE", False, "C2", T + 9, CFG)
        self.assertEqual((s.arrive_x, s.arrive_t), ("a", T + 5))   # a refused request is no arrival

    def test_full_after_move_doubles(self):
        m = mems()
        m["cam"].c2_streak = 1
        s = stab(arrive_x="b", arrive_t=T - 4, blocked_until={"a": T + 40})
        d = by_flow(decide.run(snap(T, cam_serving="b", cam_m=cam_metrics(share_b=70.0), cam_stab=s), m, CFG))["cam"]
        self.assertEqual((d["action"], d["full"], d["block_len"]), ("STAY", "b", 120))
        self.assertIn("after the move to PSA-B", d["reason"])
        s.apply(d, T, CFG)
        self.assertEqual((s.block_len["b"], s.blocked_until["b"], s.arrive_x), (120, T + 120, None))

    def test_late_full_after_arrival_no_doubling(self):
        m = mems()
        m["cam"].c2_streak = 1
        s = stab(arrive_x="b", arrive_t=T - 11, blocked_until={"a": T + 40})
        d = by_flow(decide.run(snap(T, cam_serving="b", cam_m=cam_metrics(share_b=70.0), cam_stab=s), m, CFG))["cam"]
        self.assertEqual(d["block_len"], 60)

    def test_good_arrival_resets(self):
        s = stab(arrive_x="b", arrive_t=T - 11, block_len={"b": 240}, blocked_until={"a": T + 40})
        d = by_flow(decide.run(snap(T, cam_serving="b", cam_m=cam_metrics(share_b=99.0), cam_stab=s), mems(),
                               CFG))["cam"]
        self.assertEqual((d["action"], d.get("arrive_ok")), ("STAY", "b"))
        s.apply(d, T, CFG)
        self.assertEqual((s.block_len["b"], s.arrive_x, s.arrive_t), (60, None, None))

    def test_both_full_block_grows(self):
        """Timeline e-both-full: both exits full, robot on PSA-A. Camera on B (full), PSA-A block ends: C2 return
        to A; A full 3 s later: A blocked 120 s (not 60 s), the camera leaves A (robot first); B full within
        c2_trial_s: B block time 120 s too."""
        m = mems()
        s = stab(blocked_until={"a": T - 1, "b": T + 59}, last_full_t={"a": T - 61})
        full_b = cam_metrics(share_b=70.0)
        m["cam"].c2_streak = 1
        d = by_flow(decide.run(snap(T, cam_serving="b", cam_m=full_b, cam_stab=s), m, CFG))["cam"]
        self.assertEqual((d["action"], d["target"], d["rule"], d["block_len"]), ("RETURN", "a", "C2", 60))
        s.apply(d, T, CFG)
        s.note_result(d["action"], True, d["rule"], T, CFG)
        m["cam"].reset()
        full_a = cam_metrics(share_a=70.0)
        for k in (2, 3):
            d = by_flow(decide.run(snap(T + k, cam_serving="a", cam_m=full_a, cam_stab=s), m, CFG))["cam"]
            s.apply(d, T + k, CFG)
        self.assertEqual((d["action"], d["target"], d["block_len"]), ("MOVE", "b", 120))
        self.assertIn("robot first", d["reason"])
        self.assertEqual(s.blocked_until["a"], T + 3 + 120)
        s.note_result(d["action"], True, d["rule"], T + 3, CFG)
        m["cam"].reset()
        for k in (6, 7):
            d = by_flow(decide.run(snap(T + k, cam_serving="b", cam_m=full_b, cam_stab=s), m, CFG))["cam"]
            s.apply(d, T + k, CFG)
        self.assertEqual((d["action"], d["full"], d["block_len"]), ("STAY", "b", 120))
        self.assertEqual(s.block_len, {"a": 120, "b": 120})


class ArrivalHold(unittest.TestCase):
    """Fix of 10 Dec (decide/__init__.py item 6): a robot C1 move waits while the camera has just arrived on the
    robot's exit and is not good there (run e-trial-fail-ctrl-min-20261209-213351: two robot moves not needed)."""
    def test_c1_waits_then_camera_leaves(self):
        m = mems()
        m["rob"].c1_streak = 2
        s = stab(arrive_x="a", arrive_t=T - 2, trial_t=T - 2)
        ds = by_flow(decide.run(snap(T, rob_m=rob_metrics(slow=True), cam_m=cam_metrics(share_a=70.0),
                                     cam_stab=s), m, CFG))
        self.assertEqual((ds["rob"]["action"], ds["rob"]["rule"]), ("STAY", "C1"))
        self.assertIn("C2 first (item 6)", ds["rob"]["reason"])
        self.assertEqual(ds["cam"]["action"], "STAY")
        ds = by_flow(decide.run(snap(T + 1, rob_m=rob_metrics(slow=True), cam_m=cam_metrics(share_a=70.0),
                                     cam_stab=s), m, CFG))
        self.assertEqual((ds["cam"]["action"], ds["cam"]["target"], ds["cam"]["block_len"]), ("MOVE", "b", 120))
        self.assertEqual(ds["rob"]["action"], "STAY")

    def test_c1_waits_without_camera_value(self):
        m = mems()
        m["rob"].c1_streak = 2
        s = stab(arrive_x="a", arrive_t=T - 1)
        ds = by_flow(decide.run(snap(T, rob_m=rob_metrics(slow=True), cam_m=cam_metrics(), cam_stab=s), m, CFG))
        self.assertEqual(ds["rob"]["action"], "STAY")

    def test_c1_moves_when_camera_good(self):
        """Slow exit, camera good there: the camera is not the cause, the robot moves."""
        m = mems()
        m["rob"].c1_streak = 2
        s = stab(arrive_x="a", arrive_t=T - 2)
        ds = by_flow(decide.run(snap(T, rob_m=rob_metrics(slow=True), cam_m=cam_metrics(share_a=99.0),
                                     cam_stab=s), m, CFG))
        self.assertEqual((ds["rob"]["action"], ds["rob"]["target"]), ("MOVE", "b"))

    def test_c1_moves_after_trial_time(self):
        m = mems()
        m["rob"].c1_streak = 2
        s = stab(arrive_x="a", arrive_t=T - 11)
        ds = by_flow(decide.run(snap(T, rob_m=rob_metrics(slow=True), cam_m=cam_metrics(share_a=90.0),
                                     cam_stab=s), m, CFG))
        self.assertEqual(ds["rob"]["action"], "MOVE")

    def test_c1_not_held_camera_on_other_exit(self):
        m = mems()
        m["rob"].c1_streak = 2
        s = stab(arrive_x="b", arrive_t=T - 2)
        ds = by_flow(decide.run(snap(T, rob_m=rob_metrics(slow=True), cam_serving="b",
                                     cam_m=cam_metrics(share_b=70.0), cam_stab=s), m, CFG))
        self.assertEqual(ds["rob"]["action"], "MOVE")


class Order(unittest.TestCase):
    def test_conflict_camera_first(self):
        """C1 (robot) and C2 (camera) on PSA-A in the same window: the camera moves, the robot waits."""
        m = mems()
        m["rob"].c1_streak, m["cam"].c2_streak = 2, 1
        ds = by_flow(decide.run(snap(T, rob_m=rob_metrics(slow=True), cam_m=cam_metrics(share_a=70.0)), m, CFG))
        self.assertEqual(ds["cam"]["action"], "MOVE")
        self.assertEqual((ds["rob"]["action"], ds["rob"]["rule"]), ("STAY", "C1"))
        self.assertIn("camera leaves PSA-A first", ds["rob"]["reason"])

    def test_no_conflict_other_exit(self):
        """C1 on PSA-A, C2 on PSA-B: different exits; one move per window, the robot (higher priority) moves."""
        m = mems()
        m["rob"].c1_streak, m["cam"].c2_streak = 2, 1
        s = stab(blocked_until={"a": 0.0})
        ds = by_flow(decide.run(snap(T, rob_serving="a", cam_serving="b", rob_m=rob_metrics(slow=True),
                                     cam_m=cam_metrics(share_b=70.0), cam_stab=s), m, CFG))
        self.assertEqual(ds["rob"]["action"], "MOVE")
        self.assertEqual(ds["cam"]["action"], "STAY")
        self.assertIn("one move per window: rob moves", ds["cam"]["reason"])
        self.assertEqual(ds["cam"].get("full"), "b")   # the full mark stays

    def test_robot_into_full_b_then_camera_leaves(self):
        """Edge case of note section 13: C1 moves the robot to PSA-B while B is full for the camera (PSA-A blocked
        for the camera). After the robot move, the robot is on the full exit: the camera leaves B (robot first)."""
        m = mems()
        m["rob"].c1_streak, m["cam"].c2_streak = 2, 1
        s = stab(blocked_until={"a": T + 40})
        ds = by_flow(decide.run(snap(T, rob_serving="a", cam_serving="b", rob_m=rob_metrics(slow=True),
                                     cam_m=cam_metrics(share_b=70.0), cam_stab=s), m, CFG))
        self.assertEqual((ds["rob"]["action"], ds["rob"]["target"]), ("MOVE", "b"))
        self.assertEqual(ds["cam"]["action"], "STAY")
        ds = by_flow(decide.run(snap(T + 3, rob_serving="b", cam_serving="b", cam_m=cam_metrics(share_b=70.0),
                                     cam_stab=s), m, CFG))
        self.assertEqual((ds["cam"]["action"], ds["cam"]["target"]), ("RETURN", "a"))
        self.assertIn("robot first", ds["cam"]["reason"])

    def test_fault_on_camera_exit(self):
        """Edge case of note section 13: a fault on the camera's exit (0 % delivered) is a full exit for C2."""
        m = mems()
        for k, act in ((0, "STAY"), (1, "MOVE")):
            d = by_flow(decide.run(snap(T + k, cam_m=cam_metrics(share_a=0.0)), m, CFG))["cam"]
            self.assertEqual(d["action"], act)
        self.assertEqual((d["target"], d["rule"], d["full"]), ("b", "C2", "a"))

    def test_pending_blocks_other_moves(self):
        m = mems()
        m["cam"].c2_streak = 1
        ds = by_flow(decide.run(snap(T, rob_pending=Pending("MOVE", T - 1, "wait"), rob_serving="b",
                                     cam_m=cam_metrics(share_a=70.0)), m, CFG))
        self.assertEqual(ds["cam"]["action"], "STAY")
        self.assertIn("move of rob pending", ds["cam"]["reason"])
        self.assertEqual(m["cam"].c2_streak, 2)        # the rule ran

    def test_camera_confirmation_resets_c1(self):
        """Camera move away from the robot's exit confirmed: C1 streak of the robot to 0, no robot move."""
        m = mems()
        m["rob"].c1_streak = 5
        ds = by_flow(decide.run(snap(T, rob_serving="a", cam_serving="b", rob_m=rob_metrics(slow=True),
                                     cam_pending=Pending("MOVE", T - 2, "confirmed")), m, CFG))
        self.assertEqual(m["rob"].c1_streak, 0)
        self.assertEqual(ds["rob"]["action"], "STAY")
        # 3 new flagged windows are needed
        for k in (1, 2):
            ds = by_flow(decide.run(snap(T + k, rob_m=rob_metrics(slow=True), cam_serving="b"), m, CFG))
            self.assertEqual(ds["rob"]["action"], "STAY")
        ds = by_flow(decide.run(snap(T + 3, rob_m=rob_metrics(slow=True), cam_serving="b"), m, CFG))
        self.assertEqual((ds["rob"]["action"], ds["rob"]["rule"]), ("MOVE", "C1"))

    def test_camera_confirmation_other_exit_no_reset(self):
        """Camera move to the robot's exit (robot on PSA-B, camera MOVE to PSA-B): no reset."""
        m = mems()
        m["rob"].c1_streak = 2
        decide.run(snap(T, rob_serving="b", cam_serving="b", cam_pending=Pending("MOVE", T - 2, "confirmed")),
                   m, CFG)
        self.assertEqual(m["rob"].c1_streak, 2)

    def test_rank_from_5qi(self):
        cfg = dict(CFG, rank=("cam", "rob"))
        m = mems()
        m["rob"].c1_streak, m["cam"].c2_streak = 2, 1
        s = stab()
        ds = by_flow(decide.run(snap(T, rob_serving="a", cam_serving="b", rob_m=rob_metrics(slow=True),
                                     cam_m=cam_metrics(share_b=70.0), cam_stab=s), m, cfg))
        self.assertEqual(ds["cam"]["action"], "RETURN")
        self.assertEqual(ds["rob"]["action"], "STAY")

    def test_policy_stay(self):
        ds = decide.run(snap(T), mems(), dict(CFG, policy="stay"))
        self.assertEqual([d["action"] for d in ds], ["STAY", "STAY"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
