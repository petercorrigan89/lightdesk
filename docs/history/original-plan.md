# Govee Lighting Desk — Project Plan

> Historical: the original plan and the log up to 15 Oct 2026, kept as written. For where things stand now, see the [README](../../README.md). Paths, addresses and hardware below are as they were then: the desk moved to a Raspberry Pi on 18 Oct, and the Bluetooth light bar was replaced by a WLED bar (its code was removed on 5 Nov).

## What this is (for Peter)

A home "lighting desk" for 4 Govee H6006 bulbs. The Lenovo laptop stays at home and drives the bulbs. Your Android phone is the remote. The aim is full customisation and a far better interface than the Govee app. It should be tasteful, not a stage show.

**How to use this file:**
1. Make a new folder for the project and put this file in it.
2. Open Claude Code in that folder.
3. Type: `Read PLAN.md and start Phase 0.`

Claude Code works one phase at a time and stops for your OK between phases.

---

## Working rules for Claude Code

- Peter is not a programmer. Explain every step plainly, and give the *why* before the *what*.
- Never assume. If anything is unclear or missing, stop and ask.
- For any decision, lay out the options with their trade-offs and give a recommendation. Then wait for Peter's answer.
- Work one phase at a time. Do not start the next phase until Peter confirms the current one works on his end.
- Before anything long or heavy, say so and wait for a yes.
- Do not state facts about Govee's API or the bulbs unless you have checked them in the docs or in a test. If unchecked, say "not checked".
- Read Govee's official LAN API documentation before writing bulb code. Do not work from memory.
- Keep anything Peter must paste short, and say exactly where to paste it.
- If your instructions may not match what Peter sees on screen, say so.
- Update the Progress log at the bottom of this file at the end of each phase.

---

## The setup

- **Bulbs:** 4× Govee H6006, all in the living room now (2 sconces, plus 2 bulbs in the one ceiling fixture). The 4th bulb moved from the studio. Each bulb has a "LAN Control" switch in the Govee app, and it must be switched on for every bulb.
- **WiZ bulb:** 1× WiZ colour bulb at 192.168.1.109 (module ESP24_SHRGBC_01, firmware 1.38.0). It answered local Wi-Fi queries on UDP port 38899, so local control looks possible. Whites run 2200–6500K, and the lowest dim level is 10%. Its location and visible control are **not checked**.
- **Light bar:** an LED corner light bar bought second-hand, listed as "Nook Pro Corner Light" (Magic Lantern app). It reports itself as "MELK-OA21" over Bluetooth LE. The laptop can control it using community-documented commands, but its colour order still needs fixing (Phase 1).
- **Lighting desk:** Lenovo ThinkPad T470s (Intel Core i5-6300U, about 12 GB RAM, 76 GB free) running Windows 10 Pro. It will be dedicated to this, stay at home and stay on. Its built-in mic is used for sound reaction.
- **Network:** TP-Link Deco mesh with a single Wi-Fi network, "(home Wi-Fi)" (no separate guest or IoT network in use). The bulbs connect on 2.4 GHz. The Lenovo is on 5 GHz at 192.168.1.118, gateway 192.168.1.1. Deco Device Isolation is switched on but lists no devices; the bulbs and the Lenovo must never be added to it. Windows treats this network as "Public", so it must be switched to Private before Phase 2. Whether bulb discovery works across the two bands is **not checked**; Phase 1 will test it.
- **Music sources:** all of these: a separate speaker, the TV, and the Lenovo itself.
- **Remote:** Peter's Android phone. It opens a web page served by the Lenovo and is pinned to the home screen like an app.
- **Peter's other computer:** MacBook Pro (M1).
- **Users:** mostly Peter. Easy sharing with others is a "nice later", not a requirement.

## The goal

Get everything the bulbs can physically do out of them, with a much better interface.

The Govee app's weak spots, in Peter's words:
- It's clunky to navigate.
- The presets and scenes are poor.
- Even the solid colours are limited.
- Sound mode just strobes, and the phone screen has to stay on.

## Design direction (agreed 15 Oct 2026)
- **Keep it a simple home rig.** It should feel stage-like but stay easy to use. Make the most of the lights Peter already owns. Suggest buying something only when it clearly elevates the result, with the cost stated up front and Peter deciding.
- Model it on a festival/stage lighting rig, scaled for home. Use console ideas: a fixture list ("patch"), groups, looks/cues with fade times, effects/chases, a master fader, and blackout/flash.
- Every light is a generic "fixture" with a driver per brand (Govee LAN, WiZ, WLED, Lamp OS). Adding a brand should never mean a rebuild.
- Fixtures that have pixels (WLED strips, possibly the light bar) are treated as many small lights, so effects can run along them.
- Never rely on colour alone in the UI (Peter is colour blind). Always show colour names and numbers.

## Known limits and unknowns (Phase 1 answers these)

- Each H6006 is believed to show one colour and brightness at a time, with no segments. **Not checked. Confirm in Phase 1.**
- How fast the bulbs accept updates over LAN is **unknown**. That speed sets the ceiling for smooth effects.
- One public report describes an H6006 that only did on/off over LAN. Whether colour and brightness work on Peter's bulbs is **unknown** until tested.
- Govee's cloud API allows about 10 commands per minute per device and 10,000 per day. Use it as a fallback only, never for effects.

## Open decisions (Peter decides; Claude Code presents the options)

1. **Where to build:** DECIDED. Build directly on the Lenovo with Claude Code running there.
2. **Programming language and tools:** DECIDED (15 Oct 2026). Python on the laptop, chosen for its strong audio and maths tools for sound reaction. The phone page is plain web code. Git is used for history and undo. Everything chosen must also run on Linux.
3. **Windows 10 security:** DECIDED (15 Oct 2026). Option A: stay on Windows 10 and enrol in Extended Security Updates. Revisit before October 2027, with Linux as the likely next step, so pick tools that work on both. Background: Windows 10 support ended in October 2025. In June 2026 Microsoft extended consumer Extended Security Updates (ESU) to **12 October 2027**, and enrolment can be free with a Microsoft account. This comes from news reports; Microsoft's own page wasn't checked. The Lenovo's newest installed update is dated 30 Nov 2025, so updates may not be arriving. The T470s's CPU (6th-gen Intel) is **not on Microsoft's Windows 11 supported list**, so a normal upgrade isn't offered. Options to weigh: keep Windows 10 and minimise exposure; force-install Windows 11 (unsupported); or switch the Lenovo to Linux (free, supported updates). The choice affects the tools picked in decision 2.
4. **The 4th bulb:** no longer applies. All 4 Govee bulbs are now in the living room.
5. **Remote access method:** decide in Phase 6.

---

## Phases

### Phase 0 — Setup
- Settle open decisions 3 and 2, in that order (decision 1 is done: build on the Lenovo).
- Set up Git so every change is saved and can be undone. Consider a private online backup.
- Laptop housekeeping: battery conservation mode in Lenovo Vantage, no sleep (including with the lid closed), Wi-Fi power saving off, control when update restarts happen.
- Network: find out which Deco network the bulbs are on and which the Lenovo is on. Give the bulbs and the Lenovo fixed addresses (DHCP reservation) in the Deco app.
- Install only what's needed, explaining each install.
- Confirm LAN Control is on for all 4 bulbs.
- **Done when:** the tools are installed and the project folder is ready.

### Phase 1 — Proof test (the most important phase)
- Find the bulbs on the home network.
- Test on one bulb: on/off, colour, brightness and white temperature.
- Measure how many updates per second the bulb handles smoothly before it lags or drops commands.
- Check whether the bulb fades on its own between commands, since that affects how tight sound reaction can feel.
- Check whether the Govee app, voice assistants or firmware updates override the laptop or switch off LAN Control.
- Side test, after the bulbs: scan Bluetooth for the light bar and see whether it matches a known protocol (Zengge, flux_led or led-ble style). Report whether it looks controllable and roughly how much work it would be. It's optional, and it doesn't block the Govee work.
- **Done when:** Peter has a short report covering what works, what doesn't, and the measured speed.
- **STOP here.** Peter reviews the report before anything else is built, because the results may change the plan.

### Phase 2 — Basic remote
- A phone web page on home Wi-Fi.
- Controls: all 4 bulbs, on/off, a full colour picker, brightness and white temperature.
- Controls work per bulb or as a group.
- Large, touch-friendly controls with an instant response.
- **Done when:** Peter prefers it to the Govee app for everyday use.

### Phase 3 — Looks
- Peter can create, name, save and recall his own colour "looks".
- Fade time between looks is adjustable.
- **Done when:** Peter has saved several looks and switches between them smoothly.

### Phase 4 — Effects engine
- Peter can build his own moving effects ("expressions"), such as slow fades, colour drift, breathing, or chases across the 3 bulbs.
- Every setting is adjustable: colours, speed, intensity and smoothness.
- Peter can save and name his own effects.
- **Done when:** Peter can build an effect from scratch on his phone and save it.

### Phase 5 — Sound reaction
- Listens through the Lenovo's mic. The phone is not involved.
- Peter controls:
  - sensitivity
  - frequency band (bass, mids or highs)
  - attack and release (how fast the light rises and falls)
  - what reacts: brightness, colour or both
  - auto-level, so it works at any volume
- Goal: movement that breathes with the music, not a strobe.
- Music comes from several sources, so the mic is the main input. The Lenovo must be in the room with the music. Check for and turn off mic noise suppression or auto-gain. When music plays from the Lenovo itself, offer an option to listen to that audio directly, which is cleaner.
- **Done when:** it feels musical with Peter's own tracks playing.

### Phase 6 — Anywhere access and reliability
- Settle open decision 5, with security as the priority. Prefer methods that don't expose the Lenovo to the open internet, such as a private device network like Tailscale.
- Note: over plain home Wi-Fi, the phone "app" is a Chrome shortcut. A true full-screen app needs HTTPS, which may fit in here.
- The app starts automatically when the Lenovo boots, and recovers after restarts or Wi-Fi drops.
- **Done when:** Peter controls the lights away from home, and everything survives a restart without him touching it.

### Ideas parked for later (not commitments)
- **Style pass (agreed: do this once the main screens exist, after Phase 4 or 5).** Peter wants it fun and whimsical, not generic AI-looking. Concepts are in web/concepts/: A = stage console, B = night garden lanterns, C = festival poster (Peter disliked C). Keep page structure and styling separate so restyling is easy.
- WLED pixel strips (needs new hardware: an ESP32 board plus an addressable strip). This is the route to a true stage-style pixel look.
- **Light bar as pixels (parked 15 Oct 2026, revisit after Phase 5):** the bar plays ~97 built-in moving multi-colour patterns (found with web/tools/bar.html), so its strip is almost certainly addressable. But its controller has no known per-LED command, and the Magic Lantern app has no custom-colour patterns. Plan: swap the controller for an ESP32 running WLED. Before buying, Peter is to send photos of the power adapter label (voltage/amps), the controller-to-strip wires (labels), and any printing on the strip (e.g. WS2812B). Ask whether he has a spare ESP32 (not his lamps) and can solder; a ready-made WLED controller with screw terminals avoids soldering. Effects should run along the bar left to right as you face the TV.
- Peter's ESP32 lamps: integrate only if their existing program already accepts commands. Never erase or reflash them.
- Optionally accept Art-Net/sACN input, so real stage software (e.g. QLC+) could drive the rig.
- **Move to a Raspberry Pi (Peter's plan, 15 Oct 2026):** replace the ThinkPad with a Pi 5 that lives by the receiver: always on, silent, about 5 W. Everything used runs on Linux (Python, FastAPI, numpy, bleak/BlueZ for the bar, soundcard via PipeWire for the USB line-in, Tailscale). To do: a systemd service instead of the Task Scheduler/VBS start, then test on the Pi before switching. Get the official 27 W power supply, the active cooler, and an NVMe SSD or a good A2 SD card.
- Schedules, such as a sunrise wake-up or a wind-down in the evening
- Control from the Launchkey Mini or from Bitwig
- An easy way for other people to install it

---

## Progress log
(Claude Code fills this in at the end of each phase.)

**Phase 0 — complete (15 Oct 2026)**
- Decisions: 3 = option A (Windows 10 + ESU to Oct 2027, ESU enrolled); 2 = Python.
- Windows: the October 2026 update (KB5126657) is installed and confirmed.
- Tools: Python 3.14.7 and Git 2.55 installed via winget. Git is set up in this folder (branch `main`). The project's Python environment is `.venv`.
- Network: a single Deco Wi-Fi network. Addresses are reserved for all 4 bulbs and the Lenovo (192.168.1.118). LAN Control is on for all 4 bulbs.
- Laptop: never sleeps when plugged in. Closing the lid does nothing when plugged in (and sleeps on battery). Lenovo Vantage is installed, with the battery charge threshold set to 75–80%.
- Carried forward: switch the Windows network profile from Public to Private (before Phase 2).

**Phase 1 — complete, waiting for Peter's review (15 Oct 2026)**
- Report: docs/phase1-report.md. Technical notes: docs/govee-lan-api.md. Light list: bulbs.json. Test scripts: tools/.
- 6 lights, all controllable from the laptop with no cloud:
  - 4× Govee H6006 (LAN). Whites 2700–6500K. Comfortable at 10 updates/s per bulb, ceiling 20.
  - 1× WiZ "Kitchen island" (local UDP, community-documented). Whites 2200–6500K, minimum 10%. Acknowledged every command up to 50/s.
  - 1× MELK-OA21 light bar (Bluetooth LE, community-documented). Channel order is GBR (fixed in code). Breathing is smooth at 10–20/s.
- Peter confirmed every visible test by eye. Colour checks use same/different questions and phone photos (Peter is colour blind).
- Brands tint the same colour slightly differently; per-light colour correction is an option for later.
- Next: Peter reviews the report and OKs Phase 2. Before Phase 2, switch the Windows network profile to Private.

**Phase 2 — complete (15 Oct 2026): Peter says it is "way better than Govee" and works as expected**
- To run it: `.venv\Scripts\python.exe -m lightdesk` (or the "lightdesk" entry in .claude/launch.json). Phone address: http://192.168.1.118:8000. There's a Chrome shortcut on Peter's home screen; a full "Install" needs https (Phase 6).
- Code: lightdesk/ (drivers per brand, a desk with one rate-limited sender per light, a FastAPI + WebSocket server) and web/ (dark phone page: groups, colour wheel with names, whites 2200–6500K, master, per-light cards).
- Windows: network profile set to Private. Peter changed the firewall so python.exe is allowed on Private and disabled on Public.
- Style pass deferred until the main screens exist (concepts in web/concepts/).
- The server only runs while started by hand or by Claude's session. Autostart is Phase 6, and can be brought forward if needed.
- Done when Peter prefers it to the Govee app for everyday use.

**Auto-start (brought forward from Phase 6, 15 Oct 2026)**
- Task Scheduler task "Lighting Desk" runs scripts/start-hidden.vbs when Peter signs in. It starts the desk with no window and restarts it 5 s after it stops (tested by killing the process).
- Logs: logs/lightdesk.log (not saved in Git). After a code change, restart with: Stop-ScheduledTask "Lighting Desk"; Start-ScheduledTask "Lighting Desk".
- Gap: after a reboot it only starts once Peter signs in to Windows. Phase 6 will close this (auto sign-in, or a start-at-boot task that needs Peter's password, which is his to set up).

**Phase 3 — looks built (15 Oct 2026)**
- Looks are saved in looks.json, with per-look fades (smoothstep crossfade), a quick fade override, and press-and-hold to edit, re-save, reorder or delete.
- Peter: "Works well". A red-to-green fade brightens in its last second on all lights. Three tests failed to find a cause, so it's accepted as a quirk (docs/govee-lan-api.md).
- Lesson: the desk's state is lost on restart (the bar comes back as an assumed warm white, and Govee "candle" reads back as a colour). Saving the desk state to disk is worth doing (Phase 6 reliability, or sooner).

**Phase 4 — complete (15 Oct 2026): Peter built and saved an effect**
- 38 presets in 8 categories (incl. Barely there, High energy), 31 palettes, unlimited colours, a live builder, create from scratch, and save/edit/rename/delete for your own effects (effects.json).
- Calm/Lively/Party energy. Party is capped at 3 flashes/s (simulated check). Design notes and sources: docs/effects-design.md.
- Room order (confirmed): left sconce, right sconce, light bar (under the TV, left to right), ceiling 1, ceiling 2, kitchen.

**Phase 5 — complete (15 Oct 2026): sound reaction**
- Microphone: Windows had it muted (Peter unmuted it). Readings are similar with the lid open and closed, so closed is fine. The laptop's own audio is used automatically when music plays on it.
- First attempt (smoothed intensity, timer/bar-based colour) felt flat. Measured: intensity barely moved, and accents were about 3%. Replaced by the **Show engine** (lightdesk/show.py, beats.py, audio.py). It has a predictive beat tracker, reads song structure per bar (quiet/groove/build/peak/breakdown/silence), takes colours from the music's harmony (chroma), and each light's brightness follows its own part of the sound. There are no timers.
- **React to music** is room-wide: vibes (Ambient, Chill, Groove, Party, Hype) apply to any preset or custom effect, using its colours. Vibes are editable and saved (vibes.json). Listen to takes any mix of bass/mids/highs, shared round the room or mixed.
- Peter: "All three levels shared around the room definitely feels like the music is driving it."
- Possible follow-ups: fine-tune each light's beat lead by eye; save the desk state across restarts; the bar's built-in patterns as an option; WLED conversion of the bar (parked).

**Phase 6 — in progress (15 Oct 2026)**
- State saving: state.json (lights, master, running effect, music vibe) is restored at start. Not saved in Git.
- Tailscale installed (on the laptop, Peter's account). `tailscale serve --bg 8000` serves the remote at the laptop's Tailscale name (tailnet only, nothing exposed to the internet). The page uses wss on https.
- Done: Tailscale on Peter's phone (an away-from-home test is still pending, since mobile signal at home is too weak). Wi-Fi power saving is off.
- Automatic sign-in on the laptop was set up so the desk comes back after a reboot.
- **Restart test passed (18:37):** it signed in by itself, and within ~10 s the desk started, restored settings, resumed "Velvet bloom · Chill", the bar reconnected, and the secure address served the page.
- Still open: control from away from home (real-world test), and a Wi-Fi drop test (optional).
- Wi-Fi drop test passed (Peter: "perfect, no problem").
- Shows: lights now follow the hits (each part of the music compared with its own recent level), so loud, dense songs no longer sit flat. Simulated Hype on a loud song now moves about 16-62% (it was 56-59%).
- Left in Phase 6: a real away-from-home test from Peter's phone.

**Show engine, pro-rig round (15 Oct 2026)**
- Researched pro lighting practice (docs/lighting-pros.md). Built light roles (bass wobble, snare, wash), restraint, proper drops, symmetry patterns, dark colour changes, palette schemes, early timing, and per-vibe characters.
- Tune the vibes previews until Save. Groove and Hype were reset after unintended slider saves.
- Peter's rule for sound-reactive modes: every light reacts to the sound, including the kitchen ("if they're reacting to sound, I want it reacting to sound"). No special one-bulb accent role.
- Still open: Phase 6 away-from-home test; the style pass; the optional WLED light bar.

**Phone redesign and the room plan (15 Oct 2026)**
- Phone page now has four bottom tabs: Now, Lights, Effects, Looks. Vibes live on Now. Builder, tuner and room editor open as full-screen panels.
- Style direction chosen: concept G (lighting-plan line work and a cue sheet), with the Atkinson Hyperlegible typeface ("Clear"). Peter: the system fonts and stock app look feel "vibe coded"; aim for something that looks designed. Restyling all four tabs is still to do.
- Room plan (room.json): room size, furniture and where each light really is, with the TV wall at the top so left and right match the room. Edited on the phone (Now → Your room → Edit room). Shown live on Now, with the light each fitting casts on the floor.
- Show patterns now come from the plan: ping-pong by left and right, mirrors by distance from the middle line, centre-out by distance from the middle of the room, sweeps left to right across the real room. With no plan, it falls back to the room order.

**Research and audit (15 Oct 2026, evening)**
- Lighting research written up in docs/lighting-knowledge.md: design craft, perception, colour and emotion, home and theatre lighting, immersive art, safety, and an ideas backlog for this rig.
- Code audit fixes: a light's sender can no longer die on a failed send; one bad phone message no longer drops the connection; saved files with unknown fields load instead of crashing startup; regular updates leave out the effects list (about 41 KB down to 5 KB, twice a second); the flash guard now covers classic effects and saturated-red flashes; the light bar no longer floods the log while reconnecting.
- Noted, not changed: no login on the phone page (home network and tailnet only); requirements.txt is Windows-specific (the Pi move needs a Linux list); old hidden music controls remain in the builder; Layout.png (Peter's drawing) is untracked.
