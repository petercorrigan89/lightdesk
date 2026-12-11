# Phase 1 report: can the laptop drive the bulbs?

> Historical: the first measurements, 15 Oct 2026, on the laptop. The speed figures are still the basis of each driver's rate. The Magic Lantern Bluetooth bar described here has been retired and replaced by a WLED bar; its code was removed on 5 Nov 2026.

**Short answer: yes, fully.** Every basic control works over your home Wi-Fi, directly from the
laptop, with no Govee cloud involved. The bulbs are fast enough for smooth effects and
"breathing" sound reaction.

Tested 15 Oct 2026 on all 4 H6006 bulbs (firmware 1.01.25), using Govee's official LAN guide.

## What works
| Feature | Result |
|---|---|
| Finding the bulbs on the network | ✅ All 4 found every time, across the Deco's 2.4 and 5 GHz bands |
| Asking a bulb for its current state | ✅ Every bulb answers |
| On / off | ✅ |
| Brightness 1–100% | ✅ |
| Colour (any red/green/blue mix) | ✅ Strong colours, soft colours and dim colours all work |
| White temperature | ✅ Works, but only from **2700K to 6500K** (see below) |
| Driving all 4 bulbs at once | ✅ No slowdown compared with one bulb |

## Limits found
- **Whites only go from 2700K (warm) to 6500K (daylight).** Govee's guide says 2000K–9000K,
  but these bulbs quietly cap at 2700K and 6500K. Something warmer, like candlelight, can probably
  be made from colour instead. Not checked yet; worth trying in Phase 2.
- **The lowest brightness (1%) is still fairly bright.** It's not a true "night-light" dim. Mixing
  in deep colours may help get lower. Not checked yet.
- **Each bulb is one colour at a time.** The guide gives no way to control parts of a bulb
  separately, so a single bulb can't show two colours at once.
- **Every change has a short built-in fade.** That makes effects look smooth, but it also means
  there's no hard "snap" or strobe. That suits the "tasteful, not a stage show" goal.

## Speed (the number that limits effects)
| Updates per second, per bulb | Result |
|---|---|
| 2 – 10 | ✅ Keeps up perfectly |
| 20 | ✅ Keeps up, about 0.1 s behind (not noticeable) |
| 30 | ⚠️ Falls 0.3–0.6 s behind, but nothing lost |
| 50 and more | ❌ Commands get lost |

**By eye:** a slow brightness "breath" looked smooth at 5, 10 and 20 updates per second, with nothing
steppy. You slightly preferred 20.

**What this means for the plan:**
- **Effects (Phase 4):** plenty of headroom. Use about 10 updates per second normally, and up to 20
  when it helps smoothness.
- **Sound reaction (Phase 5):** the light can follow the music within about a tenth of a second.
  That suits "breathing with the music" well. It won't do tight, beat-by-beat strobing, which you
  didn't want anyway.
- **Govee's cloud is not needed** for anything so far.

## Bulb names (saved in bulbs.json)
| Name | Address |
|---|---|
| Ceiling 1 | 192.168.1.100 |
| Left sconce | 192.168.1.104 |
| Right sconce | 192.168.1.105 |
| Ceiling 2 | 192.168.1.113 |

## Light bar (Magic Lantern), side test
**Controllable from the laptop over Bluetooth.** The bar calls itself **"MELK-OA21"**. That's a
well-known family of Bluetooth light controllers, and hobbyists have already worked out how to drive
them. The commands come from the free btledstrip project, not from any official manual.

| Feature | Result |
|---|---|
| On / off | ✅ |
| Colour changes | ✅ Changes happen, but **the colours come out wrong**: yellow showed as purple or teal |
| Brightness | ✅ |
| Breathing at 10 and 20 updates per second | ✅ Smooth in both rounds |

**Fixed:** the colours were scrambled, and that's now corrected (see below).

Other things to know:
- **Bluetooth only reaches about one room.** The bar has to stay near the laptop.
- **One connection at a time.** While the laptop is connected, the Magic Lantern app probably can't
  connect. Not checked.

## WiZ bulb ("Kitchen island"), side test
**Controllable from the laptop over Wi-Fi.** WiZ's local commands aren't officially documented, so
these follow the community pywizlight project.

| Feature | Result |
|---|---|
| On / off, brightness 10–100% | ✅ (10% is its lowest) |
| Colour | ✅ Matches the Govee bulbs closely; yellows and greens lean slightly different |
| White temperature | ✅ 2200K–6500K, a little warmer at the bottom than the Govee bulbs |
| Speed | ✅ Acknowledged every command up to 50 per second, and always landed on the last one |

Unlike Govee, the WiZ bulb **confirms every command it receives**. Its status replies
occasionally go missing (3 out of 11), so the app shouldn't rely on them.

## Light bar colour order: fixed
Photos of the bar showed it's wired **green, blue, red** instead of red, green, blue. The code now
reorders colours for it, and a side-by-side check matched the sconce and the WiZ bulb.

## Other devices nearby
The scan also found Peter's six Govee **H5083 smart plugs**, plus an **H6110** light strip that
isn't Peter's (probably a neighbour's). We'll leave the H6110 alone. The plugs could be added later
if that's useful (not checked).

## Plan changes to consider
1. White range: design the controls around 2700K–6500K, and test colour-based warmer whites in Phase 2.
2. The light bar and the WiZ bulb both join as lights, so there are 6 in total.
3. Brands show slightly different tints for the same colour. Per-light colour correction is an option for later.
4. Nothing else in the plan needs to change. Phase 2 can go ahead as written.

## Govee real-time ("razer") mode: tested 15 Oct 2026, no gain
Govee's hidden real-time mode (the one its music-sync apps use) is said to skip the bulbs' built-in fade.
On Ceiling 1 (H6006), the bulb followed bright/dark steps sent in that mode, but to Peter's eye they looked
about the same as normal commands: the same soft change, no sharper snap. The bulb's own status report
doesn't reflect the mode. Conclusion: no benefit for these bulbs; the show keeps using normal commands.
Test script: tools/govee_realtime_test.py (compares the two side by side on one bulb, others off).
