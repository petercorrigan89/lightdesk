"""Virtual room, round 2 (17 Nov): the design's new folder and its move from the old one (nothing ever lost), earlier
versions brought back, art crossings kept with a path, and the song list (several songs prepared once, remembered,
switched without decoding)."""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from tools.virtual_room import design, songs


def a_path(name="Vine 1"):
    return {"name": name, "wall_points": [[4.6, 1.3], [5.5, 1.6]], "settings": {"per_metre": 10}, "length": 0.95,
            "leds": [[4.488, 0.1, 1.3]]}


def vine(name):
    return json.dumps({"version": 1, "paths": [a_path(name)], "photos": {}})


class DesignMove(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.old, self.new = t / "AppData" / "design", t / "Documents" / "design"
        (self.old / "walls").mkdir(parents=True)
        (self.old / "history").mkdir()
        (self.old / "vine.json").write_text(vine("drawn"), encoding="utf-8")
        (self.old / "walls" / "dj.jpg").write_bytes(b"\xff\xd8\xff dj")
        (self.old / "history" / "vine-20261116-160859-192.json").write_text(vine("earlier"), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_everything_is_copied_and_the_old_folder_kept(self):
        said = design.migrate(self.old, self.new)
        self.assertIn("3 files copied", said[0])
        self.assertEqual(json.loads((self.new / "vine.json").read_text())["paths"][0]["name"], "drawn")
        self.assertTrue((self.new / "walls" / "dj.jpg").is_file())
        self.assertTrue((self.new / "history" / "vine-20261116-160859-192.json").is_file())
        self.assertTrue((self.old / "vine.json").is_file())                       # nothing deleted
        self.assertIn(str(self.new), (self.old / design.MOVED_NOTE).read_text())

    def test_only_once(self):
        design.migrate(self.old, self.new)
        (self.new / "vine.json").write_text(vine("redrawn"), encoding="utf-8")
        self.assertEqual(design.migrate(self.old, self.new), [])
        self.assertEqual(json.loads((self.new / "vine.json").read_text())["paths"][0]["name"], "redrawn")

    def test_two_different_vines_both_kept_newer_is_the_design(self):
        """The Claude app's private copy of AppData and the real one can differ: whichever moves second, neither vine
        is lost, and the newer one is the design."""
        self.new.mkdir(parents=True)
        (self.new / "vine.json").write_text(vine("older, already moved"), encoding="utf-8")
        past = time.time() - 3600
        os.utime(self.new / "vine.json", (past, past))
        design.migrate(self.old, self.new)
        self.assertEqual(json.loads((self.new / "vine.json").read_text())["paths"][0]["name"], "drawn")
        names = [json.loads(f.read_text())["paths"][0]["name"] for f in (self.new / "history").glob("vine-*.json")]
        self.assertIn("older, already moved", names)

    def test_an_older_vine_goes_to_history_not_over_the_design(self):
        self.new.mkdir(parents=True)
        (self.new / "vine.json").write_text(vine("newer"), encoding="utf-8")
        past = time.time() - 3600
        os.utime(self.old / "vine.json", (past, past))
        design.migrate(self.old, self.new)
        self.assertEqual(json.loads((self.new / "vine.json").read_text())["paths"][0]["name"], "newer")
        names = [json.loads(f.read_text())["paths"][0]["name"] for f in (self.new / "history").glob("vine-*.json")]
        self.assertIn("drawn", names)

    def test_a_different_photo_is_kept_beside(self):
        (self.new / "walls").mkdir(parents=True)
        (self.new / "walls" / "dj.jpg").write_bytes(b"\xff\xd8\xff newer photo")
        design.migrate(self.old, self.new)
        self.assertEqual((self.new / "walls" / "dj.jpg").read_bytes(), b"\xff\xd8\xff newer photo")
        self.assertEqual((self.new / "from-old-folder" / "walls" / "dj.jpg").read_bytes(), b"\xff\xd8\xff dj")

    def test_no_old_folder_nothing_to_do(self):
        self.assertEqual(design.migrate(Path(self.tmp.name) / "none", self.new), [])

    def test_the_new_place_is_documents_not_appdata(self):
        with mock.patch.dict(os.environ, {"LIGHTDESK_DESIGN": ""}):
            root = design.design_root()
        self.assertEqual(root.parts[-3:], ("LightDesk", "virtual-room", "design"))
        self.assertNotIn("AppData", root.parts)
        with mock.patch.dict(os.environ, {"LIGHTDESK_DESIGN": self.tmp.name}):
            self.assertEqual(design.design_root(), Path(self.tmp.name).absolute())


class EarlierVersions(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = design.Design(Path(self.tmp.name) / "design")

    def tearDown(self):
        self.tmp.cleanup()

    def test_listed_and_brought_back_and_the_current_one_kept(self):
        self.d.save({"paths": [a_path("drawn")]})
        self.d.save({"paths": [a_path("emptied")]})                    # the first change this run: "drawn" kept
        got = self.d.earlier()
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["paths"], 1)
        self.d.restore(got[0]["file"])
        self.assertEqual(self.d.load()["paths"][0]["name"], "drawn")
        names = {json.loads(f.read_text())["paths"][0]["name"] for f in self.d.history.glob("vine-*.json")}
        self.assertEqual(names, {"drawn", "emptied"})                    # what it replaced is in history too

    def test_only_its_own_files(self):
        for bad in ("../vine.json", "vine.json", "vine-x.json/../../a", "nothing.json"):
            with self.assertRaises(ValueError):
                self.d.restore(bad)


class ArtCrossings(unittest.TestCase):
    def test_over_or_behind_per_crossing_kept(self):
        p = {**a_path(), "art": {"murge-print": "behind", "owl-print": "over", "owl-print.2": "behind",
                                 "Evil Key": "behind", "fox": "sideways", "../x": "over"}}
        got = design.check({"paths": [p]})["paths"][0]
        self.assertEqual(got["art"], {"murge-print": "behind", "owl-print": "over", "owl-print.2": "behind"})

    def test_picks_and_their_reasons_kept(self):
        """Auto puts the picked crossings back after a reload, so a save keeps them (and only sane ones)."""
        p = {**a_path(), "picks": {"murge-print": {"mode": "over", "why": "its plain corner"},
                                   "owl-print.2": {"mode": "behind"}, "fox": {"mode": "sideways"},
                                   "../x": {"mode": "over"}, "moon": "over"}}
        got = design.check({"paths": [p]})["paths"][0]
        self.assertEqual(got["picks"], {"murge-print": {"mode": "over", "why": "its plain corner"},
                                        "owl-print.2": {"mode": "behind", "why": ""}})
        self.assertNotIn("picks", design.check({"paths": [a_path()]})["paths"][0])
        with self.assertRaises(ValueError):
            design.check({"paths": [{**a_path(), "picks": ["over"]}]})

    def test_a_type_is_a_setting(self):
        p = {**a_path(), "settings": {"type": "pixel60", "per_metre": 60}}
        self.assertEqual(design.check({"paths": [p]})["paths"][0]["settings"]["type"], "pixel60")

    def test_crossings_not_a_list_refused(self):
        with self.assertRaises(ValueError):
            design.check({"paths": [{**a_path(), "art": ["behind"]}]})


def pcm(seconds, tone):
    n = int(songs.RATE * seconds)
    return (np.stack([np.full(n, tone), np.full(n, -tone)], axis=1).astype("<i2")).tobytes()


class SongList(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / "songs"

    def tearDown(self):
        self.tmp.cleanup()

    def test_five_at_once_remembered_across_a_restart(self):
        sl = songs.SongList(self.folder)
        ids = [sl.add(pcm(1 + k, 100 * (k + 1)), f"song {k}.mp3")["id"] for k in range(5)]
        sl.select(ids[2])
        again = songs.SongList(self.folder)
        self.assertEqual([s["name"] for s in again.songs], [f"song {k}.mp3" for k in range(5)])
        self.assertEqual(again.current, ids[2])
        self.assertEqual(again.songs[3]["seconds"], 4.0)
        self.assertTrue(Path(again.entry(ids[2])["path"]).is_file())

    def test_the_same_song_twice_is_one_entry(self):
        sl = songs.SongList(self.folder)
        a = sl.add(pcm(1, 5), "a.mp3")
        b = sl.add(pcm(1, 5), "a copy.mp3")
        self.assertEqual(a["id"], b["id"])
        self.assertEqual(len(sl.songs), 1)

    def test_the_page_gets_the_desks_sound_back(self):
        sl = songs.SongList(self.folder)
        data = pcm(1.5, 1234)
        sid = sl.add(data, "x")["id"]
        self.assertEqual(b"".join(sl.pcm_parts(sid, chunk=4096)), data)
        self.assertEqual(np.load(sl.path(sid)).shape, (int(songs.RATE * 1.5), 2))     # what the desks load

    def test_removed_and_its_file_gone_unless_playing(self):
        sl = songs.SongList(self.folder)
        a, b = sl.add(pcm(1, 1), "a")["id"], sl.add(pcm(1, 2), "b")["id"]
        sl.select(a)
        sl.remove(a, in_use=True)
        self.assertIsNone(sl.current)
        self.assertTrue(sl.path(a).is_file())               # a desk may be playing it
        sl.remove(b)
        self.assertFalse(sl.path(b).is_file())
        self.assertEqual(songs.SongList(self.folder).songs, [])

    def test_a_missing_file_drops_off_the_list(self):
        sl = songs.SongList(self.folder)
        sid = sl.add(pcm(1, 1), "a")["id"]
        sl.select(sid)
        sl.path(sid).unlink()
        again = songs.SongList(self.folder)
        self.assertEqual((again.songs, again.current), ([], None))

    def test_moved_in_the_list(self):
        sl = songs.SongList(self.folder)
        ids = [sl.add(pcm(1, k + 1), str(k))["id"] for k in range(3)]
        sl.move(ids[2], 0)
        self.assertEqual([s["name"] for s in songs.SongList(self.folder).songs], ["2", "0", "1"])

    def test_a_broken_list_file_is_an_empty_list(self):
        self.folder.mkdir(parents=True)
        (self.folder / "list.json").write_text("{not json")
        self.assertEqual(songs.SongList(self.folder).songs, [])



class SaveVibeToTheHouse(unittest.TestCase):
    """Save to the house reads the house desk's own settings for the vibe, puts only Peter's changes on top and saves
    with the phone app's vibe_save; a desk that answers without saving it is a failure. Tested against a stand-in desk
    on this computer: never the Pi."""

    HOUSE = {"id": "groove", "name": "Groove", "mine": False, "changed": True,
             "dials": {"contrast": 0.5, "pulse": 0.4, "motion": 0.6, "colour": 0.5, "darkness": 0.3, "attack": 0.5, "fade": 0.5},
             "bar": ["chase", "ripple"], "room": ["rise"], "colours": "palette"}

    def stand_in(self, answer="groove", have=True):
        """A stand-in house desk: its snapshot first (as the real one sends on connecting), then its answer."""
        import websockets
        self.got = []

        async def desk(ws):
            await ws.send(json.dumps({"type": "state", "vibes": {"list": [self.HOUSE] if have else []}}))
            self.got.append(json.loads(await ws.recv()))
            await ws.send(json.dumps([{"type": "state"}]))                # the desk's own chatter first
            await ws.send(json.dumps({"type": "vibe_saved", "vibe": answer}))
        return websockets.serve(desk, "127.0.0.1", 0)

    def send(self, changes, **kw):
        import asyncio
        from tools.virtual_room import server

        async def run():
            async with self.stand_in(**kw) as srv:
                port = srv.sockets[0].getsockname()[1]
                return await server.save_vibe_to_house("groove", changes, host=f"127.0.0.1:{port}")
        return asyncio.run(run())

    def test_only_his_changes_on_top_of_the_houses_own(self):
        done = self.send({"dials": {"pulse": 0.9}, "bar": {"add": ["sparkle"], "remove": ["ripple"]}})
        self.assertEqual(done["vibe"], "groove")
        sent = self.got[0]
        self.assertEqual((sent["type"], sent["vibe"]), ("vibe_save", "groove"))
        want = {**self.HOUSE["dials"], "pulse": 0.9}
        self.assertEqual(sent["settings"]["dials"], want)                   # the others as the house has them
        self.assertEqual(sent["settings"]["bar"], ["chase", "sparkle"])
        self.assertEqual(sent["settings"]["room"], ["rise"])
        self.assertEqual(sent["settings"]["colours"], "palette")

    def test_a_refusal_is_not_saved(self):
        from tools.virtual_room import server
        with self.assertRaises(server.HouseRefused):
            self.send({"dials": {"pulse": 0.9}}, answer=None)

    def test_a_vibe_the_house_hasnt_got(self):
        from tools.virtual_room import server
        with self.assertRaises(server.HouseRefused):
            self.send({"dials": {"pulse": 0.9}}, have=False)
        self.assertEqual(self.got, [])                                      # nothing sent

    def test_only_a_vibe_and_real_dials(self):
        import asyncio
        from tools.virtual_room import server
        for bad in ("../x", "auto", "", "my-a b"):
            with self.assertRaises(ValueError):
                asyncio.run(server.save_vibe_to_house(bad, {}, host="127.0.0.1:9"))
        for bad in ({"dials": {"volume": 0.5}}, {"dials": {"pulse": 2}}, {"dials": {"pulse": "x"}}, {"bar": {"add": [3]}}):
            with self.assertRaises(ValueError):
                server.merge_vibe(self.HOUSE, bad)

    def test_only_this_page_can_ask(self):
        from tools.virtual_room import server
        ok = {"content-type": "application/json", "origin": "http://127.0.0.1:8766", "host": "127.0.0.1:8766"}
        self.assertTrue(server.same_site_json(ok))
        self.assertFalse(server.same_site_json({**ok, "content-type": "application/x-www-form-urlencoded"}))
        self.assertFalse(server.same_site_json({**ok, "content-type": "text/plain"}))
        self.assertFalse(server.same_site_json({**ok, "origin": "https://evil.example"}))
        self.assertFalse(server.same_site_json({k: v for k, v in ok.items() if k != "origin"}))

    def test_the_endpoint(self):
        """Through the server's own route: a form from elsewhere is refused before anything is sent; a refusal is a 502
        that says so."""
        import asyncio
        import tempfile as tf
        from starlette.requests import Request
        from tools.virtual_room import server

        def request(body: bytes, headers: dict) -> Request:
            scope = {"type": "http", "method": "POST", "path": "/api/house/vibe", "query_string": b"",
                     "headers": [(k.encode(), v.encode()) for k, v in headers.items()]}

            async def receive():
                return {"type": "http.request", "body": body, "more_body": False}
            return Request(scope, receive)

        with tf.TemporaryDirectory() as d:
            room = server.Room(Path(d), Path(d), "test")
            route = next(r for r in server.make_app(room, {}).routes if getattr(r, "path", "") == "/api/house/vibe")
            here = {"host": "127.0.0.1:8766", "origin": "http://127.0.0.1:8766", "content-type": "application/json"}

            async def run():
                async with self.stand_in(answer=None) as srv:
                    room.house_host = f"127.0.0.1:{srv.sockets[0].getsockname()[1]}"
                    form = await route.endpoint(request(b"vibe=groove", {**here, "content-type": "application/x-www-form-urlencoded"}))
                    elsewhere = await route.endpoint(request(b"{}", {**here, "origin": "https://evil.example"}))
                    refused = await route.endpoint(request(json.dumps({"vibe": "groove", "changes": {"dials": {"pulse": 0.9}}}).encode(), here))
                    return form, elsewhere, refused
            form, elsewhere, refused = asyncio.run(run())
        self.assertEqual((form.status_code, elsewhere.status_code), (403, 403))
        self.assertEqual(refused.status_code, 502)
        self.assertIn("didn't take it", json.loads(refused.body)["error"])


if __name__ == "__main__":
    unittest.main()
