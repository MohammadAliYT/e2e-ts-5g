---
name: thesis-lab-workflow
description: Use for any work on Ali's 5G traffic-steering thesis lab (OAI, RFsim hub, FlexRIC, free5GC, e2e-ts-5g repo): code changes, patches, lab commands, test runs and their analysis, controller code.
---

# Thesis lab workflow (Claude Code)

The lab runs on this machine: repo `~/e2e-ts-5g`, OAI w46 (cb98db5) in `upstream/oai`. Ali approves the commands. Read `CLAUDE.md` and `notes/handover-2026-12-04.md` at the start of a session.

## 1. Research first. No guessing

Before you change code, config or a script, or run a command that changes the lab:

1. Read the real source in this tree (`upstream/oai`, `upstream/oai/openair2/E2AP/flexric`, `upstream/free5gc`, `Controller/`, `tools/`), with file and line numbers.
2. Check the docs in the tree (`doc/*.md`, `radio/rfsimulator/README.md`) and, when needed, the issues and discussions (OAI GitLab, FlexRIC, free5GC GitHub) and Stack Overflow.
3. Name the evidence for each change (file and line or function, or the issue or doc page). A point that is not verified is a hypothesis: say so and say which check decides it.

Read every script before you call it in a new way. Example: `tools/ho.sh` always moves the UE to the other DU; check the serving DU first.

## 2. Before a test, think it through once

- Does the check really decide the question? (A snapshot of lockstep time stamps cannot show which node is slow.)
- What does each possible result mean? Say it before you run the test.
- Runs with load: the hub rt (`results/lab/hub.out`, `[hub] rt`, field 4) must be ≥ 0.98 during the test (decision D11), else the run is invalid.
- Prefer a fresh lab for a clean test. `tools/lab-down.sh` stops the controller and lets each UE deregister (no stale core sessions).
- Guard every test: run it only if the lab start passed (both `ok UEn has IP` lines). A failed start must never give fake results.
- Save the logs of a run you need (`results/f1-smoke/*`, `results/lab/*` are overwritten at the next start).

## 3. How to work

- One step at a time. Finish pending items before you start new ones. Keep a list of pending items and report it honestly.
- Background runs: `sudo -v && (sudo setsid nohup <script> > /tmp/<name>.log 2>&1 < /dev/null &)`, and say which line shows the end.
- In scripts: never a plain `wait` while a background controller runs; wait for the exact PIDs.
- No tmux.

## 4. Code

- OAI and FlexRIC changes are kept as patch files in `Controller/patches/` (made with `git diff` in `upstream/oai`, checked with `git apply --check` on a clean tree); free5GC patches in `Core/patches/`.
- New C code in its own module (one job per file), marked `e2e-ts patch (<patch name>)` in OAI. Default behaviour must not change when the new flag or switch is off.
- Comments, docs and reports in ASD-STE100 (Simplified Technical English). Spell out each abbreviation at first use.

## 5. Honesty

- Give numbers as measured. Never say a test passed if the output does not show it; if it partly passed, say which part.
- If your own script or check caused a problem, say so plainly and fix it.

## 6. Git and docs

- Ali commits and pushes. Commit messages are plain, with no AI attribution lines. Never push.
- Ask before you change `notes/` or other docs.

## 7. Replies

Short and direct. Lead with the result, then the next step.
