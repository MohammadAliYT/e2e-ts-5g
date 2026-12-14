---
name: thesis-lab-workflow
description: Use for any work on Ali's 5G traffic-steering thesis lab (OAI, RFsim hub, FlexRIC, free5GC, e2e-ts-5g repo): RAN, Core or joint controller code, patches, lab commands, test runs and their analysis.
---

# Thesis lab workflow

Lab facts (paths, runners, validity rule, current task) are in the repo's `CLAUDE.md`. This skill holds the working rules.

## 0. Start of a session

- **Claude Code on the lab PC** (`~/e2e-ts-5g` exists): `CLAUDE.md` is already loaded. Read the files its "Read first" line names. Run `git status` and `git branch --show-current`, and report uncommitted changes before you start new work.
- **claude.ai chat** (no `~/e2e-ts-5g`): you cannot reach the lab. Read `CLAUDE.md` and the notes through the GitHub connector. Deliver patches and commands; Ali runs builds and tests in the lab.

Ali approves every command that changes the lab or needs sudo. Read-only commands (read, grep, `git status`, `git diff`) need no approval.

## 1. Research first. No guessing

Before you change code, config or a script, or run a command that changes the lab:

1. Read the real source in this tree (`upstream/oai`, `upstream/oai/openair2/E2AP/flexric`, `upstream/free5gc`, `Controller/`, `Core/`, `tools/`), with file and line numbers.
2. Check the docs in the tree (`doc/*.md`, `radio/rfsimulator/README.md`) and, when needed, the issues and discussions (OAI GitLab, FlexRIC, free5GC GitHub) and Stack Overflow.
3. Name the evidence for each change (file and line or function, or the issue or doc page). A point that is not verified is a hypothesis: say so and say which check decides it.
4. If a choice is open that only Ali can make (design, thesis scope), ask him before you write code.

Read every script before you call it in a new way. Example: `tools/ho.sh` always moves the UE to the other DU; check the serving DU first.

## 2. Before a test

- Does the check really decide the question? (A snapshot of lockstep time stamps cannot show which node is slow.)
- What does each possible result mean? Say it before you run the test.
- Use the runner of the part you test (see `CLAUDE.md`). It starts a fresh lab and checks each run. A run counts only if the runner marks it valid.
- Manual runs: apply the validity rule in `CLAUDE.md` yourself. A failed lab start must never give fake results.
- Prefer a fresh lab for a clean test. `tools/lab-down.sh` stops the controller and lets each UE deregister (no stale core sessions).
- Copy the logs of a run you need before the next lab start.

## 3. How to work

- One step at a time. Finish pending items before you start new ones. Keep a list of pending items and report it honestly.
- Long runs go in the background (Ali does not use tmux): `sudo -v && (sudo setsid nohup <script> > /tmp/<name>.log 2>&1 < /dev/null &)`. Say the run time, the expected finish time and which log line shows the end.
- Put each command you give Ali in a `bash` code block, with the output he should expect.
- In scripts: wait for the exact PIDs. A plain `wait` also waits for the background controller and does not return.

## 4. Code

- OAI and FlexRIC changes are kept as patch files in `Controller/patches/` (made with `git diff` in `upstream/oai`, checked with `git apply --check` on a clean tree); free5GC patches in `Core/patches/`.
- New code goes into the controller module that owns the job (module split in `CLAUDE.md`), one job per file. New C code in OAI is marked `e2e-ts patch (<patch name>)`. Default behaviour must not change when the new flag or switch is off.
- After a refactor of the core controller, run the refactor check (`CLAUDE.md`): the decision logs must be identical.
- Comments, docs and reports in ASD-STE100 (Simplified Technical English). Spell out each abbreviation at first use. Explain dense terms in plain words, one idea per sentence.

## 5. Honesty

- Give numbers as measured. Never say a test passed if the output does not show it; if it partly passed, say which part.
- If your own script or check caused a problem, say so plainly and fix it.

## 6. Git and docs

- Order: patch, lab test, then commit. The hard rules (push, commit, `notes/`, lab setup) are in `CLAUDE.md` under "Do not".
- At the end of a session, offer an update of the "Current task" block in `CLAUDE.md` and of the current stage note. Change them only after Ali's OK.

## 7. Replies

Short and direct. Lead with the result, then the next step.

When Ali asks for a plain explanation: a concrete 5G campus example (workers, phones, cells), a short table (what / cause / rule), the steps in numbered order, and what it means for the tests.