"""Virtual room, round 2b (16 Nov): the freehand pencil's stroke fitting and eraser, and Suggest's seeded vine grower
(tools/virtual_room/web/vinekit.js and vinegrow.js), and since 17 Nov carrying a design onto redrawn walls. They are JavaScript, so the checks are a page (tests/js/vine_test.html)
run in a headless Edge or Chrome, no window shown; skipped where neither is installed."""
import base64
import functools
import http.server
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BROWSERS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
]


def browser():
    for b in BROWSERS:
        if os.path.isfile(b):
            return b
    for name in ("msedge", "google-chrome", "chromium", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


def close_browser(profile: str) -> bool:
    """Ask the headless browser using this profile to quit, over its DevTools socket (Browser.close).

    Newer Edge carries on in a process the test didn't start, so killing the one it did start leaves Edge running; this
    reaches whichever process has the profile. A bare-bones websocket: the handshake, then one masked text frame."""
    try:
        port, path = Path(profile, "DevToolsActivePort").read_text().split()[:2]
        with socket.create_connection(("127.0.0.1", int(port)), timeout=5) as s:
            key = base64.b64encode(os.urandom(16)).decode()
            s.sendall(f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode())
            if b" 101 " not in s.recv(4096):
                return False
            msg, mask = json.dumps({"id": 1, "method": "Browser.close"}).encode(), os.urandom(4)
            assert len(msg) < 126, "one-byte websocket length only"
            s.sendall(bytes([0x81, 0x80 | len(msg)]) + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(msg)))
            try:
                s.recv(4096)
            except OSError:
                pass        # it often drops the socket as it quits: the close was still sent
        return True
    except (OSError, ValueError):
        return False


def end_browser(profile: str, proc: subprocess.Popen) -> None:
    """Make sure the headless browser on this profile is gone: Browser.close (retried while its DevTools port file is
    still being written), and failing that, end every process started with this profile, wherever it ended up."""
    for _ in range(10):
        if close_browser(profile):
            break
        time.sleep(1)
    else:
        if os.name == "nt":
            needle = profile.replace("'", "''")
            subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                            "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and "
                            f"$_.CommandLine.Contains('{needle}') }} | ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force }}"],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=subprocess.CREATE_NO_WINDOW, timeout=30)
        else:
            subprocess.run(["pkill", "-f", profile], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    time.sleep(2)           # it lets go of the profile folder before the folder is removed


class Quiet(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript"}

    def do_POST(self):
        """The test page hands its results back here: newer Edge (158, 20 Nov) runs headless detached from the process
        that started it, so --dump-dom no longer reaches the console and the results can't be read from it."""
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.send_response(204)
        self.end_headers()
        if self.path == "/results":
            self.server.results = body.decode("utf-8")
            self.server.got_results.set()

    def log_message(self, *a):
        pass


@unittest.skipUnless(browser(), "no Edge or Chrome to run the JavaScript checks in")
class VineJavaScript(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(ROOT)))
        server.results, server.got_results = None, threading.Event()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_address[1]}/tests/js/vine_test.html"
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
            # Headless, so no window; muted in case anything ever plays; asked to quit once the page has reported.
            proc = subprocess.Popen([browser(), "--headless=new", "--disable-gpu", "--no-first-run", "--mute-audio",
                                     "--remote-debugging-port=0", f"--user-data-dir={profile}", url],
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                server.got_results.wait(120)
            finally:
                end_browser(profile, proc)
        server.shutdown()
        server.server_close()
        cls.results = json.loads(server.results) if server.results else None

    def test_the_page_ran(self):
        self.assertIsNotNone(self.results, "the test page gave no results")
        self.assertGreaterEqual(len(self.results), 19)

    def test_each_check(self):
        for r in self.results or []:
            with self.subTest(r["name"]):
                self.assertTrue(r["ok"], r["detail"])


if __name__ == "__main__":
    unittest.main()
