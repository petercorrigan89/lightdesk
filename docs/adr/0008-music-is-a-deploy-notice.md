# 0008: Deploy only from pushed, CI-green main; music playing is only a notice

**Status:** Accepted, 1 Dec 2026 (Peter's call). Replaces [0003](0003-deploy-from-green-main.md).

## Context
0003 made a deploy refuse while music was playing, because a deploy restarts the desk. But the music never goes
through the desk: it only listens to the line input. A restart drops the lights out for a few seconds and nothing
else. Waiting for the music to stop held up deploys, installs and the other desk restarts for no real harm avoided, and Peter decided that
finishing the project matters more than a few seconds of lights dropping out.

The rest of 0003 still holds and is carried over here unchanged: the Pi once ran code that wasn't on main
(0f04b13, while its DEPLOYED file said 7e0ea76), and a restart during a measurement or test still spoils it.

## Decision
- The only way code reaches the Pi is `scripts/pi/pi-deploy.ps1` (switch back: `scripts/pi/pi-rollback.ps1`).
- It deploys only a commit that is on main, pushed to GitHub, and has passed CI.
- It refuses while a measurement (capture), colour test or calibration, sun test or recording is running.
- Music playing doesn't block any desk restart that uses the one busy check (`scripts/pi/desk_busy.py`): deploy,
  service install, rollback and room push (`pi-config.ps1 -Push`). They all restart a desk
  the same way, so Peter's reason covers them all. The check prints a notice that the lights will drop out for a few
  seconds, and carries on.
- The measurement scripts still refuse while music is playing, because music spoils a measurement.
- After a deploy the journal must show "Lighting desk ready" and "Listening to the line input".
- The DEPLOYED record on the Pi must match the commit actually running.

## Consequences
- No hot fixes from a branch. A fix goes through a pull request first, however small.
- Bug and smoothing fixes go live without asking (Peter gets a line saying so). Look changes need his OK first.
- A deploy, install, rollback, room push or switch while music plays gives a few seconds of dark or still lights.
  That's accepted. A switch stops one desk and starts the other, so it can be a little longer; also accepted.

## How it's enforced
`pi-deploy.ps1` fetches GitHub first and refuses, before anything reaches the Pi, unless the commit is on
`origin/main`, "Desk checks" passed for that exact commit, and the desk answers that it's idle (no colour test or
calibration, sun test or recording). Music only adds the notice (`scripts/pi/desk_busy.py`; tests in
`tests/test_desk_busy.py`, `tests/test_pi_preflight.py`, `tests/test_safe_deploy.py` and
`tests/test_service_install.py`). `-Check` runs only the checks. `-Emergency` deploys past a refusal, except a missing ssh,
scp or git, or another job holding the Pi's lock, and logs it to
`logs\deploy-guard.log`; that breaks this rule, so it needs Peter's yes.

The DEPLOYED record is checked as 0003 describes: `git archive` writes the commit into the code it sends
(`lightdesk/commit.txt`), the desk answers it at `/api/version`, the Pi's release script refuses code that says it's
a different commit from the one asked for, writes the whole commit into DEPLOYED, and after every switch checks the
desk that answers says that same commit. `-Check` prints the record, what the live desk says, and how far behind
`origin/main` that is.
