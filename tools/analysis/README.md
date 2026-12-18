# Evaluation scripts

These scripts made the tables in `notes/`. All are offline and read only `results/`. Start them from the root of the repo. The old scripts came from a temporary folder; on 18 Dec each one was run again and compared with its note.

| Script | Note | Command | Result |
|---|---|---|---|
| `joint_tables.py` | phase 6, sections 5.1 to 5.3 | `python3 -I tools/analysis/joint_tables.py 5.3` (or `5.1`, `5.2`) | "both good" of 5.3: 66.0, 72.2, 76.5, 93.3, 92.8, 94.8, 91.7 % |
| `badsec.py` | phase 7, section 4 | `python3 -B tools/analysis/badsec.py joint-new` | 25 runs, 3838 s, 220 bad |
| `c1_on_ran.py` | phase 6, section 2, item 1; phase 5 fast reaction | `[C1_WINDOWS=2] python3 -I tools/analysis/c1_on_ran.py <reference, s> <run folder>...` | S4b, RAN controller on: C1 moves UE2 in 1 of 5 valid runs |
| `fast.py`, `c2fast.py` | phase 5 fast reaction, section 3 | `python3 tools/analysis/fast.py 20261212-132200` | 0 false moves in 51 min (C1) and 58 min (C2) |
| `minrule.py` | phase 5 core controller, section 7 | `python3 -I tools/analysis/minrule.py` | 643 good windows |
| `rlc_class2.py` | RAN comparison, section 6 | `python3 -I tools/analysis/rlc_class2.py 20261206-120700` | class A in 11 logs |
| `irtt_pool.py` | RAN comparison, section 8 | `python3 -I tools/analysis/irtt_pool.py` | the table of section 8 |
| `rt_recompute.py`, `rt_replay.sh` | RAN test plan, item 27 | `python3 -I tools/analysis/rt_recompute.py` | 2 runs change from invalid to valid |

A date as an argument means: only runs before this time. Without it, the script also counts runs made after the note.
