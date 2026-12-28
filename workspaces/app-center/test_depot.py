import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import depot

GOOD, OTHER = "a" * 32, "b" * 32
NAR = "nar/" + "1" * 52 + ".nar.xz"
ASKED = []


class Publisher(BaseHTTPRequestHandler):
    def do_GET(self):
        ASKED.append(self.path)
        if self.path == f"/{GOOD}.narinfo":
            body = f"StorePath: /nix/store/{GOOD}-tool-1\nURL: {NAR}\nFileSize: 1000\nNarSize: 3000\n".encode()
        elif self.path == "/" + NAR:
            body = b"x" * 1000
        else:
            return self.send_error(404)
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def log_message(self, *_args):
        pass


def serve(kind):
    server = ThreadingHTTPServer(("127.0.0.1", 0), kind)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


class DepotTests(unittest.TestCase):
    def setUp(self):
        ASKED.clear()
        self.publisher, address = serve(Publisher)
        self.door, self.address = serve(depot.handler(depot.Depot({GOOD}, 1500, address)))

    def tearDown(self):
        for server in (self.publisher, self.door):
            server.shutdown(); server.server_close()

    def get(self, path):
        try:
            with urllib.request.urlopen(self.address + path, timeout=5) as reply:
                return reply.status, reply.read()
        except urllib.error.HTTPError as error:
            return error.code, b""

    def test_an_approved_package_arrives_whole(self):
        self.assertEqual(self.get(f"/{GOOD}.narinfo")[0], 200)
        self.assertEqual(self.get("/" + NAR), (200, b"x" * 1000))

    def test_anything_outside_the_catalogue_never_reaches_the_internet(self):
        for path in (f"/{OTHER}.narinfo", "/" + NAR, "/nar/../secret", "/", f"/{GOOD}.narinfo?x=1", "/log/abc", "//example.com/"):
            self.assertEqual(self.get(path)[0], 404, path)
        self.assertEqual(ASKED, [])

    def test_the_allowance_of_the_session_is_enforced(self):
        self.get(f"/{GOOD}.narinfo")
        self.assertEqual([self.get("/" + NAR)[0], self.get("/" + NAR)[0]], [200, 404])

    def test_only_reading_is_possible(self):
        request = urllib.request.Request(self.address + f"/{GOOD}.narinfo", data=b"x", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(request, timeout=5)
        self.assertEqual(refused.exception.code, 501)

    def test_only_installable_applications_are_approved(self):
        apps = [{"status": "installable", "packages": [GOOD + "-tool-1"]}, {"status": "review", "packages": [OTHER + "-x"]}]
        self.assertEqual(depot.approved_names({"apps": apps}), {GOOD})


if __name__ == "__main__":
    unittest.main()
