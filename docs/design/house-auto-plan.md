# The house runs itself

> Design record. It has been built: `lightdesk/house.py` and `lightdesk/tv.py` are the reference now. Theatre mode was
> retired in phase 3 (Dec 2026): the screen now gives Living, and the TV's only job is that its sound never starts Music.

Peter approved these on 17 Oct 2026, so every recommendation below
was taken. Questions 1 and 2 need things not yet known (the TV's make, a sensor), so they're left open.

## What shapes it
- Records, Spotify on the TV, YouTube and films all reach the desk through the receiver's one line input. So
  "the TV is on" can't be told from where the sound comes from, only from what it sounds like.
- The desk already tells music from talking or a film: a steady beat and a clear key, or sung held notes.
- The desk used to listen only while a mode ran. The house now listens all the time while it's on.

## The plan (as built, in lightdesk/house.py)
1. **What's on.** Music: a steady beat and a clear key for 8 bars. TV or talk: sound that isn't music for 8 bars.
   Quiet: silence. A film's song stays the screen unless it lasts 32 bars or comes after a silence. Music holds
   through 64 bars of silence at the last song's tempo (time to flip a record). The microphone never counts as TV.
2. **What it switches.** Music gives Music, TV or talk (the screen) and quiet give Living. Palette, vibe
   and brightness follow his habits for the part of the day. Changes happen only when the situation changes,
   or at a new song once the evening moves into another part of the day. Brightness glides over two bars.
3. **Taking over.** Anything changed by hand is his ("You chose it") until the situation changes. If the new
   situation agrees, it simply carries on. "Let the house decide again" hands control back. A switch turns the
   house off. Lights switched off by hand stay off until he turns something on.
4. **Learning.** Three choices the same (and at least 2 of every 3) in the same situation and part of the day
   make a habit, shown as a sentence ("You usually pick Chill after 10 pm") and used. Each can be forgotten.
   Kept in habits.json (not in git).

## Questions and answers
1. Can the desk ask the TV whether it's on? Recommended yes, if it's a smart TV on the Wi-Fi. **Done (18 Oct):** the
   Proscan is a Google TV ("Basement TV"); see "The TV" below.
2. How should it know nobody's in? Recommended a small presence sensor on an ESP32 (about $10). **Declined (18 Oct):
   no sensor.** The house has no "nobody home" situation.
3. Lights switched off by hand: should sound turn them back on? Recommended no. **Accepted.**
4. How long Music holds through silence? Recommended 64 bars at the last song's speed (about 2 minutes). **Accepted.**
5. New habits: use at once, or ask first? Recommended use at once and show with Forget. **Accepted.**
6. Should the house set the brightness? Recommended yes, only at a mode change or new song. **Accepted.**
7. House on from the start? Recommended on. **Accepted.**

## One palette (18 Oct, Peter: "It should stay on the current palette ... until a specific new palette is chosen")
The palette is one choice for every mode. Changing mode, by hand or by the house, keeps it; only picking a palette
changes it, and the house never picks or learns palettes. Whites: Living shows whites; Music can't, so
while whites are chosen Music shows the last colour palette picked, and whites come back when the mode does.
Older saved state loads with the running mode's palette as the palette. Music's palette flow (the colours moving
with the songs) is off by default, and saved state from before was switched off once; Peter can turn it back on.

## The TV (lightdesk/tv.py)
The Proscan is a Google TV. It answers the Cast protocol on the home network with no pairing, so every 3 s the desk
asks it (read-only, never a setting) which app is open and whether it's playing or paused. It finds the TV by
itself (a Cast device with "TV" in its name, or the name in lights.json "tv"). If it isn't found, the house goes by
sound alone, as before. How the house uses it:
- A film paused (a video app open, paused) stays the screen however long the pause.
- The TV off, or nothing open on it: the screen gives way to quiet after 8 bars, not 64.
- Spotify (or another music app) on the TV still playing: Music holds through a quiet passage.
- A video playing with no sound reaching the desk (TV speakers) still means the screen.
- While a video plays, half-musical sound counts as the film, and so does the microphone.

## For the app: snapshot["house"]
```
on, off, situation ("music" | "screen" | "quiet" | null), situationName, heard, musicScore (0-1),
choices: {mode, palette, vibe, scene, brightness}: {value, name, by ("house" | "you"), why, until},
held: [...], summary: one line,
habits: [{id, what, value, text, now}],
tv: {found, name, on, kind ("music" | "video" | "idle" | "off" | null), app, playing (true | false | null)}
("heard" ends with a sentence about the TV when it's found, e.g. "The TV has Spotify playing.")
```
Messages: `{"type": "house_auto", "on": bool}`, `{"type": "house_release"}` (optional `"what"`),
`{"type": "habit_forget", "id": "..."}`. Existing controls now count as Peter's choice and hold.
Master 0, or every light off by hand, means off.

## Before it goes live
- Merge the TV hint into main and restart the desk (Peter's call).
- After a restart the house takes over: a saved look gives way to Living after about 16 s of quiet.
- The bar counts are untested on real records, films and YouTube.
