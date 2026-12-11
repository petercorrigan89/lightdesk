# The documents

When a document and the code disagree, the code wins. Documents under **Design records** and **History** are kept as they
were written, with a note at the top saying what has changed since.

## Rules and ways of working

- [../CLAUDE.md](../CLAUDE.md): the short rulebook for every session working in this repo.
- [adr/](adr/README.md): the decision notes behind each rule, and what checks it.
- [definition-of-done.md](definition-of-done.md): the one-page template to fill in before any piece of work starts.
- [done/](done/): the filled-in definitions of done, one per piece of work, named by phase and order.
- [project-facts.md](project-facts.md): addresses, devices, numbers, gotchas and open bugs.
- [salvage.md](salvage.md): parked branches kept for later phases. Never merge them blind.
- [quarantine.md](quarantine.md): tests skipped for now, each with its cause and what fixes it.

## Start here

- [architecture.md](architecture.md): how the desk is put together, and why.
- [operations.md](operations.md): the machines, everyday jobs, deploying and backups.
- [../tests/README.md](../tests/README.md): what each test covers.
- [../app/README.md](../app/README.md): the phone app.

## Research (still in force: the code refers to these)

- [research/lighting-knowledge.md](research/lighting-knowledge.md): design craft, perception, colour and emotion.
- [research/lighting-pros.md](research/lighting-pros.md): what professional lighting designers do.
- [research/light-and-colour-research.html](research/light-and-colour-research.html): whites, warmth and time of day.
- [research/dimmer-curve.md](research/dimmer-curve.md): the faders' perceptual dimmer curve, with what each light is sent.

## Reference

- [reference/light-health.md](reference/light-health.md): lights that keep dropping off or go missing: the phone flag, the email, the journal.
- [reference/pi-onto-main.md](reference/pi-onto-main.md): the once-only steps that put the Pi on main and install the watchdog's service file.
- [reference/pi-watchdog.md](reference/pi-watchdog.md): the desk's watchdog on the Pi, and what a restart looks like on the lights.
- [reference/room-and-lights-source.md](reference/room-and-lights-source.md): who writes `room.json` and `lights.json`, the drift, and the one-source design.
- [reference/line-in-setup.md](reference/line-in-setup.md): connecting the receiver's TAPE OUT to the sound adapter.
- [reference/safe-deploys.md](reference/safe-deploys.md): how code reaches the Pi, the switch back, and the one-time cut-over.
- [reference/virtual-room.md](reference/virtual-room.md): the living room on screen, lit by the real desk on fake lights, for demos.

## Design records (built: the code is now the reference)

- [design/rebuild-plan.html](design/rebuild-plan.html): the plan behind the engine as it is today.
- [design/listening-plan.html](design/listening-plan.html): how the desk listens to music.
- [design/house-auto-plan.md](design/house-auto-plan.md): how the house came to run itself.
- [design/lighting-design.html](design/lighting-design.html): the room rig design approved on 16 Oct 2026.
- [design/effects-design.md](design/effects-design.md): principles for effects.
- [design/app-prototype/desk-prototype-v5.html](design/app-prototype/desk-prototype-v5.html): the design the app was built from.

## History (kept for the record: nothing depends on these)

- [history/audit-2026-11.md](history/audit-2026-11.md): the full review of 4 Nov 2026, with its suggestions.
- [history/original-plan.md](history/original-plan.md): the original plan and phase-by-phase log, up to 15 Oct 2026.
- [history/wled-bulbs-plan.md](history/wled-bulbs-plan.md): the plan the WLED bulbs were built from, 21 Nov 2026.
- [history/step3-director-plan.md](history/step3-director-plan.md): the plan for rebuild step 3, the director.
- [history/step3-handover.md](history/step3-handover.md): the handover for step 3 chunks D and E.
- [history/phase1-report.md](history/phase1-report.md): the first measurements of how fast each light can go.
- [history/desk-guide.html](history/desk-guide.html): the user guide from 16 Oct 2026, before the rebuild and the app.
- [history/ui-directions.html](history/ui-directions.html), [history/ui-round-two.html](history/ui-round-two.html): the
  design rounds before the prototype.
- [history/web-concepts/](history/web-concepts/): the first style concepts for the web page, 15 Oct 2026.
