from __future__ import annotations

import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from gpubnb_agent.client import ApiClient, KeptConnectionLost


class KeptConnectionTests(unittest.TestCase):
    def setUp(self) -> None:
        test, self.connections, self.answers = self, set(), []

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self) -> None:
                test.connections.add(self.client_address)
                self.rfile.read(int(self.headers["content-length"]))
                status, body, close = test.answers.pop(0)
                if status:
                    self.send_response(status)
                    self.send_header("content-length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                self.close_connection = close

            def log_message(self, *_args: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.client = ApiClient(f"http://127.0.0.1:{self.server.server_port}")

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def post(self) -> dict:
        return self.client.request_kept("/x", "POST", {"a": 1}, {}, 5)

    def test_requests_share_one_connection(self) -> None:
        self.answers = [(200, b'{"n":1}', False), (204, b"", False), (200, b'{"n":3}', False)]
        self.assertEqual([self.post(), self.post(), self.post()], [{"n": 1}, {}, {"n": 3}])
        self.assertEqual(len(self.connections), 1)

    def test_a_lost_connection_is_reported_and_the_next_one_is_new(self) -> None:
        self.answers = [(200, b"{}", False), (0, b"", True), (200, b'{"n":2}', False)]
        self.post()
        with self.assertRaises(KeptConnectionLost):
            self.post()
        self.assertEqual(self.post(), {"n": 2})
        self.assertEqual(len(self.connections), 2)

    def test_a_refusal_keeps_the_usual_message(self) -> None:
        self.answers = [(429, b"slow down", False)]
        with self.assertRaisesRegex(RuntimeError, "API HTTP 429: slow down"):
            self.post()


if __name__ == "__main__":
    unittest.main()
