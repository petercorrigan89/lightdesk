"""The music library ("knows the drop", part 1): the laptop reads rekordbox's analysis (beat grid, phrases, cues) and its
library, read-only, and sends only what changed to the desk, which keeps it and answers a summary. Synthetic analysis
files and a plain-SQLite stand-in for rekordbox's database; no network, no lights, nothing of rekordbox's touched."""
import asyncio
import base64
import gzip
import json
import os
import sqlite3
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from laptop import anlz, audio_id, rekordbox, rekordbox_sync
from lightdesk import library as library_mod, server
from lightdesk.library import Library

# --- Synthetic analysis files, in rekordbox's layout ---------------------------------------------------------------


def _tag(fourcc: bytes, header: bytes, body: bytes) -> bytes:
    len_header = 12 + len(header)
    return fourcc + struct.pack(">II", len_header, len_header + len(body)) + header + body


def pqtz(beats) -> bytes:
    body = b"".join(struct.pack(">HHI", bar, tempo, ms) for bar, tempo, ms in beats)
    return _tag(b"PQTZ", struct.pack(">III", 0, 0x80000, len(beats)), body)


def pcob(cues, hot: bool) -> bytes:
    body = b""
    for slot, ms, loop in cues:
        body += (b"PCPT" + struct.pack(">IIIII", 28, 56, slot, 4, 0x10000) + struct.pack(">HHBBH", 0xFFFF, 0xFFFF,
                 2 if loop else 1, 0, 1000) + struct.pack(">II", ms, loop if loop else 0xFFFFFFFF) + bytes(16))
    return _tag(b"PCOB", struct.pack(">IHHi", int(hot), 0, len(cues), -1), body)


def pco2(cues, hot: bool) -> bytes:
    body = b""
    for slot, ms, loop, comment in cues:
        text = (comment + "\x00").encode("utf-16-be") if comment else b""
        entry = (struct.pack(">IB", slot, 2 if loop else 1) + bytes(3) +
                 struct.pack(">II", ms, loop if loop else 0xFFFFFFFF) + bytes(8) + struct.pack(">HHI", 0, 0, len(text))
                 + text + bytes(4))
        body += b"PCP2" + struct.pack(">II", 16, 12 + len(entry)) + entry
    return _tag(b"PCO2", struct.pack(">IHH", int(hot), len(cues), 0), body)


def ppth(path: str) -> bytes:
    raw = (path + "\x00").encode("utf-16-be")
    return _tag(b"PPTH", struct.pack(">I", len(raw)), raw)


def pssi(mood: int, end_beat: int, phrases, masked: bool = False) -> bytes:
    """phrases: [(beat, kind, k1, k2, k3, fill, beat_fill)]. masked: as a stick export scrambles it."""
    entries = b""
    for i, (beat, kind, k1, k2, k3, fill, beat_fill) in enumerate(phrases, 1):
        entries += struct.pack(">HHHBBBBBBHHHBBBBH", i, beat, kind, 0, k1, 0, k2, 0, 0, 0, 0, 0, 0, k3, 0, fill,
                               beat_fill)
    header = struct.pack(">HHHH", 0, 24, len(phrases), mood) + bytes(6) + struct.pack(">HHBB", end_beat, 0, 0, 0)
    tag = bytearray(_tag(b"PSSI", header, entries))
    if masked:
        for x in range(len(tag) - 18):
            tag[18 + x] ^= (anlz.XOR_MASK[x % len(anlz.XOR_MASK)] + len(phrases)) & 0xFF
    return bytes(tag)


def unknown_tag() -> bytes:
    return _tag(b"PWV5", struct.pack(">III", 2, 3, 0), bytes(6))


def anlz_file(*tags) -> bytes:
    body = b"".join(tags)
    return b"PMAI" + struct.pack(">II", 28, 28 + len(body)) + bytes(16) + body


def grid(n: int, bpm: float = 128.0, first_ms: int = 120, first_bar: int = 1):
    step = 60000 / bpm
    return [((first_bar - 1 + i) % 4 + 1, round(bpm * 100), round(first_ms + i * step)) for i in range(n)]


DROP_TRACK = [(1, 1, 0, 0, 0, 0, 0), (33, 2, 0, 1, 0, 1, 93), (97, 5, 1, 0, 0, 0, 0), (161, 3, 0, 0, 0, 0, 0),
              (193, 5, 0, 0, 0, 0, 0), (241, 6, 1, 0, 0, 0, 0)]


# --- The analysis files -------------------------------------------------------------------------------------------

class ReadsAnalysis(unittest.TestCase):
    def test_grid_cues_path_and_phrases(self):
        dat = anlz_file(ppth("C:/Music/drop.wav"), pqtz(grid(256)), unknown_tag(),
                        pcob([(1, 45120, None), (2, 60000, 61875)], hot=True), pcob([(0, 120, None)], hot=False))
        ext = anlz_file(ppth("C:/Music/drop.wav"), pcob([(1, 45120, None)], hot=True),
                        pco2([(1, 45120, None, "DROP"), (2, 60000, 61875, "")], hot=True),
                        pco2([(0, 120, None, "start")], hot=False), pssi(1, 257, DROP_TRACK))
        out = anlz.read(dat, ext)
        self.assertEqual(len(out["grid"]), 256)
        self.assertEqual(out["grid"][96], (1, 12800, 45120))            # beat 97: the drop, first beat of a bar
        self.assertEqual(out["path"], "C:/Music/drop.wav")
        self.assertEqual([(c["hot"], c["ms"], c["loop_ms"], c["comment"]) for c in out["cues"]],
                         [(0, 120, None, "start"), (1, 45120, None, "DROP"), (2, 60000, 61875, "")])
        ph = out["phrases"]
        self.assertEqual((ph["mood"], ph["end_beat"]), ("high", 257))
        self.assertEqual([(p["beat"], p["name"]) for p in ph["list"]],
                         [(1, "Intro"), (33, "Up"), (97, "Chorus"), (161, "Down"), (193, "Chorus"), (241, "Outro")])
        self.assertEqual((ph["list"][1]["k2"], ph["list"][1]["fill"], ph["list"][1]["beat_fill"]), (1, 1, 93))
        self.assertEqual(ph["list"][2]["k1"], 1)                          # raw flags kept for the numbered variants

    def test_a_stick_exports_scrambled_phrases_read_the_same(self):
        plain = anlz.phrases(pssi(1, 257, DROP_TRACK))
        masked_tag = pssi(1, 257, DROP_TRACK, masked=True)
        self.assertNotIn(struct.unpack_from(">H", masked_tag, 18)[0], (1, 2, 3))
        self.assertEqual(anlz.phrases(masked_tag), plain)

    def test_mid_and_low_moods_name_their_phrases(self):
        mid = anlz.phrases(pssi(2, 200, [(1, 1, 0, 0, 0, 0, 0), (17, 7, 0, 0, 0, 0, 0), (49, 8, 0, 0, 0, 0, 0)]))
        self.assertEqual([p["name"] for p in mid["list"]], ["Intro", "Verse 6", "Bridge"])
        low = anlz.phrases(pssi(3, 200, [(1, 3, 0, 0, 0, 0, 0), (17, 7, 0, 0, 0, 0, 0), (49, 9, 0, 0, 0, 0, 0)]))
        self.assertEqual([p["name"] for p in low["list"]], ["Verse 1", "Verse 2", "Chorus"])

    def test_no_phrase_analysis_no_ext_and_damaged_files(self):
        self.assertIsNone(anlz.read(anlz_file(pqtz(grid(8))), anlz_file(ppth("x")))["phrases"])
        self.assertEqual(anlz.read(anlz_file(pqtz(grid(8))), None)["cues"], [])
        whole = anlz_file(pqtz(grid(64)))
        with self.assertRaises(anlz.AnlzError):
            anlz.read(whole[:-100], None)
        with self.assertRaises(anlz.AnlzError):
            anlz.read(b"RIFF" + whole[4:], None)

    def test_any_damage_inside_a_tag_is_an_analysis_error(self):
        cut_cue = _tag(b"PCO2", struct.pack(">IHH", 1, 1, 0), b"PCP2" + struct.pack(">II", 16, 60) + bytes(4))
        with self.assertRaises(anlz.AnlzError):                       # (struct.error underneath)
            anlz.read(None, anlz_file(cut_cue))
        with self.assertRaises(anlz.AnlzError):                       # a beat 300 into a bar
            anlz.read(anlz_file(pqtz([(1, 12800, 0), (300, 12800, 469)])), None)
        no_place = anlz.read(anlz_file(pqtz([(1, 12800, 0), (0, 12800, 469)])), None)
        self.assertEqual(no_place["grid"][1][0], 0)                   # 0, as rekordbox writes now and then, is fine


# --- rekordbox's library, stood in for by plain SQLite -------------------------------------------------------------

class FakeRekordbox:
    """A rekordbox folder: master.db (plain SQLite, rekordbox's tables and columns that are read), the analysis files
    in share/PIONEER/USBANLZ, and audio files elsewhere."""

    def __init__(self, root: Path):
        self.dir = root / "rekordbox"
        self.music = root / "Music"
        (self.dir / "share").mkdir(parents=True)
        self.music.mkdir()
        self.n = 0
        db = self.db()
        db.executescript("""
            CREATE TABLE djmdContent (ID TEXT, FolderPath TEXT, Title TEXT, ArtistID TEXT, Length INTEGER, BPM INTEGER,
                FileSize INTEGER, AnalysisDataPath TEXT, rb_local_deleted INTEGER DEFAULT 0);
            CREATE TABLE djmdArtist (ID TEXT, Name TEXT);
            CREATE TABLE djmdCue (ContentID TEXT, InMsec INTEGER, OutMsec INTEGER, Kind INTEGER, Comment TEXT,
                rb_local_deleted INTEGER DEFAULT 0);
            INSERT INTO djmdArtist VALUES ('7', 'BANkaJI');""")
        db.commit()
        db.close()

    def db(self):
        return sqlite3.connect(self.dir / "master.db")

    def add(self, title: str, beats: int = 256, phrases=DROP_TRACK, cues=(), audio: bytes | None = None,
            masked: bool = False) -> str:
        self.n += 1
        audio_path = self.music / f"{title}.wav"
        audio_path.write_bytes(audio if audio is not None else os.urandom(3000) + title.encode())
        rel = f"/PIONEER/USBANLZ/{self.n:03x}/{self.n:05x}-test/ANLZ0000.DAT"
        folder = self.dir / "share" / rel.strip("/").rsplit("/", 1)[0]
        folder.mkdir(parents=True)
        (folder / "ANLZ0000.DAT").write_bytes(anlz_file(ppth(str(audio_path)), pqtz(grid(beats))))
        ext_tags = [ppth(str(audio_path))] + ([pssi(1, beats + 1, phrases, masked)] if phrases else [])
        (folder / "ANLZ0000.EXT").write_bytes(anlz_file(*ext_tags))
        db = self.db()
        db.execute("INSERT INTO djmdContent VALUES (?, ?, ?, '7', 240, 12800, ?, ?, 0)",
                   (str(self.n), str(audio_path).replace("\\", "/"), title, audio_path.stat().st_size, rel))
        for ms, out_ms, kind, comment in cues:
            db.execute("INSERT INTO djmdCue VALUES (?, ?, ?, ?, ?, 0)", (str(self.n), ms, out_ms, kind, comment))
        db.commit()
        db.close()
        return str(self.n)

    def touch_db(self):
        st = (self.dir / "master.db").stat()
        os.utime(self.dir / "master.db", ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))


def plain_sqlite(path: Path):
    return sqlite3.connect(path)


class WireDesk:
    """The desk's three calls, through JSON both ways as on the network, into a real Library."""

    def __init__(self, lib: Library):
        self.lib, self.posts, self.away = lib, [], False

    def manifest(self, timeout=None):
        if self.away:
            raise OSError("no route to host")
        return json.loads(json.dumps(self.lib.manifest()))["tracks"]

    def put(self, tracks):
        self.posts.append(len(tracks))
        return self.lib.put_tracks(json.loads(json.dumps(tracks)))

    def finish(self, keep, stats):
        return self.lib.finish(json.loads(json.dumps(keep)), json.loads(json.dumps(stats)))


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rb = FakeRekordbox(self.root)
        self.folder = self.root / "sync"
        self.folder.mkdir()
        self.lib = Library(self.root / "pi" / "library.db")
        (self.root / "pi").mkdir()
        self.desk = WireDesk(self.lib)

    def sync(self, **kw):
        kw.setdefault("is_open", lambda: False)
        return rekordbox_sync.run(self.desk, self.rb.dir, self.folder, open_db=plain_sqlite, **kw)


class ReadsRekordboxReadOnly(Base):
    def test_copies_and_reads_without_changing_rekordbox(self):
        self.rb.add("Old Habits", cues=[(45120, -1, 1, "DROP"), (120, -1, 0, ""), (60000, 61875, 5, "")])
        (self.rb.dir / "master.db-wal").write_bytes(b"")
        before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.rb.dir.iterdir() if p.is_file()}
        copy = rekordbox.snapshot(self.rb.dir, self.folder / "copy")
        self.assertEqual(sorted(p.name for p in copy.parent.iterdir()), ["master.db", "master.db-wal"])
        db = plain_sqlite(copy)
        tracks = rekordbox.read_tracks(db)
        db.close()
        after = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.rb.dir.iterdir() if p.is_file()}
        self.assertEqual(before, after)
        t = tracks[0]
        self.assertEqual((t["title"], t["artist"], t["bpm"], t["length_ms"]), ("Old Habits", "BANkaJI", 128.0, 240000))
        self.assertEqual([(c["ms"], c["slot"], c["loop_ms"], c["comment"]) for c in t["cues"]],
                         [(120, None, None, ""), (45120, "A", None, "DROP"), (60000, "D", 61875, "")])

    def test_a_copy_taken_while_rekordbox_saves_is_taken_again(self):
        stamps = iter([[["master.db", 1, 1]], [["master.db", 1, 2]], [["master.db", 1, 2]], [["master.db", 1, 2]]])
        with mock.patch.object(rekordbox, "stamp", lambda d: next(stamps)), mock.patch("time.sleep") as slept:
            rekordbox.snapshot(self.rb.dir, self.folder / "copy")
        self.assertEqual(slept.call_count, 1)
        with mock.patch.object(rekordbox, "stamp", side_effect=lambda d: [["master.db", 1, os.urandom(4)]]), \
                mock.patch("time.sleep"), self.assertRaises(rekordbox.Busy):
            rekordbox.snapshot(self.rb.dir, self.folder / "copy")


class Syncs(Base):
    def test_first_sync_sends_everything_and_the_summary_counts_phrases(self):
        drop = self.rb.add("Old Habits", cues=[(45120, -1, 1, "DROP")])
        self.rb.add("No Phrases Yet", phrases=None)
        self.rb.add("From A Stick", masked=True)
        result = self.sync()
        self.assertEqual((result["tracks"], result["with_phrases"], result["with_grid"], result["sent"]), (3, 2, 3, 3))
        self.assertIsNotNone(result["last_sync"])
        self.assertEqual(result["laptop"]["no_phrases"], 1)
        self.assertEqual(self.lib.summary()["tracks"], 3)
        tid = next(i for i, _ in self.lib.manifest()["tracks"].items()
                   if self.lib.track(i)["title"] == "Old Habits")
        t = self.lib.track(tid)
        self.assertEqual(len(t["beats_ms"]), 256)
        self.assertEqual((t["beats_ms"][96], t["beat_in_bar"][96], t["tempo"][96]), (45120, 1, 12800))
        self.assertEqual([(p["beat"], p["name"]) for p in t["phrases"]["list"]][2], (97, "Chorus"))
        self.assertEqual(t["cues"], [{"ms": 45120, "slot": "A", "loop_ms": None, "comment": "DROP"}])
        self.assertTrue(drop)

    def test_only_changes_are_sent_and_deleted_tracks_go(self):
        a = self.rb.add("A")
        self.rb.add("B")
        self.sync()
        self.assertEqual(self.desk.posts, [2])
        self.assertEqual(self.sync(), {"skipped": "nothing changed in rekordbox"})
        self.assertEqual(self.desk.posts, [2])                       # nothing changed: not even a question to the desk
        self.rb.touch_db()
        self.assertEqual(self.sync()["sent"], 0)                     # rekordbox saved, but no track changed
        db = self.rb.db()
        db.execute("INSERT INTO djmdCue VALUES (?, 1000, -1, 0, '', 0)", (a,))
        db.execute("UPDATE djmdContent SET rb_local_deleted = 1 WHERE Title = 'B'")
        db.commit()
        db.close()
        self.rb.touch_db()
        result = self.sync()
        self.assertEqual((result["sent"], result["tracks"]), (1, 1))
        self.assertEqual(self.desk.posts, [2, 1])

    def test_a_desk_that_lost_its_library_gets_it_all_back_at_the_next_full_check(self):
        self.rb.add("A")
        self.sync()
        self.lib.path.unlink()
        self.lib = Library(self.lib.path)
        self.desk.lib = self.lib
        self.assertEqual(self.sync(full=True)["tracks"], 1)

    def test_big_libraries_go_in_small_batches(self):
        for i in range(rekordbox_sync.BATCH_TRACKS + 5):
            self.rb.add(f"T{i}", beats=16, phrases=None)
        self.sync()
        self.assertEqual(self.desk.posts, [rekordbox_sync.BATCH_TRACKS, 5])
        big = [{"id": str(i), "pad": "x" * 30_000} for i in range(5)]       # ~30 KB each: two to a 64 KB batch
        self.assertEqual([len(b) for b in rekordbox_sync.batches(big)], [2, 2, 1])

    def test_a_damaged_audio_file_still_gets_an_id(self):
        cut = self.root / "cut.m4a"
        cut.write_bytes(struct.pack(">I", 16) + b"ftypM4A " + bytes(4) + struct.pack(">I", 1) + b"mdat" + b"\x00\x00")
        self.assertEqual(audio_id.audio_span(cut), (0, cut.stat().st_size))   # a 64-bit box size cut short
        self.assertEqual(len(audio_id.track_id(cut)), 24)

    def test_a_busy_copy_while_rekordbox_is_open_tries_again_next_run(self):
        self.rb.add("A")
        with mock.patch.object(rekordbox, "snapshot", side_effect=rekordbox.Busy("saving")), \
                self.assertRaises(rekordbox.Busy):
            self.sync(is_open=lambda: True)
        self.assertEqual(self.sync(is_open=lambda: True)["sent"], 1)   # not held off for half an hour

    def test_same_song_same_id_wherever_it_sits(self):
        audio = os.urandom(audio_id.ID_BYTES + 5000)
        a, b = self.root / "a.wav", self.root / "stick.wav"
        a.write_bytes(audio)
        b.write_bytes(audio)
        self.assertEqual(audio_id.track_id(a), audio_id.track_id(b))
        b.write_bytes(audio + b"x")                                   # a different length is a different file
        self.assertNotEqual(audio_id.track_id(a), audio_id.track_id(b))
        b.write_bytes(audio[:100] + bytes([audio[100] ^ 1]) + audio[101:])   # so is a change within the first MB
        # (the byte flipped, not set: a set "y" was no change 1 run in 256, when the random byte was already "y")
        self.assertNotEqual(audio_id.track_id(a), audio_id.track_id(b))
        self.rb.add("Tell Me", audio=audio)
        self.rb.add("tell me", audio=audio)                           # the same file twice in rekordbox: sent once
        result = self.sync()
        self.assertEqual((result["tracks"], result["laptop"]["duplicates"]), (1, 1))

    def test_missing_audio_or_analysis_never_stops_the_rest(self):
        self.rb.add("Gone")
        self.rb.add("Fine")
        self.rb.add("Broken analysis")
        (self.rb.music / "Gone.wav").unlink()
        broken = next((self.rb.dir / "share").rglob("00003-test"))
        (broken / "ANLZ0000.EXT").write_bytes(b"PMAI" + bytes(40))
        result = self.sync()
        self.assertEqual((result["tracks"], result["laptop"]["no_audio"], result["laptop"]["unreadable_analysis"]),
                         (1, 1, 1))
        self.assertEqual(self.lib.track(next(iter(self.lib.manifest()["tracks"])))["title"], "Fine")

    def test_audio_that_goes_missing_stays_on_the_desk(self):
        for i in range(30):
            self.rb.add(f"T{i}")
        self.sync()
        (self.rb.music / "T0.wav").unlink()                           # one file moved: under the limit
        self.rb.touch_db()
        result = self.sync()
        self.assertEqual((result["tracks"], result["laptop"]["no_audio"]), (30, 1))
        for i in range(1, 10):                                        # a drive unplugged: a third gone
            (self.rb.music / f"T{i}.wav").unlink()
        db = self.rb.db()
        db.execute("UPDATE djmdContent SET rb_local_deleted = 1 WHERE Title = 'T29'")   # really deleted, meanwhile
        db.commit()
        db.close()
        self.rb.touch_db()
        result = self.sync()
        self.assertEqual((result["tracks"], result["laptop"]["no_audio"], result["laptop"]["deletes_held"]),
                         (30, 10, True))                              # nothing deleted while so much is missing

    def test_a_damaged_analysis_file_keeps_the_desks_copy_and_the_rest_go_on(self):
        self.rb.add("Good")
        self.rb.add("Soon damaged")
        self.sync()
        before = dict(self.lib.manifest()["tracks"])
        folder = next((self.rb.dir / "share").rglob("00002-test"))
        whole = (folder / "ANLZ0000.DAT").read_bytes()
        (folder / "ANLZ0000.DAT").write_bytes(whole[:-30])            # a tag cut short
        db = self.rb.db()
        db.execute("UPDATE djmdContent SET Title = 'Good, renamed' WHERE Title = 'Good'")
        db.commit()
        db.close()
        self.rb.touch_db()
        result = self.sync()
        self.assertEqual((result["sent"], result["tracks"], result["laptop"]["unreadable_analysis"]), (1, 2, 1))
        after = self.lib.manifest()["tracks"]
        self.assertEqual(len(set(before.items()) & set(after.items())), 1)   # the damaged one: as it was

    def test_unchanged_analysis_files_are_not_read_again(self):
        self.rb.add("A")
        self.rb.add("B")
        self.sync()
        self.rb.touch_db()
        with mock.patch.object(anlz, "read", wraps=anlz.read) as reads:
            self.sync()
        self.assertEqual(reads.call_count, 0)
        folder = next((self.rb.dir / "share").rglob("00001-test"))
        st = (folder / "ANLZ0000.EXT").stat()
        os.utime(folder / "ANLZ0000.EXT", ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))   # analysed again
        self.rb.touch_db()
        with mock.patch.object(anlz, "read", wraps=anlz.read) as reads:
            self.sync()
        self.assertEqual(reads.call_count, 1)

    def test_away_from_home_or_with_rekordbox_open_it_reads_nothing(self):
        self.rb.add("A")
        self.desk.away = True
        with mock.patch.object(rekordbox, "snapshot") as copied:
            self.assertIn("isn't answering", self.sync()["skipped"])
            copied.assert_not_called()
        self.desk.away = False
        self.sync()
        self.rb.touch_db()                                            # rekordbox open, saving its play history
        self.assertIn("rekordbox is open", self.sync(is_open=lambda: True)["skipped"])
        self.assertEqual(self.desk.posts, [1])
        state = json.loads((self.folder / "state.json").read_text())
        state["last_look"] -= rekordbox_sync.OPEN_EVERY + 1
        (self.folder / "state.json").write_text(json.dumps(state))
        self.assertEqual(self.sync(is_open=lambda: True)["sent"], 0)  # half an hour on: it looks

    def test_it_tries_the_cable_then_the_wifi_then_tailscale(self):
        self.assertEqual([u.split("//")[1].split(":")[0] for u in rekordbox_sync.desks()],
                         ["192.168.1.15", "192.168.1.21", "lightpi.example.ts.net"])   # house.example.json
        self.rb.add("A")
        cable, wifi, tailscale = WireDesk(self.lib), WireDesk(self.lib), self.desk
        cable.away = wifi.away = True
        result = rekordbox_sync.run([cable, wifi, tailscale], self.rb.dir, self.folder, open_db=plain_sqlite,
                                    is_open=lambda: False)
        self.assertEqual((result["sent"], cable.posts, wifi.posts, tailscale.posts), (1, [], [], [1]))
        cable.away = False                                            # the first that answers gets the whole run
        self.rb.add("B")
        rekordbox_sync.run([cable, wifi, tailscale], self.rb.dir, self.folder, open_db=plain_sqlite,
                           is_open=lambda: False)
        self.assertEqual((cable.posts, tailscale.posts), ([1], [1]))
        tailscale.away = cable.away = True
        with mock.patch.object(rekordbox, "snapshot") as copied:
            skipped = rekordbox_sync.run([cable, wifi, tailscale], self.rb.dir, self.folder, full=True,
                                         open_db=plain_sqlite, is_open=lambda: False)["skipped"]
            copied.assert_not_called()
        self.assertIn("isn't answering", skipped)

    def test_by_default_it_is_given_every_address(self):
        with (
            mock.patch.object(rekordbox_sync, "run", return_value={"skipped": "x"}) as ran,
            mock.patch.object(rekordbox_sync, "_background_priority"),
            mock.patch("logging.basicConfig"),
            mock.patch("logging.handlers.RotatingFileHandler"),
            mock.patch("builtins.print"),
        ):
            rekordbox_sync.main(["--folder", str(self.folder)])
            self.assertEqual(ran.call_args.args[0], rekordbox_sync.desks())
            rekordbox_sync.main(["--folder", str(self.folder), "--desk", "http://a:1", "--desk", "http://b:2"])
            self.assertEqual(ran.call_args.args[0], ["http://a:1", "http://b:2"])

    def test_an_empty_read_never_empties_the_desk(self):
        self.rb.add("A")
        self.sync()
        db = self.rb.db()
        db.execute("DELETE FROM djmdContent")
        db.commit()
        db.close()
        with self.assertRaises(RuntimeError):
            self.sync(full=True)
        self.assertEqual(self.lib.summary()["tracks"], 1)

    def test_dry_run_sends_nothing(self):
        self.rb.add("A")
        out = self.sync(dry_run=True)
        self.assertEqual(out["stats"]["tracks"], 1)
        self.assertEqual(self.desk.posts, [])


# --- The desk's side --------------------------------------------------------------------------------------------------

def wire_track(tid="0" * 24, beats=8, **over):
    def b64(kind, vals):
        from array import array
        return base64.b64encode(array(kind, vals).tobytes()).decode()
    t = {"id": tid, "hash": "ab" * 16, "title": "T", "artist": "A", "length_ms": 1000, "bpm": 128.0,
         "grid": {"ms": b64("I", range(0, beats * 500, 500)), "bar": b64("B", [i % 4 + 1 for i in range(beats)]),
                  "tempo": b64("H", [12800] * beats)},
         "phrases": {"mood": "high", "end_beat": beats, "list": [{"beat": 1, "kind": 1, "name": "Intro"}]},
         "cues": []}
    t.update(over)
    return t


class DeskLibrary(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lib = Library(Path(tmp.name) / "library.db")

    def test_no_library_yet(self):
        self.assertEqual(self.lib.summary(), {"tracks": 0, "with_phrases": 0, "with_grid": 0, "last_sync": None,
                                              "laptop": {}})
        self.assertFalse(self.lib.path.exists())

    def test_a_bad_track_is_turned_away_alone(self):
        bad = [wire_track("1" * 24, grid={"ms": "!!", "bar": "", "tempo": ""}),
               wire_track("2" * 24, grid={**wire_track()["grid"], "ms": base64.b64encode(
                   struct.pack("<8I", 0, 500, 400, 1500, 2000, 2500, 3000, 3500)).decode()}),
               wire_track("6" * 24, grid={**wire_track()["grid"], "bar": base64.b64encode(bytes([1, 2, 3, 4, 5, 2, 3, 4]))
                                          .decode()}),
               wire_track("not an id"), wire_track("3" * 24, cues=[{"ms": 5, "slot": "Z"}]),
               wire_track("4" * 24, phrases={"mood": "angry", "list": []}), "not a track"]
        no_place = wire_track("7" * 24, grid={**wire_track()["grid"], "bar": base64.b64encode(
            bytes([1, 2, 3, 4, 1, 2, 3, 0])).decode()})              # as rekordbox wrote one beat of "Accendino"
        out = self.lib.put_tracks([wire_track("5" * 24), no_place] + bad)
        self.assertEqual((out["stored"], len(out["rejected"])), (2, 7))
        self.assertEqual(sorted(self.lib.manifest()["tracks"]), ["5" * 24, "7" * 24])
        with self.assertRaises(ValueError):
            self.lib.put_tracks({"not": "a list"})

    def test_finish_needs_a_list_of_ids(self):
        self.lib.put_tracks([wire_track()])
        for keep in ([], None, ["nope"]):
            with self.assertRaises(ValueError):
                self.lib.finish(keep, {})
        self.assertEqual(self.lib.summary()["tracks"], 1)

    def test_a_changed_track_loses_its_old_fingerprint(self):
        self.lib.put_tracks([wire_track()])
        db = sqlite3.connect(self.lib.path)
        db.execute("INSERT INTO fingerprints VALUES (?, 'test', 1, x'00', 0)", ("0" * 24,))
        db.commit()
        db.close()
        self.lib.put_tracks([wire_track()])                            # same contents: kept
        self.assertEqual(self._fingerprints(), 1)
        self.lib.put_tracks([wire_track(hash="cd" * 16)])              # changed: built again in part 2
        self.assertEqual(self._fingerprints(), 0)

    def _fingerprints(self):
        db = sqlite3.connect(self.lib.path)
        try:
            return db.execute("SELECT COUNT(*) FROM fingerprints").fetchone()[0]
        finally:
            db.close()

    def test_an_older_schema_starts_afresh(self):
        self.lib.put_tracks([wire_track()])
        db = sqlite3.connect(self.lib.path)
        db.execute("UPDATE meta SET value = '0' WHERE key = 'schema'")
        db.commit()
        db.close()
        fresh = Library(self.lib.path)
        self.assertEqual(fresh.manifest(), {"schema": library_mod.SCHEMA, "tracks": {}})


def call(method: str, path: str, body: bytes = b"", headers=None, say_length: bool = True):
    """One request through the desk's real app (its middleware included), as uvicorn would hand it over: the body in
    64 KB pieces. Returns (status, JSON answer, how many pieces the app read)."""
    headers = dict(headers or {})
    if say_length and method == "POST":
        headers["content-length"] = str(len(body))
    pieces = [body[i:i + 65536] for i in range(0, len(body), 65536)] or [b""]
    read, out = [0], {"body": b""}
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
             "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "",
             "headers": [(k.lower().encode(), v.encode()) for k, v in {"host": "192.168.1.15:8000", **headers}.items()],
             "client": ("192.168.1.50", 50000), "server": ("192.168.1.15", 8000)}

    async def receive():
        if read[0] < len(pieces):
            read[0] += 1
            return {"type": "http.request", "body": pieces[read[0] - 1], "more_body": read[0] < len(pieces)}
        await asyncio.sleep(3600)

    async def send(message):
        if message["type"] == "http.response.start":
            out["status"] = message["status"]
        elif message["type"] == "http.response.body":
            out["body"] += message.get("body", b"")

    asyncio.run(server.app(scope, receive, send))
    return out["status"], json.loads(out["body"] or b"null"), read[0]


class Endpoints(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = mock.patch.object(server, "music_library", Library(Path(tmp.name) / "library.db"))
        p.start()
        self.addCleanup(p.stop)

    def test_the_laptops_calls_end_to_end(self):
        self.assertEqual(call("GET", "/api/library")[1]["tracks"], 0)
        body = gzip.compress(json.dumps({"tracks": [wire_track()]}).encode())
        status, out, _ = call("POST", "/api/library/tracks", body, {"content-encoding": "gzip"})
        self.assertEqual((status, out["stored"]), (200, 1))
        self.assertEqual(call("GET", "/api/library/manifest")[1]["tracks"], {"0" * 24: "ab" * 16})
        status, out, _ = call("POST", "/api/library/finish",
                              json.dumps({"keep": ["0" * 24], "stats": {"no_phrases": 4}}).encode())
        self.assertEqual((status, out["tracks"], out["with_phrases"], out["laptop"]), (200, 1, 1, {"no_phrases": 4}))

    def test_rubbish_is_refused(self):
        for body, headers in ((b"not json", {}), (b"[1, 2]", {}), 
                              (bytes([0x1F, 0x8B]) + b" broken", {"content-encoding": "gzip"}),
                              (json.dumps({"tracks": "x"}).encode(), {})):
            self.assertEqual(call("POST", "/api/library/tracks", body, headers)[0], 400)
        self.assertEqual(call("POST", "/api/library/finish", json.dumps({"keep": []}).encode())[0], 400)
        self.assertEqual(server.music_library.summary()["tracks"], 0)

    def test_too_big_is_refused_without_reading_it_all(self):
        big = b" " * (server.LIBRARY_POST_LIMIT + 10)
        status, _, read = call("POST", "/api/library/tracks", big)                 # says its size: not read at all
        self.assertEqual((status, read), (413, 0))
        status, _, read = call("POST", "/api/library/tracks", big, say_length=False)   # doesn't: read up to the limit
        self.assertEqual(status, 413)
        self.assertLessEqual(read, server.LIBRARY_POST_LIMIT // 65536 + 1)
        bomb = gzip.compress(b" " * (server.LIBRARY_POST_LIMIT + 10))             # small, but huge unpacked
        self.assertEqual(call("POST", "/api/library/tracks", bomb, {"content-encoding": "gzip"})[0], 413)

    def test_another_sites_page_cannot_post(self):
        body = json.dumps({"keep": ["0" * 24]}).encode()
        status, _, _ = call("POST", "/api/library/finish", body, {"origin": "http://evil.example"})
        self.assertEqual(status, 403)

    def test_a_batch_unpacks_in_a_few_milliseconds(self):
        """The laptop's batches are about 64 KB of JSON. Unpacking one holds Python's lock, so the lights wait for it: on
        the Pi 3 a real 64 KB batch takes about 5 ms (a 256 KB one took 18-26 ms, a whole frame at 40 a second)."""
        tracks, size = [], 0
        while size < rekordbox_sync.BATCH_BYTES:
            t = wire_track(f"{len(tracks):024x}", beats=620)
            t["phrases"]["list"] = [{"beat": i * 32 + 1, "kind": 2, "name": "Up",
                                    **dict.fromkeys(library_mod.PHRASE_FLAGS, 0)} for i in range(12)]
            tracks.append(t)
            size += len(json.dumps(t))
        raw = json.dumps({"tracks": tracks}).encode()
        took = min(_timed(json.loads, raw) for _ in range(5))
        self.assertLessEqual(len(raw), rekordbox_sync.BATCH_BYTES * 1.2)
        self.assertLess(took, 0.025)          # under one frame even on a busy laptop (about 0.5 ms idle; 5 ms on the Pi)


def _timed(fn, *args) -> float:
    import time
    t = time.perf_counter()
    fn(*args)
    return time.perf_counter() - t


if __name__ == "__main__":
    unittest.main()
