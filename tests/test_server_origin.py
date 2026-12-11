"""Only the desk's own page, or something that isn't a web page (the app, the widget, the tools), may drive the desk.
No lights, no network."""
import asyncio
import unittest
from types import SimpleNamespace

from lightdesk import server


class FakeSocket:
    def __init__(self, origin=None, host="192.168.1.121:8000"):
        self.headers = {"host": host, **({"origin": origin} if origin else {})}
        self.accepted = self.closed = False

    async def accept(self):
        self.accepted = True

    async def close(self, code=1000):
        self.closed = code


class SameSite(unittest.TestCase):
    def test_who_may_reach_the_desk(self):
        host = "192.168.1.121:8000"
        for origin, ok in ((None, True),                              # the app, the widget, the tools
                           ("http://192.168.1.121:8000", True),      # the desk's own page
                           ("http://localhost:8090", True),           # a page being worked on, on this computer
                           ("https://evil.example", False),
                           ("http://192.168.1.121.evil.example", False),
                           ("null", False)):                          # a page from a file or a sandbox
            self.assertEqual(server.same_site(origin, host), ok, origin)

    def test_the_desks_own_addresses(self):
        for host in ("192.168.1.121:8000", "192.168.1.115:8000"):
            self.assertTrue(server.same_site(f"http://{host}", host), host)
        self.assertTrue(server.same_site("http://lightpi:8000", "lightpi:8000"))
        self.assertTrue(server.same_site("http://lightpi.local:8000", "lightpi.local:8000"))

    def test_a_public_name_pointed_at_the_desk_is_refused(self):
        """DNS rebinding: a bad site points its own name at the Pi, so Origin and Host agree."""
        for name in ("evil.example", "evil.example:8000", "lightpi.example.ts.net.evil.example", "local.evil.example"):
            self.assertFalse(server.same_site(f"http://{name}", name), name)

    def test_through_tailscale(self):
        name = "lightpi.example.ts.net"
        self.assertTrue(server.same_site(f"https://{name}", name))
        self.assertTrue(server.same_site(f"https://{name}", "127.0.0.1:8000", name))   # the proxy's forwarded name

    def test_a_page_from_elsewhere_is_refused_before_anything_happens(self):
        ws = FakeSocket("https://evil.example")
        asyncio.run(server.ws_endpoint(ws))
        self.assertFalse(ws.accepted)
        self.assertEqual(ws.closed, 1008)
        self.assertNotIn(ws, server.clients)

    def test_a_post_from_elsewhere_is_refused(self):
        request = SimpleNamespace(method="POST", headers={"host": "192.168.1.121:8000", "origin": "https://evil.example"})

        async def never(_):
            raise AssertionError("it got through")
        self.assertEqual(asyncio.run(server.no_stale_pages(request, never)).status_code, 403)


if __name__ == "__main__":
    unittest.main()
