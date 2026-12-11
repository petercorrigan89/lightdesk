# 0002: One builder on the core; definition of done first

**Status:** Accepted, 30 Nov 2026.

## Context
Several sessions built on the core at once. Their work overlapped, half-finished pieces were merged or deployed, and
it wasn't clear when any piece was finished. Work went round in circles.

## Decision
- Only one session builds on the core (`lightdesk/`, the room files, the deploy scripts) at a time. Other sessions are
  read-only, or work outside the core (docs, the app, tools).
- Every piece of work starts with a filled-in copy of [definition-of-done.md](../definition-of-done.md): the goal in
  Peter's terms, what he'll notice, the tests that prove it, the structure check, and how it gets deployed.
- Work stays "Not tested yet" until Peter has seen it in the house.

## Consequences
- Parallel work is fine only when it touches different files.
- "Done" means the definition of done is met, not that the code runs.

## How it's enforced
By the manager chat, which hands out core work to one builder at a time. The Stop hook (gates pull request,
`phase0/gates`) runs the quick tests before a session can say it's done. There's no automatic lock on the core yet.
