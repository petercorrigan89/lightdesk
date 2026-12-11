# 0005: Every bug becomes a regression test

**Status:** Accepted, 30 Nov 2026.

## Context
The same problems came back after being fixed, because nothing checked for them. A fix without a test can quietly be
undone by the next change.

## Decision
For every bug:
1. Write a test that shows the bug. Run it and see it fail.
2. Fix the cause, not the symptom.
3. Run the test again and see it pass. It stays in the suite for good.
4. Name the test after what Peter would notice (for example "the bulbs don't snap on restart"), not after the code.

If a bug can't be tested automatically (it's about how something looks), say so in the definition of done and add the
nearest check that is possible (the numbers sent to the light, the timing).

## Consequences
- The suite grows with every fix, so it has to stay quiet and quick enough to run.
- Flaky or already-failing tests are fixed or quarantined with a written reason, so a red run always means something.

## How it's enforced
Code review checks that each bug fix comes with a test that failed first. CI runs every test on every pull request,
and quarantined tests and their reasons go in [quarantine.md](../quarantine.md) (both being added by the gates pull
request, `phase0/gates`).
