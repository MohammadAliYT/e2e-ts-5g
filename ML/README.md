# ML part of the thesis (phase 7)

Plan and decisions: `notes/phase7-ml-controller.md`. This folder is separate from the controllers: no file here imports
code of `Joint/`, `Core/` or `Controller/`, and no file there imports code of `ML/`. `ML/` only reads the run folders
of the joint runner (`results/joint/`, columns in `Joint/exp/DATA.md`).

## Layout

| Path | Job | Python |
|---|---|---|
| `dataset/run.py` | read one run folder | standard library |
| `dataset/kpi.py` | good or bad, for each second and UE (rule of `both_ok_pct`): target A | standard library |
| `dataset/cause.py` | injected cause for each second and UE (none, radio, core, both): target B | standard library |
| `dataset/features.py` | inputs: one row per UE and second, only values that a controller sees at that second | standard library |
| `dataset/build.py` | training table from all valid runs of `summary.csv` | standard library |
| `train/train.py` | first models (LightGBM), split: leave one timeline out | `.venv` |
| `train/vs_rules.py` | warnings of the model (out-of-fold) against the moves of the rules | standard library |
| `live/live_run.py` | live view of a running run (same attributes as `dataset/run.py`) | standard library |
| `live/shadow.py` | shadow run in the lab: forecast each second, changes nothing | `.venv` |
| `live/parity.py` | after a shadow run: live inputs and forecasts against offline | `.venv` |
| `live/replay_files.py` | test of `shadow.py` without the lab: writes a recorded run again in real time | standard library |
| `replay/advice.py` | offline replay with and without the ML advice, step 1: advice files (lab model, held-out models, perfect forecast) | `.venv` |
| `replay/run.py` | step 2: starts `Joint/ctrl/test/replay_joint.py` as a program for each run and version | standard library |
| `replay/compare.py` | step 3: which moves come earlier, and the maximum gain | standard library |
| `timelines/gen.py` | random timelines `ml-rNN.txt` for new runs, `index.csv` (episodes), `split.json` (training and held-out timelines) | standard library |
| `timelines/batch.sh` | copies the timelines to `Joint/exp/scenarios/` and starts `Joint/exp/batch.sh` (modes none and joint-new, `RAW_LOG=1`) | bash, sudo |
| `test/test_kpi.py` | check: the seconds of `kpi.py` give `both_ok_pct` of `summary.csv` for each valid run | standard library |
| `data/` | generated tables and scores (not in git) | |
| `.venv/` | virtual environment (not in git), packages in `requirements.txt` | |

The `dataset/` modules use only the standard library, so a controller can use the same feature code later.

## Use

```bash
cd ~/e2e-ts-5g
python3 -m venv ML/.venv && ML/.venv/bin/pip install -r ML/requirements.txt   # once
python3 ML/test/test_kpi.py                          # expected: "416 runs, 0 differ" (number grows with the runs)
python3 ML/dataset/build.py ML/data/table.csv --jobs=8
ML/.venv/bin/python ML/train/train.py ML/data/table.csv   # scores also in ML/data/scores/scores.json
ML/.venv/bin/python ML/train/train.py ML/data/table.csv --drop s_on_du,ho_count --out ML/data/scores-nohist --save ML/data/model
python3 ML/train/vs_rules.py ML/data/table.csv ML/data/scores-nohist/oof_a.csv [--alarm base_alarm]
```

Shadow run in the lab (no sudo, start it before the runs, stop it after the batch):

```bash
nohup ML/.venv/bin/python ML/live/shadow.py --follow > /tmp/ml-shadow.log 2>&1 &
# ... runs of Joint/exp/joint-run.sh ...
ML/.venv/bin/python ML/live/parity.py results/joint/<run>     # for each run
```

Random timelines and their batch (limits of the episodes: header of `timelines/gen.py`; settings: header of `timelines/batch.sh`):

```bash
python3 ML/timelines/gen.py          # expected: "30 timelines in ..., 62 episodes: ..." and the 6 held-out timelines
sudo -v && (sudo setsid nohup env END_BY="<date> <time>" ML_TESTS="ml-r01 ml-r02" ML/timelines/batch.sh > /tmp/ml-batch.log 2>&1 < /dev/null &)   # pilot
```

The held-out timelines in `split.json` must not be in the training data of the final test.

Offline replay with and without the ML advice (phase 7 note, section 11.3; about 3 minutes, 154 MB in `data/replay-advice`, not during a lab batch):

```bash
ML/.venv/bin/python ML/replay/advice.py --until 2026-12-18T10:00   # expected: "180 runs, 56814 rows, ..."
python3 ML/replay/run.py                                           # expected: "808 replays, 0 failed"
python3 ML/replay/compare.py
```

## Rules

1. Inputs only from values with a time <= the second of the row, and only values that a controller can see.
2. Never an input: `events.csv`, `labels.csv`, the time since the start, the run name, the mode, the git revision.
   They are in columns `meta_*` and `y_*`.
3. Split by timeline (or at least by run), never by row.
4. Only valid runs.
