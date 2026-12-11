# 0001: One output stage writes to the lights

**Status:** Accepted, 30 Nov 2026.

## Context
The audit found many places deciding and sending light values. When two paths write to the same light they fight,
and a fix in one gets undone by the other. That's how the loops happened.

## Decision
Only the output path talks to a light. It's three modules: `lightdesk/output_stage.py` alone decides the per-light
rules (floors, perception, the hall rule, the power cap, the flash limit hand-off), `lightdesk/outputs.py` is the one
tick that hands each light its frame, and `lightdesk/drivers.py` turns that frame into packets. Every other part of
the desk hands its result to the output stage. The one boss (`lightdesk/boss.py`, Phase 1) sits in front of it and
settles every source by one priority order: safety (every frame through the one room-wide flash limit,
`lightdesk/safety.py`), then manual, then scenes and music, then default.

## Consequences
- A new light kind or rule means changing the output stage, not adding a side path.
- Paths that write directly today are listed exceptions. Phases 1-3 move each onto the output stage and delete the
  old path in the same piece of work. By the end of Phase 3 the list is empty.

## How it's enforced
`tests/test_single_writer.py` scans `lightdesk/` and fails if any module other than `drivers.py` uses the network or
a serial port for a light, or anything other than `outputs.py` makes a driver send, apart from the listed exceptions.
The list may only shrink: a new offender fails, and so does an entry that no longer happens. That test is being added by the gates pull request (`phase0/gates`).
