# Definition of done

Copy this for every piece of work and fill it in **before** any code is written (see
[ADR 0002](adr/0002-one-builder-done-first.md)). Peter approves the goal for anything new or visual. Keep it to one
page. Tick each line only when it's actually true.

---

**Work:** (short name) &nbsp; **Branch:** `...` &nbsp; **Builder:** (session) &nbsp; **Date:** ...

## 1. The goal, in Peter's terms
What he asked for and what he's trying to get, in his words, not the code's. One or two lines.

## 2. What he'll notice
What changes in the house, the app or the music when this is done. What must **not** change.

## 3. Tests that prove it
- [ ] Tests that show the goal is met (name each one after what he'd notice).
- [ ] For every bug fixed: a regression test that failed before the fix and passes after it
      ([ADR 0005](adr/0005-bugs-become-tests.md)).
- [ ] Tests are muted, open no windows and never touch real lights.
- [ ] Anything that can't be tested automatically is named here, with the nearest check that is possible.
- [ ] Quiet full suite passes; ruff passes.

## 4. Structure check
- [ ] No second system deciding what another already decides.
- [ ] The new replaces the old: the old path is deleted in this piece of work, or the next step that deletes it is
      named here.
- [ ] No patch that undoes an earlier tweak instead of fixing the cause.
- [ ] Only the output stage writes to the lights ([ADR 0001](adr/0001-one-output-stage.md)); the single-writer
      exception list didn't grow.

## 5. Review
- [ ] Code review at high, findings fixed.
- [ ] Rules check against the north star (`Lighting Desk/target/north-star.md` in Peter's notes) and these ADRs.

## 6. Demo (if he'll see it)
- [ ] A short demo or recording laid out before he watches, muted unless he runs it himself.
- [ ] Colours named, nothing shown by colour alone, dark screens only ([ADR 0007](adr/0007-accessibility.md)).

## 7. Deploy plan
- [ ] Merged to main through a pull request with CI green.
- [ ] Deployed with `scripts/pi/pi-deploy.ps1`, from pushed main, with nothing running that blocks a deploy (the one
      list is the deploy rule in [CLAUDE.md](../CLAUDE.md), checked by `scripts/pi/desk_busy.py`; music playing is only
      a notice) ([ADR 0008](adr/0008-music-is-a-deploy-notice.md)).
- [ ] Journal shows "Lighting desk ready" and "Listening to the line input".
- [ ] Look change? Peter's OK first. Bug or smoothing fix? Tell him in a line.

## 8. Status
**Not tested yet** until Peter has seen it in the house. Then: tested by Peter on (date), and what he said.

---
