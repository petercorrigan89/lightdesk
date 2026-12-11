"""Director design pack (27 Nov 2026): demo-only sketches of the options for director steps D (builds and drops) and
F (colour from the pool). Nothing here is imported by the desk; nothing shipped changes.

Each option is drawn on the real desk's reading of a real song (Listener -> SongReader -> Director, run offline on a
virtual clock as tools/listening_check/phrase_lines.py does), then rendered as a captioned, silent MP4. They are sketches of how each option would behave, not the desk's own output: the option picked gets built
properly and shown in a real virtual-room reel.

    python -m tools.director_options            # every clip
    python -m tools.director_options d2 f1      # just these
"""
