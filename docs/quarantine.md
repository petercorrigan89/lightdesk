# Quarantined tests

A flaky test is fixed if it can be. Only one that can't be fixed yet is quarantined: skipped with
`@unittest.skip("quarantined: <why>, see docs/quarantine.md")` and listed here with its cause and what fixes it.

## Quarantined now

None.

## Flakes fixed instead (Phase 0, 30 Nov 2026)

| Test | What failed | Fix |
| --- | --- | --- |
| test_rekordbox_library: a change within the first MB | 1 run in 256 (CI, 25 Nov): it set a random byte to `y`, which was no change when that byte was already `y` | the byte is flipped, so it always changes |
| test_pi: a long stall drops lines and says how many | a thread another test left running could log through the root logger and fill the 5-line queue, upsetting the counts | the test's queue only takes its own thread's lines |
| test_switch_on_joins | 3 CI failures on 27 Nov | already fixed by pinned clocks (e0258a5, 27 Nov) |
