# 0003: Deploy only from pushed, CI-green main

**Status:** Accepted, 30 Nov 2026. Replaced by [0008](0008-music-is-a-deploy-notice.md), 1 Dec 2026.

## Context
The Pi ended up running code that wasn't on main (0f04b13, while its DEPLOYED file said 7e0ea76). Nobody could say
for sure what the house was running, and half-finished work reached the lights. A deploy also restarts the desk,
which breaks the music or spoils a measurement.

## Decision
- The only way code reaches the Pi is `scripts/pi/pi-deploy.ps1` (switch back: `scripts/pi/pi-rollback.ps1`).
- It deploys only a commit that is on main, pushed to GitHub, and has passed CI.
- It refuses while music is playing or a measurement (capture) is running.
- After a deploy the journal must show "Lighting desk ready" and "Listening to the line input".
- The DEPLOYED record on the Pi must match the commit actually running.

## Consequences
- No hot fixes from a branch. A fix goes through a pull request first, however small.
- Bug and smoothing fixes go live without asking (Peter gets a line saying so). Look changes need his OK first.

## How it's enforced
The deploy guards in `pi-deploy.ps1` are being added by the gates pull request (`phase0/gates`). It fetches GitHub
first and refuses, before anything reaches the Pi, unless the commit is on `origin/main`, "Desk checks" passed for that
exact commit, and the desk answers that it's idle (no music, colour test or calibration, sun test or recording).
`-Check` runs only the checks. `-Emergency` deploys past a refusal and logs it to `logs\deploy-guard.log`; that breaks
this rule, so it needs Peter's yes.

The DEPLOYED record is checked (record-of-what's-deployed pull request, `phase0/deployed-record`). `git archive` writes
the commit into the code it sends (`lightdesk/commit.txt`), and the desk answers it at `/api/version`. The Pi's
release script refuses code that says it's a different commit from the one asked for, writes the whole commit into
DEPLOYED, and after every switch (deploy, switch back, by hand) checks the desk that answers says that same commit.
`-Check` prints the record, what the live desk says, and how far behind `origin/main` that is, and flags any
disagreement. Code from before this change can't say its commit, so those checks skip it, saying so.
