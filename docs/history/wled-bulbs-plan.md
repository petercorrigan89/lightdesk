# WLED bulbs: plan (21 Nov 2026)

> Built and merged 22 Nov 2026 (`WledBulb` in lightdesk/drivers.py). Kept as the record of why the bulbs work as they do.

## Summary

- The nine new bulbs get their own proper bulb mode in the desk.
  - Whites use the bulbs' real white LEDs, with the warm/cool mix set to match the look.
  - Colours use the colour LEDs.
  - Pastel colours borrow some white, the same way the WiZ island light does today.
- The light bar keeps working exactly as it does now.
  - One place decides "strip or bulb": a light with a pixel count in lights.json is a strip; a light without one is a bulb.
  - Every check that today means "is this the light bar?" asks "is this a strip?" instead, so bulbs never get bar-only behaviour.
- Speed is the same as the bar.
  - Colours go over the network the same fast way the bar uses (DDP), with an extra channel for white.
  - On/off and the warm/cool mix go by a small, slower web message, sent only when they change.
- **Power safety:** the driver itself caps how hard a bulb can be driven. All five LED channels can never be at full together.
- **If the desk stops:** after about 2.5 seconds each bulb falls back to its own simple state.
  - If the desk last had the bulb off, it stays off.
  - Otherwise it shows plain warm white.
  - Turning it off and on at the wall also gives warm white.
- **Moving addresses:** bulbs are found again by their hardware ID (MAC), like the bar.
- **Interim option:** not worth it. Driving the bulbs today as one-pixel "light bars" would put them through bar-only behaviour, with whites from the colour LEDs or one fixed white, and no power cap. The proper version is one build session.
- **Decisions needed:** two, at the end.

---

## What the live check found

Bulb at .125 (hall2's new bulb), read-only:

- WLED 0.15.0, ESP32-C3, Wi-Fi signal −73 dBm. That's on the weak side: expect the odd lost packet.
- One LED, type 45, i.e. 5-channel PWM: red, green, blue, warm white, cool white.
  - `rgbw: true`, `cct` capable, auto-white set to **None**.
  - The power limiter (maxpwr 850 mA) doesn't apply to this LED type, so **nothing on the bulb stops overdriving**. The desk must enforce it.
- Live (realtime) settings:
  - realtime on
  - timeout 25, which means 2.5 s
  - no gamma on realtime data (`no-gc: true`), as the desk expects
  - DDP and UDP port 21324 open
- Own state: currently off. Boot default is on, full brightness, white channel only, CCT 60 (warm-ish).

Pi config facts that matter:

- addresses.json has saved addresses for `hall1`, `sconceR` and `hall2`. They point at the old Govee IPs and **override lights.json**, so they must be removed when the bulbs go in.
- Fixtures already exist:
  - `sofa`: ring of ceiling1, ceiling3, ceiling2
  - `islandlight`: line of island, island2
  - They stay as they are.

## (a) Bulb mode and protocol

**Choice: DDP with RGBW pixels for colour, plus the JSON API only for on/off and the white temperature (CCT), sent on change.**

| Option | Speed | White channel | CCT | When the desk stops | Verdict |
|---|---|---|---|---|---|
| DDP, RGBW pixel type | Fast (UDP, a few ms; same path as the bar) | Yes (4th byte) | No, set separately | Bulb's own state after 2.5 s | **Use for colour/white level** |
| JSON API `/json/state` (HTTP) | Slow and uneven on a C3 with a weak signal (tens to hundreds of ms, the occasional stall) | Yes | Yes (`seg.cct`) | Stays on the last state | Use only for on/off and CCT, on change |
| WLED UDP realtime (DRGBW, port 21324) | Fast | Yes | No | Same timeout as DDP | No gain over DDP, and it adds a second packet format |

- **Latency:** DDP is the same path as the bar, so beat-synced looks stay tight. HTTP would lag and stutter on music cues.
- **Keepalive:** the bulb's realtime timeout is 2.5 s.
  - The driver re-sends the last frame every 1 s, as the bar does.
  - That rides over the weak signal and keeps the bulb from timing out mid-look.
- **After the desk stops:** realtime ends after 2.5 s and the bulb shows its own state.
  - The desk keeps that own state in step for on/off: a desk "off" also sends `{"on": false}`, so a stopped desk never leaves a bulb lit.
  - A desk "on" sends `{"on": true}` with plain warm white as the fallback look.
- **CCT detail (one unknown, tested first):**
  - In WLED 0.15 the white temperature is applied while effects render. During realtime it may stay frozen at whatever was set before.
  - The likely fix is turning on the bulb's **"Use main segment only"** realtime setting, so CCT updates apply live.
  - Build step 1 tests this on one bulb at a dim level.
  - If CCT still won't follow live, whites send a fresh realtime frame right after the CCT change. If even that fails, I stop and report rather than build a workaround.
- **Colour mapping in the bulb driver:**
  - **White looks** (kelvin set): white channel = level; CCT mapped from kelvin across the bulb's range (estimate: 2700–6500 K, warm = 0); colour channels off.
  - **Colour looks:** RGB from the look. The colour's white part moves onto the white LEDs using the same `with_warm_base` helper the WiZ driver uses. That's one shared rule, not a second copy.
  - **Low levels:** the white LEDs stay in use down to 1% (8-bit steps). No Govee-style "colour LEDs below 20%" trick, because these bulbs have real white at low levels.

## (b) Strip vs bulb: one decider

- The `WledDriver` class becomes the shared WLED base. It keeps the parts both kinds need:
  - health check on `/json/info`
  - power info
  - MAC finding
  - keepalive
- `WledStrip`: today's bar behaviour, moved over unchanged (pixels, fps, reverse, white point, dithering, power knee, frames).
- `WledBulb`: the new bulb mode. It's sent with `apply()` like Govee and WiZ, one colour per light.
- **The decider:** the factory in `desk.py` makes a strip when lights.json gives `pixels`, and a bulb otherwise.
  - On its first health check the driver compares that with `/json/info` (LED count, white channel).
  - If they disagree it logs a warning. It doesn't switch modes, so there's no second decider.
- **Retired:** every `isinstance(drv, WledDriver)` that means "the bar" becomes `WledStrip`. That covers the following, so bulbs stay out of the bar logic (the engine's `fine`/"the bar's LEDs" list, bar slew, accent ring):
  - `_bar_frame`, `_from_frame`, `_faded_frame`, the frame sender
  - `set_white_point`
  - the `fine` list
  - set_mode frames
- Checks that really mean "any WLED device" stay on the base class: missing-light finding and relocate.
- The bar (.123, WLED 16.0.1, 108 pixels) takes the strip path with identical code. Its existing tests must pass untouched.

## (c) Power safety (enforced in the driver)

- The last step before every packet, in `WledBulb`, caps total drive at **2 channels' worth**.
  - "Channels' worth" means (R + G + B + W) ÷ 255.
  - If a frame goes over, all its channels are scaled down together, so the colour keeps its look and only gets dimmer.
- Examples:
  - full white = 1 channel
  - pure yellow = 2
  - white plus a full colour channel = 2
  - the theoretical all-on = 4, which is never sent
- WLED splits the single white value between the warm and cool LEDs (they add up to the white value; they don't double it). The cap therefore also covers the five physical channels.
- Tests assert that no frame from any input ever exceeds the cap or has all channels at 255.
- The boot default (white only, full) is a single channel and is safe as it is.

## (d) lights.json

- Each entry keeps its `id`, `name` and `room`, and becomes `driver: "wled"`, `ip`, `mac`.
  - No `pixels` key, so they're bulbs.
  - The Govee `device`/`sku` keys and the WiZ `module` key are dropped.
- Groups and fixtures are unchanged.

| id | IP | MAC |
|---|---|---|
| hall2 | .125 | …7540 |
| ceiling3 | .126 | …6978 |
| sconceR | .127 | …76fc |
| ceiling2 | .128 | …84fc |
| sconceL | .129 | …8fb8 |
| ceiling1 | .130 | …6bac |
| hall1 | .131 | …7b78 |
| island | .132 | …7244 (was WiZ) |
| island2 | .133 | …8444 |

- Full MACs get confirmed from each bulb's `/json/info` when the file is written.
- addresses.json: the stale `hall1`, `sconceR` and `hall2` entries get deleted at the same time.
- On the Pi this is a rollout step. The branch only changes the repo's example config and tests.

## (e) room.json (from the Pi's copy; fixture centres kept, only offsets change)

The axes are: TV wall = small y, DJ wall = large x, back art wall = large y.

**Ceiling fixture**

- Centre = average of today's three positions = (2.837, 1.313). It keeps today's ~6 cm offset.

| id | x | y | faces |
|---|---|---|---|
| ceiling1 | 2.837 | 1.253 | TV wall |
| ceiling2 | 2.897 | 1.313 | DJ wall |
| ceiling3 | 2.837 | 1.373 | back wall |

- That's three spots a quarter turn apart, not a perfect third. It matches how you described them.
- The ring order is still a valid ring.

**Kitchen fixture**

- Centre y = 3.031 stays. The two bulbs swap.

| id | x | y | faces |
|---|---|---|---|
| island | 0.38 | 2.971 | TV |
| island2 | 0.38 | 3.091 | back |

## (f) Finding bulbs again by MAC

- `find_wled(mac)` already works for any WLED device. The bulb's `/json/info` reports `mac`, and `norm_mac` handles the case.
- **Change:** with ten WLED devices, one lost-light sweep should look for every missing MAC at once.
  - Today each search probes all 254 addresses.
  - `find_wled` will take a set of MACs and return each one's address.
  - Found addresses still go to addresses.json and stay throttled as now.
- The startup readback (`_read_initial_states`) also reads bulbs' `/json/state` for on/off, as it does for Govee and WiZ.
  - A bulb that doesn't answer is marked offline the same way.

## (g) Phone app

- No driver assumptions found. The app shows each light as `[on, level, #rrggbb]` and draws pixels only for lights that send a pixel list.
- Bulbs report like Govee/WiZ did, so **no app change**.
- After deploy, check the room plan shows the nine as plain lights in their new spots.

## (h) Tests and rollout

**Tests**

- Bulb mapping:
  - whites → W + CCT
  - colours → RGB, with the white part moved to W
  - off → zeros plus `on:false`
- The power cap across a sweep of inputs.
- DDP RGBW packet: data type `0x1B`, 4 bytes per pixel.
- Strip/bulb decision, and the info-mismatch warning.
- Desk:
  - bulbs aren't in `fine`
  - bulbs are sent with `apply`
  - relocate by MAC finds several at once
- The bar's existing tests unchanged.
- Full suite run quietly (failures and the total only).

**Rollout** (after the build is reviewed and merged)

1. Dim test on one bulb: CCT follows live, the cap holds, and the fallback after the desk stops is correct.
2. Turn on "Use main segment only" on all nine bulbs, if step 1 shows it's needed.
3. Back up the Pi's lights.json, room.json and addresses.json, then write the new ones.
4. Deploy with `scripts\pi\pi-deploy.ps1`.
5. Eyes-on check for Peter, using brightness and on/off differences only:
   - each bulb in turn lights in the right spot
   - the ceiling fixture turns TV → DJ → back
   - the kitchen bulbs go TV → back
6. Unplug the Govees afterwards (resale is his).

## (i) Interim option: one-pixel strips today

- Possible with config only: `driver: wled, pixels: 1`, and auto-white set to "Accurate" on each bulb. But it's worse in every way that matters:
  - **Bar-only behaviour applies.** All nine join the engine's "bar" list, so they get the bar's fades, chases and slew. Looks built for the bulbs' fixtures and rooms would treat them as part of the TV bar.
  - **Whites:**
    - Either from the colour LEDs (auto-white off), which is the Govee problem again,
    - or Accurate auto-white, with one fixed white temperature per bulb. Looks can't move warm ↔ cool.
  - **No power cap** fitted to these bulbs. Only the desk's bar power knee applies, and that reads a limit the bulb doesn't use.
  - It needs Pi config edits that would be undone a day later.
- **Verdict:** not worth it. Leave the Govees running until the proper build deploys.

## Decisions needed

1. **Fallback when the desk stops.** DECIDED by Peter (21 Nov): warm white. My pick was: plain warm white, or off if the desk had the bulb off. The alternative is holding the last colour, but a desk crash mid-blackout would then leave the room dark.
2. **Power cap at 2 channels' worth.** DECIDED by Peter (21 Nov): yes, 2. Pure colours and white-plus-colour stay at full brightness, and anything brighter dims a bit. A lower cap (1.5) runs cooler but dims yellows and pinks, which are two-channel colours.
