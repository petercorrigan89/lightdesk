# The virtual room

Peter's living room on screen, lit by the real desk to real music, so a new idea for how the lights answer the music
can be shown and compared without his lights (his suggestion, 9 Nov 2026). What it shows is what the desk would send
the room: it runs the same `lightdesk` code the Pi runs, on fake lights.

> A screen can't show the bulbs' real colour and brightness. This shows timing, movement and how the room plays
> together; the final judgement stays on the real lights. (The page says so too.)

## Starting it

```bash
powershell -File scripts\virtual-room.ps1
```

It prints what it is doing and the address to open (`http://127.0.0.1:8766/`), and opens it. Leave the window open
while using it; closing it stops everything. Options:

| Option | What it does |
|---|---|
| `-Song <files>` | Add these music files to the song list when the page opens: one, several (`-Song a.mp3,b.mp3,c.flac`) or a wildcard (`-Song "C:\Music\*.mp3"`) |
| `-Design <folder>` | Keep the vine and wall photos in this folder instead (for checks that must not touch Peter's design) |
| `-B git:main` | Start with a second desk beside it (also `git:<branch or commit>`, or `path:<a session's folder>`) |
| `-Offline` | Use this repository's settings files instead of the Pi's backup |
| `-Port <n>` | Another port (default 8766) |
| `-NoBrowser` | Don't open the page |

## Using it

- **Music.** *Choose songs* picks one or several at once (Ctrl-click or Shift-click in the file window; MP3, M4A,
  WAV, FLAC: anything Windows plays). Each is prepared once (sent to the server and decoded there by Windows with
  `tools/listening_check/decode.py`, as the scorecard reads songs, one at a time, and kept by the server) and goes into the song list under the transport; the first is loaded, ready for *Play*. Click a song in the
  list to play it; *Next* and *Previous* step through the list (wrapping round), playing straight on if music was
  playing. The one loaded is marked with a triangle, bold text and a bright left edge (not colour alone); *Remove*
  takes a song off. Switching is instant: the server already has every song's sound, the desks load it from its file,
  and the page keeps the one playing and its two neighbours ready (about 100 MB each in the browser; the rest are
  fetched from the server in well under a second). The list and the song loaded outlive a page reload and a
  server restart (`%LOCALAPPDATA%\LightDesk\virtual-room\songs\list.json`; the files themselves aren't needed again).
  *Hide list* folds it away. Or *Live*: the desk
  hears whatever plays on this laptop, as the desk's listener does (its "laptop audio" source; mono, so the stereo
  features stay at zero).
- **The vibe playing (Music).** Under *Vibe*: the vibe playing (Auto's choice when on Auto, said so) with its seven
  dials (Contrast, Pulse, Motion, Colour, Darkness, Attack, Fade) and the light bar and room patterns it may use.
  Moving a dial is heard on the song at once (the desk's own `try_vibe`, as the phone app shapes a vibe) and kept when
  let go (`save_vibe`), on this room's desk only. A dial or pattern changed from the built-in is bold with a bar
  beside it and says so ("changed; built-in 80%", "added", "taken off"). *Reset <vibe>* puts a built-in back.
  *Save <vibe>'s changes to the house* is the only thing that reaches the Pi. The vibe is locked in when he starts
  shaping it (Auto moving on to another vibe doesn't change which one is sent), and the button is only on while there
  are changes. Pressed, it asks "Send Groove's changes to the Pi?" listing each one (dials from and to, patterns added or
  taken off). The server then reads the Pi's own settings for that vibe and sends them back with only those changes on
  top (the phone app's `vibe_save`, to `LIGHTDESK_PI`, default `desk_cable`:8000 from `house.json`), so nothing he didn't touch is
  pinned. The page says whether it got there; a desk that answers without saving it counts as not saved. Only this
  page can send it (JSON from the room's own address; a form or another site is refused).
- **Controls.** Mode (Living, Theatre and its scene, Music), the look (every white and palette, Peter's own included),
  vibe, freedom, palette flow, excitement, background and brightness. They are the app's own messages to the desk.
  *Time of day* sets the desk's clock (for Follows the sun, Firelight's burn and the late-night colours); *The house
  decides* is off by default so a demo shows only what was chosen.
- **Compare.** *Second desk beside it* runs another version on the same music: a branch, the main version, another
  session's folder (with its uncommitted changes), or this copy again to try different settings. *Controls change*
  sends a control to both desks or to one. A second desk starts with every control both desks have been given.
- **Words.** *Levels and colours in words* puts each light's level and colour name beside it and in a table under the
  room (a fitting with several bulbs lists each bulb by name; each lamp has its own) (Peter is colour blind: nothing relies on colour alone). Level is the light the light gives as a share of its
  most in that colour: its brightness setting times its colour's strongest value, so a deep colour reads lower than a
  full one at the same setting. Colour names are the desk's own (`lightdesk/colour.py`).
- **Stage plot.** Hidden unless *Show plan* (under *Show*) is pressed; the choice is remembered in this browser, and
  `?plan=1` on the page's address shows it for a run that needs it. Beside the room, the room from above, as a lighting console draws its plot (TV wall at the top):
  every bulb, each of the bar's 108 pixels and each lamp is its own shape in its place on Peter's plan
  (`room.json`), filled with what it is showing (darker = lower), with its name, level and colour written beside it
  and a bar under the words showing the level as a length. Like a real plot, the fittings holding several bulbs (the
  sofa light's three, the island lantern's two) are drawn larger than life round their real centre, their bulbs in
  the plan's own arrangement inside, so each can be read. The bar's pixels are drawn again, larger, along the top, left
  to right as you face the TV, with its thirds in words. The hallway is off the plan: a strip past the kitchen. It
  moves with the 3D room, and when comparing, each desk has its own plot under its room.
- **Look around.** Drag in the room, scroll to move closer; *View* has the sofa, the whole room, from the
  kitchen, towards the kitchen and above.
  *Eye* brightens or darkens the picture (every light together, so their balance holds).
- **Record.** Name, length, how often a still: *Record* plays that stretch (starting a little earlier if the song is
  paused, so the desk has been listening, as it would have been in the room) and saves to
  `%LOCALAPPDATA%\LightDesk\virtual-room\recordings\<time>_<name>\`:

  | File | What it is |
  |---|---|
  | `clip.webm` | The clip with the song's sound, every light's level and colour in words under the picture |
  | `still-0000.png`... | A still every few seconds, with the same words |
  | `contact-sheet.png` | The stills on one page, each with its time |
  | `timeline.md` | Every light's level and colour in words every half second, what the desk heard and what the show was doing, and how many messages each light got a second |
  | `events.jsonl` | Every message the desks sent, as captured (the clip is made from these) |
  | `audio.wav`, `meta.json` | The stretch of song, and what was recorded with which settings |

  The clip is made afterwards from the captured messages, a frame at a time at exactly 30 frames a second, not by
  filming the screen: it is smooth and in sync on any computer, even with the page in the background. A recording can
  be made again from its messages by opening `/?render=<recording folder name>`.

## The vine (designing new LEDs)

Peter's idea (16 Nov 2026): a vine of addressable LEDs, hidden in fake vines and moss, winding across the DJ wall
(from the lamp on the record cabinet, over the decks and round the DID painting), round the corner and along the
dining wall to the kitchen cabinets. The *Vine (design)* panel lets him draw it on the walls and watch the desk's
effects run along it before buying anything.

- **Pencil.** *Pencil: on*, then one of three tools (the one in use is filled and bold):
  - *Draw*: press and drag on a wall to draw in one stroke, mouse or pen, across walls and round a corner. A white line
    follows the hand; let go and it becomes a smooth path (resampled every centimetre, lightly smoothed, then the
    fewest points whose curve stays within a centimetre or two of it, so the points sit at the bends for reshaping).
    Starting on a path's end (the rings at its two ends) carries that path on. A click without a drag adds one point.
  - *Shape*: drag a point to move it, click a path's line to put a point in it, click a wall to add one after the
    chosen point; *Delete point* (or the Delete key).
  - *Erase*: drag over the vine to rub it out (a ring shows the eraser). Through the middle it leaves two paths
    (*Vine 1* and *Vine 1 (2)*); the points outside the rubbed bit stay where they were.
  *Undo* / *Redo* (Ctrl+Z, Ctrl+Y) take back a whole stroke or a whole rub at once. With the pencil on, right-drag looks
  around and the wheel moves closer. A line under the pointer says which wall and where (metres along, metres up). Only
  while the pencil is on: the chosen path is a solid line, other paths dashed; Shape shows small rings at the points
  (the chosen point a filled dot), Draw only the ends (told apart by shape, never colour). With the pencil off only the
  lit LEDs show. *View* has *DJ wall, straight on* and *Dining wall, straight on* for drawing.
- **Bends.** Each LED type has a tightest bend along the wall (sideways: flat strips gently, about 5 cm round; side-bend
  neon flex about 10 cm; pixels on wire 3 cm). The figures say the path's tightest bend and, if it's tighter than the
  type takes, where (wall and metres along) and what to do.
- **Round corners.** The walls are one strip round the room (TV wall, DJ wall, dining wall, the kitchen's walls, the
  left wall). A path's curve is worked out on the walls unrolled flat, so it folds round a corner as a strip does,
  and its length is the strip's real length.
- **Over or behind the art.** Where a path crosses a frame or painting, *Where it crosses art* lists each crossing in
  order along the path, each with a switch that says what it is: *Behind, off* (the default: the strip runs behind
  the frame and those LEDs are mapped off, as if they weren't there; no glow, no halo; the strip itself stays whole)
  or *Over the frame, lit* (the LEDs run in front of it, lit). *Auto (my picks)* keeps everything behind except the
  few crossings picked from the room photos to go over, like a real vine now and then climbing in front (saved on the
  path as `picks`, each with its reason: hover a crossing to read why); then flip any one by its switch. *All behind*
  clears them. A piece crossed twice is listed twice ("again"); a painting in two parts (the DID painting) is one
  piece. LEDs behind art are counted in the figures (the strip is whole; they're just off). Their places in
  `vine.json` are on the wall itself.
- **Suggest a vine.** Choose *Where* (*DJ wall*, *Dining wall*, *DJ and dining walls, round the corner*, or *Between two
  places I click*) and *Wildness* (calm to wild), then *Suggest*. Every press grows a different vine (vinegrow.js: a
  new seed each time; the same seed always grows the same vine). It's designed as a light fixture: each one is built
  round two to four ideas chosen for how the desk's effects read on the shape, and a line under it says which, e.g.
  "loops round the large painting (eye, DID): chases swirl round it; slips behind the black frame and goes dark there:
  pulses stop at the frame and carry on past it". The ideas: a *climb* (rises by height light it bottom to top, dark
  behind the frames in its way), a *long calm run* along the ceiling line or low (sweeps and slow waves), a *loop round
  a frame* (a chase swirls round the art; its crossings woven over and lit, behind and off), *behind a frame* (the
  vine goes dark behind it and pulses carry on past it),
  a *tangle* of curls (a sparkle hotspot), and on two walls *from the corner* (centre-out bursts along both walls).
  Between them it meanders like a real vine: drifting heights from layered noise (long swells with ripples, never a
  regular wave), round the art rather than through it, over the furniture against the wall, under the ceiling, and
  never bending tighter than the chosen LED type takes (neon flex more gently than pixel strip). Faint unlit tendrils
  and leaves show the fake vine's look (*Show tendrils and leaves*, per path; the strip itself stays one line).
  The suggestion is a path called *Suggestion N* until *Keep it* (renamed *Vine N*) or *Throw away*. *Another one*
  grows a new one in its place; *Back* / *Forward* step through the last ten; moving *Wildness* regrows the one showing
  with the same seed. *Play it* shows it off on that path alone, 6 seconds each and round again: a chase along the
  strip, then the room patterns its ideas suit (rise, sweep, centre-out, pulse or sparkle), in warm amber told apart by
  brightness and movement; the line under it says which is playing. It's a design aid: the desk's effects are unchanged.
- **LED type.** Per path: *Pixel strip, 30 / 60 / 144 per metre (5 V)* (WS2812B), *COB strip, addressable (24 V)*
  (a seamless line changing colour in about 3 cm sections), *Hidden strip: 5 mm COB in the dark stem (12 V)*
  (the strip on edge inside the slim dark stem from `vine/housing/stem.scad`, facing the wall a few mm off it: drawn as
  the dark stem plus the light it puts on the wall either side, the LEDs never seen. Each LED lights the wall round it
  out to 50 cm with no hard edge, in straight lines, so it reaches round corners but never through a wall; a frame
  shades the wall behind it and catches a little on its edge. The light lights the paint and photos rather than
  sitting on top. Worked out once per design (about 1 s), and 250 ms after a dragged point stops. A sketch: the real
  brightness and softness depend on the paint and how far the stem sits off the wall), *RGBW pixel strip (5 V)* (SK6812, a real white LED in each
  pixel), *RGB + warm and cool white (24 V)* (WS2805 RGBCCT), *Neon flex, addressable (24 V)* (a soft diffused tube;
  bends gently only), *Fairy or bullet pixels on wire (5 V)* (single pixels on thin wire, spacing to the string's),
  or *Your own (set by hand)*. The type sets the spacing, pixel size and glow (the sliders still fine-tune them), how
  the room draws it (separate dots, a continuous line or a tube) and the power figures. The figures are typical; a
  strip's own sheet wins.
- **LEDs per path.** Set by spacing (1 to 144 per metre: sparse "buds" to a solid line) or by count; pixel size
  (2-40 mm: a bare 5 mm LED to a bud diffuser) and glow (how far each lights the moss and wall round it). LEDs are
  spread evenly along the path. *Data goes in at the other end* turns its order round. *Move earlier / later* sets
  the paths' order in one data chain.
- **Figures.** Length, LEDs (or sections) and spacing, how many are behind art; the type's voltage, watts and amps at
  full white and at a typical show (about 30% of full white on average), and where power goes in: one end for a
  short run, both ends, or both ends and more along it (about every 1 m for 144/m at 5 V, 2 m for 60/m, 3 m for 30/m,
  5 m at 24 V). For the whole vine, the total for each voltage and a power supply size for each (full white and a
  fifth spare), the current the show is drawing now (as 5 V pixels), and a warning for pixels over 1 m apart (long
  data wire).
- **Effects.** *The bar's effects along the whole vine* (all paths in order, as one strip) or *on each path*: what the
  desk sends the light bar, resampled from its 108 pixels to the vine's LEDs, so chases, ripples, drops and quiet
  glows run along it. The vine also lights the room (its LEDs in groups, as many as the picture has room for).
- **Wall photos.** Choose a wall and *Choose a photo*, or drop a photo onto a wall in the room (a photo over 4096
  pixels on its longest side is shrunk to that first, as a graphics card can't take more). It is stretched to
  the wall's size (Left, Width, Bottom, Height in metres can move it; *Fit to the wall* resets), and the boxes
  standing in for flat art (and the built-in bookshelf) on that wall are hidden so its own show. *Photos*: *Lit by
  the lights, like the walls* (the default: the photo is the wall's colour, lit by the room's light like a plain
  wall, so it goes dark with the room and takes the lights' colour; each photo is first scaled so its paint comes
  out as the plain walls' colour, taking out the light it was taken in), *As taken, bright (for drawing)*, or
  *Hidden*. Photos are kept in `Documents\LightDesk\virtual-room\design\walls\` as `<wall>.jpg` for `tv`,
  `dj`, `dining`, `kitchenback` (the back wall past the counter), `kitchen`, `kitchenend`, `left` (.jpg, .png or
  .webp); *Open the photos folder* opens it. Best: straight on, the whole wall, floor to ceiling and corner to corner.
- **Peter's photos (16 Nov 2026).** The `-original.jpg` files are his; `<wall>-straight.jpg` are them cropped and
  straightened at 500 px a metre; `<wall>.jpg`, what the room shows, have the clutter painted out (floor and counter
  things, and furniture the room draws itself: lamps, speakers, side table, record cabinet, DJ stand, futon, the
  lower kitchen) as the wall's plain paint with a skirting board, keeping the art, mirror, bookshelf, cabinets and
  window. DJ and dining: corners picked by hand and a perspective warp. TV wall: two sweep photos straightened
  column by column (each column's scale from floor to ceiling line), joined at the TV's left edge; it runs from
  the left corner to the record cabinet's side, 3.67 m, placed so its TV is at the plan's 3.48 (`room_model.json`
  `walls.tv.photo_left`). Kitchen: straightened between the ceiling line and the back of the worktop, at the
  photo's scale. Where each photo sits on its wall (27 Nov 2026) is fitted to measured points, not assumed:
  `tools/virtual_room/wall_anchors.json` holds each photo's points (a pixel and where it really is, Peter's tape or
  an assumption) and `wallfit.py` fits a scale and offset per axis, refusing any taped point more than 1.5 cm off
  (`python tools/virtual_room/wallfit.py` prints the residuals). The frames on those walls are boxes in their photo
  (`room_model.json` `wall`, `px`), so they move with it; every reader goes through `wallfit.load_model()`. The
  design records where each photo was when its points were drawn (`vine.json` `placed`); when a photo's fit moves,
  the page moves the points with it (along the wall fading out toward a turned corner) and says so, and the vine
  tools refuse a design saved before the move. The hallway photo is too angled
  for a wall (the hallway isn't one of the vine's walls) and the tiger wall's is not placed: see below. The scripts
  are in the side-session notes (`colwarp.py`, `tvwall.py`, `kitchen.py`, `declutter.py`; Pillow and numpy).
- **Saved** as you go to `Documents\LightDesk\virtual-room\design\vine.json` (outside the repository, so every
  branch and copy shares it). Earlier versions go to `design\history\`: one each time the room starts, then at most
  one every 5 minutes, the last 30 kept. *Earlier versions* lists them (when, paths, LEDs, metres); *Bring this one
  back* makes one the design again, and the design it replaces goes into the list too, so nothing is lost either way.
- **Why Documents, not AppData (17 Nov 2026).** The design used to be in `%LOCALAPPDATA%\LightDesk\virtual-room\design\`.
  The Claude app gives the programs it starts their own private copy of that folder, so Peter's page and a check
  Claude ran saw different designs (16 Nov). Documents isn't copied like that. The first start after the move copies
  the old folder across (vine, history, photos) and leaves a `MOVED.txt` in it; it deletes and overwrites nothing:
  if both places have a different `vine.json`, the newer one is the design and the other goes into history; a
  different photo of the same name is kept under `design\from-old-folder\`. Whichever copy of the old folder moves
  second (Peter's or the Claude app's), both vines end up kept. `LIGHTDESK_DESIGN` or `-Design` points it elsewhere.
- Each path keeps its drawn points
  (`wall_points`: metres round the walls, height), its settings, its length and `leds`: every LED's place, LED 0
  first, as `[x, y, z]` in metres (x along the TV wall from its left corner, y into the room as the plan's y, z up).

### The room's size: the change for the Pi's room.json

Peter measured both gallery walls from his straight-on photos (16 Nov 2026): the DJ wall 166 in (4.216 m, the room's
depth) and the futon/dining wall 116 in (2.946 m, from the DJ wall's corner to the counter, where the peninsula meets
the back wall; he says the counter touches the back wall). The Pi's room.json had depth 4.24 applied from an earlier
167 in. The change from what the Pi has now (keys as in room.json, metres; back it up first):

| Key | Now on the Pi | New | Why |
|---|---|---|---|
| `depth` | 4.24 | 4.216 | the DJ wall, 166 in |
| `items[kind=sofa].x` | 3.63 | 2.895 | the futon where the dining photo has it: 0.91 to 2.30 m from the DJ wall's corner (a dog bed in the corner) |
| `items[kind=sofa].w` | 1.74 | 1.39 | the same |
| `items[kind=sofa].y` | 3.95 | 3.926 | the futon's back edge on the back wall (y + h/2 = 4.216) |
| `items[kind=island].x` | 1.11 | 1.074 | the counter's DJ-side edge 2.946 m from the DJ wall (4.5 - 2.946 = x + w/2) |
| `items[kind=island].y` | 3.36 | 3.381 | the counter touches the back wall (y + h/2 = 4.216; at 3.36 it stopped 2 cm short) |
| `lights.island.x`, `lights.island2.x` | 1.12 | 1.084 | the lantern's bulbs keep their place over the counter |
| `lights.island.y` | 3.07 | 3.091 | the same |
| `lights.island2.y` | 2.95 | 2.971 | the same |

From the TV-wall photos (16 Nov, two sweep photos that agree with each other to 1 cm; not a tape, so about ±5 cm),
measured from the TV, which the plan has centred at 3.48:

| Key | Now on the Pi | New | Why |
|---|---|---|---|
| `items[kind=tv].w` | 1.09 | 1.22 | the TV is about 1.22 m wide (a 55-inch) |
| `lights.sconceR.x` | 2.02 | 2.483 | the right sconce is 0.38 m left of the TV's left edge |
| `items[kind=lamp,name=Bounty].x` | 2.40 | 2.594 | Bounty's lamp is 0.28 m left of the TV's left edge |
| `lights.sconceL.x` | 0.08 | 0.528 | the left sconce is at the TV wall's left end, 2.38 m left of the TV; see below |

`width` (4.5) is unchanged, but the photos disagree with it, so three things want Peter's tape measure:

1. **The TV wall, corner to corner.** The photos make it about 4.1 m (left corner to the TV 2.38 m, the TV 1.22 m,
   0.07 m to the record cabinet, the cabinet about 0.42 m), not 4.5. If so, the room's left wall is about 0.4 m
   further right than the plan has it, and everything on the left (the left sconce, the bookshelf, the dining table,
   the kitchen opening) moves with it. Until then the virtual room keeps 4.5 m, the photo starts 0.49 m in (plain
   wall to its left), and the left sconce sits where the photo has it.
2. **The tiger wall** (the left wall, from the TV wall's corner to the hallway's corner). By its 4-gang light-switch
   plate (0.208 m wide) it is about 1.6 to 1.7 m; the plan has 0.9 m before the kitchen opening. Its photo isn't
   placed until this is known (squeezed into 0.9 m it would look wrong).
3. **The kitchen's back wall**, from the peninsula to the stove-side corner. The photo makes it about 3.5 m (upper
   cabinets 1.22 m, a gap, the window 0.89 m with the track light over it, then 1.04 m of cabinets), against the
   plan's 2.70 m (the kitchen 1.15 m past the plan's left edge). The hallway, by Peter, runs about 3.96 m (13 ft)
   from the tiger wall's corner to its end.

The room model also follows the photos where it draws its own furniture: the bookshelf 0.89 to 2.32 m along the TV
wall; the speakers at 2.99 and 4.00 (centred under the wider TV); the record cabinet 0.34 m deep from the DJ wall; no
gallery frames above it on the TV wall (they're on the DJ wall); the kitchen's upper cabinets on the back wall as two
runs with the window between, 1.22 to 1.94 m up.

The virtual room draws these values already (`room_model.json` `plan_fix`, from a plan with depth 3.57 or 4.24, drawn 3.785 m wide with the Pi's
17 Nov corrections; a plan already at 4.216 is used as it is; the nth of a kind is `speaker#1`; an item of a kind there are several of is named as `lamp:Bounty`). The desk inside the virtual room keeps the Pi's own plan. The art on both walls,
the record cabinet (against the DJ wall at the TV wall's corner, 0.83 m along it) and the DJ stand are placed from the
straightened photos, so the boxes line up with the photos' art (the vine lies on their fronts where it crosses them).

### The vine as a desk light

`lights.json` has the vine as a light (`"id": "vine"`, the BTF FCOB WS2814 RGBW 24 V strip at 16 pixels a metre, about
201 pixels on a QuinLED Dig-Octa's four outputs over DDP; the counts are estimates from the run lengths until the strip
is cut, and the zones follow the outputs, Out 1 fed from the join end so it runs backwards), marked `"planned": true`: the desk on the Pi leaves it out until it's installed (take the flag off
then, with the controller's address). The virtual room's desks include it, so the desk renders the vine's own pixels
and the page plays them along the vine (`"runs_along": "vine"` tells the page which strip it is), in wire order along
the paths one after another; until the wire order of the runs is known that order is the design's, a placeholder. A
desk without the vine (an older version) still has the page stretch the bar's frames along it. Each pixel light keeps
its own level smoothing (`Engine.pix_follow`), so two strips at once don't upset each other.

Still to decide before the vine has looks of its own (nothing here invents them):

1. **Its part of the room.** `_group` puts a floor light in "bar" and a wall or table light in "walls"; the vine needs
   its own group or a choice (with the walls: key colour at eye level; or the bar's language), and a place in
   `spatial_patterns` (sweeps and rising steps by where it is, not one point).
2. **Patterns by place.** `PixelPatterns` works from LED index along a line, centred on the middle. Along the vine
   that's fine for chases, but "from the middle out" means the middle of the strip; patterns that know each LED's
   place in the room (a ripple spreading from the DJ stand, a rise from the floor up) need the positions passed in.
3. **Per-zone looks.** The zones are in `lights.json`; what each zone plays is not designed yet.
4. **Power.** `WledDriver` budgets current for one strip; each vine controller needs its own limit (the figures panel
   gives the full-white current).
5. **Fire's grain.** The hearth's flames scale with the strip's length (as many tongues and sparks per LED as on the
   bar), but a tongue is the same number of LEDs, so on the vine (about 16 LEDs a metre against the bar's 94) it's
   about six times wider in the room: a look call for when it's seen.
6. **Its white LED.** The strip is RGBW; `WledStrip` sends RGB (3 bytes a pixel). Either the desk sends 4-byte RGBW
   over DDP (the white from the desk's colour profiles, as for the bulbs) or WLED derives the white from RGB; not
   decided. Until then the vine plays RGB.
7. **Its colour profile.** The vine has no `colour_profile` yet, so its colours go out uncorrected; its whites need
   matching to the bulbs and bar (as the bar's were by camera, 26 Nov) once it's up.

## For sessions making demos

A session can drive it without Peter, silently: start it with `-Song` (several files go into the list; the first is
loaded) and `-Design <a scratch folder>` (so its edits never touch Peter's design), on another `-Port` if Peter's room
may be running, and leave the Sound switch off (the page always starts with it off: the song drives the desks and the
picture, but nothing plays out loud; Peter can hear the laptop, and only he turns it on), and from the page's
console use `vr.control({...})` (the app's messages, e.g. `{type: 'mode_tune', mode: 'music', palette: 'white-fire'}`)
and `await vr.startRecording({name, from, seconds})`, which resolves to the recording's folder once the clip is made.
A page in the background (the browser pane hidden, the window covered) gets no animation frames: call `vr.step()` to
move the lights to now and draw them before reading or saving the picture.
Read `timeline.md` and the contact sheet to review it. To compare an idea, start with `-B path:<your worktree>`.

## How it works

```
 page (browser)                   server (tools/virtual_room/server.py)           worker per desk (worker.py)
 sends the file  -- file ----->  decodes it (decode.py), saves it   -- path --->  feeds the listener a block every 21.3 ms
 plays it, LEAD s behind  <------  forwards every message, stamped  <---------   real Desk + Engine + drivers
 draws each light at its delay      with the song position                         fake socket / serial port (capture.py)
```

- **The desk is the real one.** Each worker imports `lightdesk` from the version asked for and builds the real `Desk`
  with its sender loop per light at each light's own rate, the show engine, the house and the drivers. Only these are
  swapped (`worker.fake_world`): the desk's UDP socket is a fake from its first line (its `socket` module is replaced
  before it is built), the wisp's USB port is a fake, finding lights, asking them their state, WLED's alive check and
  the TV are answered as if all are there, and the clock can be set (time of day). The listener runs in the desk's
  process (`LIGHTDESK_LISTENER=thread`, a mode the desk supports) and is handed the song at real-time pace, a block
  when a sound card would hand it over, on its stereo "line in" as the Pi hears the receiver; live, its own capture
  runs unchanged.
- **Nothing leaves this computer.** Every light's address is changed to 192.0.2.x (reserved for examples; it goes
  nowhere) and the fake refuses any other address, so even a missed patch can't reach a light. The worker checks every
  light's socket is the fake before it starts. The desk's settings are a copy, taken read only from the Pi's nightly
  backup on GitHub (or this repository's files), in the worker's own folder. Nothing talks to the Pi or the running desk.
- **What each light was told.** The fakes read every packet as the light would (`capture.py`): WLED's DDP frames,
  reassembled, and the bulbs' JSON posts (on/off and white temperature); the wisp's SLIP-framed OSC palette. The
  tests check the bytes are the drivers' own, one for one, and the reading is the light's state.
- **Timing.** Every message is stamped with the song position when the desk sent it. The desks start the song a second
  (`LEAD`) before the page plays it, so the messages for each moment are there before it is heard. Each light is shown
  its own delay after the message and eases as the light does (`room_model.json` `kinds`: the bulbs and the bar 0.03 s and
  no fade, the lamps 0.5 s and Lamp OS's 1.5 s fade). The rate each light is sent at is the desk's own (the bulbs and
  the bar 40 frames a second, the lamps only when the palette changes).
  Why play the song in the page rather than render it first: the desk runs on the wall clock (each light's own loop,
  real waits), and running it on a made-up clock would mean changing the desk's timing, exactly where differences
  would hide. Real time with the desks a second ahead keeps its true timing and still lines up to the sample.
- **The picture.** three.js (from jsDelivr, pinned to 0.170.0) draws the room from `room.json` (the desk's own plan:
  4.5 m by 4.216 m, the TV, island and sofa, each light's position) and `tools/virtual_room/room_model.json` (heights,
  fittings, lumens, where the lights off the plan are). Light is drawn as light: each bulb, every three LEDs of the bar
  and each lamp is an emitter with its position, its fitting's beam (the sconces wash up and down the wall, the sofa
  light and pendants shine down, the bar washes the wall up) and its lumens; each surface adds up what reaches it
  (inverse square, angle) and reflects its share, plus an even bounce worked from the total light and the room's size.
  Every bulb is where the plan has it, including the ones sharing a fitting (the sofa light's three bulbs a few
  centimetres from its middle, the island lantern's two 12 cm apart): each is its own emitter, its own small glow seen
  through the diffuser, and lights its own patch of the dome's glass or the lantern's paper (brightest nearest it), so
  one changing while its neighbour holds shows as it does in the room. The lamps stand where the plan has Bounty and
  Geenie (matched by name); `room_model.json` adds only their height and spot on the palette. Striated, off the plan in
  the hallway, and the two hallway sconces stand where Peter's tape has them along the hallway's panel-box wall (27 Nov
  2026; `room_model.json`, each `_note` saying what is measured and what is assumed).
  The picture has a fixed exposure (no auto-brightness, so levels compare) and a tone curve that keeps hue.

## Limits

- A screen can't show real colour or brightness: a monitor's purple isn't a bulb's, and its brightest white is far
  dimmer than a bulb. Use it for timing, movement, which lights do what together, and A/B choices; judge colour on the
  real lights.
- The room follows Peter's photos and walk-through video of 9 Nov 2026 (the TV wall's bookshelf, speakers, sub,
  record cabinet and DJ stand; the flush dome sofa light; the paper lantern over the peninsula; the big painting and
  gallery frames on the right wall; the futon on the back wall; the kitchen past the plan's left edge at the back). Since 17 Nov the walls are Peter's tape sketch
  (`room_model.json` `outline`: TV wall 3.785 m, the kitchen's back wall on to 6.883 m from the DJ corner, the tiger
  wall slanting off the TV wall's left corner, the 0.965 m hallway beyond it); the jog, the tiger wall's angle and where
  the kitchen's far wall steps in to the hallway are estimates, marked there. The vine's strip runs round this outline;
  a design saved before (no `run` in vine.json) is carried onto it wall by wall when it loads. The ceiling, the room's depth and the dining wall's length are Peter's measurements
  (ceiling 2.108 m, 83 in everywhere, 27 Nov 2026; DJ wall 4.216 m wide, dining wall 2.946 m to the counter, 16 Nov 2026; the wall photos reach the ceiling line, 27 Nov). Until the Pi's room.json
  says so (above), `room_model.json` `plan_fix` draws them in the picture and the plot. The desk in the virtual
  room keeps the Pi's own plan, so it behaves as the Pi does. `room_model.json` holds the guesses, marked in it: the sconce, lantern and dome heights, the bar's length, the kitchen's depth, where the hallway runs,
  and the lamps' heights (drawn as the two fabric-shade table lamps from the photo, where the plan has Bounty and Geenie). The colour lumens of the bulbs are estimates. Correct them there; nothing else
  needs to change.
- The plan is the copy in the Pi's nightly backup, so a change to it shows here the day after. (The lamps added to it on 10
  Nov 2026 are in `room_model.json` too, at the plan's spots, so they stand right before the backup has them.) The
  speakers, side table and record cabinet in the 3D room are boxes from the photos; the plot draws the plan's own
  speakers once the backup has them.
- No furniture shadows; the bounce light is one even amount; each lamp is drawn at a fixed spot on the wisp's palette
  (Lamp OS picks two spots per lamp and moves them now and then).
- The laptop is faster than the Pi 3, so the desk's own delay between hearing and sending is shorter here
  (`tools/pi_bench.py` measures the Pi). The listener shares the desk's process here, in its own on the Pi.
- Live mode hears the laptop's output in mono, as the real listener does from that source; a song file comes in on the
  stereo line in, as the Pi hears the receiver.
- The house's own choices (mode, palette, brightness) only happen with *The house decides* on.

## Files

| File | What it is |
|---|---|
| `scripts/virtual-room.ps1` | Starts it |
| `tools/virtual_room/server.py` | The server: desks, music, recordings, the page |
| `tools/virtual_room/worker.py` | One desk on fake lights |
| `tools/virtual_room/capture.py` | The fake socket and serial port, and each light's reading of what it's sent |
| `tools/virtual_room/room_model.json` | How the room and its lights are drawn |
| `tools/virtual_room/web/` | The page: `app.js` (music, timing, controls, recording), `room3d.js` (the room), `plot.js` (the stage plot) |
| `tools/virtual_room/design.py` | Keeps the vine design and the wall photos (Documents), earlier versions, the move from AppData |
| `tools/virtual_room/songs.py` | The song list: songs prepared once, remembered, served back to the page |
| `tools/virtual_room/web/vine.js`, `vinepanel.js` | The vine: walls as one strip, the pencil, LEDs, art over (lit) or behind (off), the hidden strip's stem and wall light, photos; its panel |
| `tools/virtual_room/web/vinekit.js` | LED types (power, bends), art crossings, the picks, the curve, freehand fitting, the eraser |
| `tools/virtual_room/web/vinegrow.js` | Suggest: the seeded vine grower, its ideas (motifs) and words, tendrils |
| `tests/js/vine_test.html` | The JavaScript checks (fitting, eraser, grower), run headless by `tests/test_virtual_room_round2b.py` |
| `tests/test_virtual_room_round2.py` | The design's move loses nothing; earlier versions come back; crossings kept; the song list |
| `tests/test_virtual_room_vine.py` | The vine design is kept and checked; photos are only photos; the room fits under the measured ceiling |
| `tests/test_virtual_room.py` | The capture is the drivers' own bytes; nothing leaves; the whole desk on the fakes; every light in its plan place |
