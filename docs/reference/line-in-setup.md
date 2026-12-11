# Line input setup (Behringer UCA202)

> Written when the desk ran on the laptop. On the Pi the adapter plugs in the same way; read "laptop" as "the Pi".

What it does: the desk hears the music straight from the receiver instead of through the laptop's
microphone. Cleaner sound, true stereo, and no room noise (typing, talking) reaching the lights.

The lights keep running the whole time. Nothing here changes them.

## Your part

1. Find the **TAPE OUT** jacks on the back of the RCA receiver (sometimes labelled REC OUT).
   Not TAPE IN.
2. Plug the adapter's RCA cables into TAPE OUT.
   - Red into R.
   - White into L.
3. Plug the adapter's USB end into the laptop.
4. Tell me it's plugged in.
5. Play music through the receiver, at your normal level.

## My part

6. I run the check (it only listens):

   ```
   .venv/Scripts/python.exe tools/line_check.py
   ```

7. I tell you the result:
   - **GOOD:** nothing to do.
   - **TOO HOT:** you lower the adapter's level in Windows. Sound settings → Recording →
     USB Audio CODEC → Properties → Levels → about 70%. (I don't change Windows settings.)
   - **NO MUSIC ARRIVING:** check the plugs are in TAPE OUT and the receiver is on the source that's
     playing.
   - **ONE SIDE ONLY:** push both RCA plugs in fully.
8. You pause the music. I run the silence check:

   ```
   .venv/Scripts/python.exe tools/line_check.py --silence
   ```

   - **GOOD:** the desk will know when music stops.
   - **HUM OR HISS:** still works (the desk learns the noise in a few minutes). A hum usually means the
     laptop and receiver are plugged into different wall sockets.

## After that

- Before it's plugged in, the Now tab says **Listening: line input unplugged**.
- The desk finds the adapter by itself within about 10 seconds. No restart needed.
- The Now tab says **Hearing line in** (or **Listening (line in)** when nothing is playing).
- The record player and the TV both reach the desk through the receiver, so whatever the receiver
  plays, the lights hear.
- Then we tune the listening on the clean signal.
