"""Local Chromium test with synthetic byte arrays only. No wallet or nodes."""
import functools
import http.server
import os
from pathlib import Path
import tempfile
import threading

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parent
IDENTITY = "a" * 32
OTHER = "b" * 32
DB = "gpubnb-exchange-browser-prototype-v1"


class Fixture(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path == "/":
            body = b"<!doctype html><meta charset=utf-8><title>Storage test</title>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            super().do_GET()


def new_page(context, url):
    page = context.new_page()
    page.goto(url)
    page.evaluate("""async () => {
        const {openExchangeStorage} = await import('/storage.mjs');
        window.storage = await openExchangeStorage();
        window.call = async (method, ...args) => {
            try {
                const result = await storage[method](...args);
                return {revision: result.revision, bytes: [...result.payload]};
            } catch (error) {
                return {error: error.code};
            }
        };
    }""")
    return page


def run():
    handler = functools.partial(Fixture, directory=str(ROOT))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}/"
    try:
        with tempfile.TemporaryDirectory() as profile, sync_playwright() as pw:
            options = {"headless": True}
            if os.environ.get("CHROMIUM_PATH"):
                options["executable_path"] = os.environ["CHROMIUM_PATH"]
            context = pw.chromium.launch_persistent_context(profile, **options)
            try:
                a, b = [new_page(context, url) for _ in range(2)]
                assert a.evaluate("id => call('read', id)", IDENTITY) == {"error": "missing"}
                assert a.evaluate("id => call('commit', id, 1, new Uint8Array([9]))", IDENTITY) == {"error": "missing"}
                for page, data in [(a, 11), (b, 22)]:
                    page.evaluate("""([id, data]) => {
                        window.pending = call('initialize', id, new Uint8Array([data]));
                    }""", [IDENTITY, data])
                initialized = [page.evaluate("pending") for page in [a, b]]
                assert sum(r.get("revision") == 1 for r in initialized) == 1, initialized
                assert sum(r.get("error") == "already-initialized" for r in initialized) == 1
                print("PASS concurrent initialization and missing-state refusal")

                for page, data in [(a, 31), (b, 32)]:
                    page.evaluate("""([id, data]) => {
                        const bytes = new Uint8Array([data]);
                        window.pending = call('commit', id, 1, bytes);
                        bytes[0] = 99;
                    }""", [IDENTITY, data])
                results = [page.evaluate("pending") for page in [a, b]]
                winners = [r for r in results if r.get("revision") == 2]
                assert len(winners) == 1 and winners[0]["bytes"][0] in (31, 32), results
                assert sum(r.get("error") == "revision-conflict" for r in results) == 1, results
                saved = winners[0]
                assert a.evaluate("id => call('read', id)", IDENTITY) == saved
                assert b.evaluate("id => call('read', id)", IDENTITY) == saved
                assert a.evaluate("id => call('commit', id, 2, new Uint8Array([8]))", OTHER) == {"error": "identity-mismatch"}
                assert a.evaluate("id => call('commit', id, 2, new Uint8Array([]))", IDENTITY) == {"error": "invalid-payload"}
                assert a.evaluate("id => call('commit', id, 0, new Uint8Array([8]))", IDENTITY) == {"error": "invalid-revision"}
                assert a.evaluate("id => call('read', id)", IDENTITY) == saved
                print("PASS cross-tab compare-and-commit; copied payload; invalid and stale writes refused")
            finally:
                context.close()

            # A fresh browser process and the same isolated test profile.
            context = pw.chromium.launch_persistent_context(profile, **options)
            try:
                a = new_page(context, url)
                assert a.evaluate("id => call('read', id)", IDENTITY) == saved
                assert a.evaluate("id => call('commit', id, 2, new Uint8Array([41]))", IDENTITY) == {
                    "revision": 3, "bytes": [41]}
                print("PASS state recovered after browser process close")

                # Inject a deliberately invalid record only in the temporary
                # test database. It cannot be silently replaced or reset.
                a.evaluate("""name => new Promise((resolve, reject) => {
                    storage.close();
                    const request = indexedDB.open(name, 1);
                    request.onerror = reject;
                    request.onsuccess = () => {
                        const db = request.result;
                        const tx = db.transaction('snapshots', 'readwrite');
                        tx.objectStore('snapshots').put({format: 99}, 'active');
                        tx.oncomplete = () => { db.close(); resolve(); };
                        tx.onabort = reject;
                    };
                })""", DB)
                a = new_page(context, url)
                assert a.evaluate("id => call('read', id)", IDENTITY) == {"error": "corrupt"}
                assert a.evaluate("id => call('commit', id, 3, new Uint8Array([42]))", IDENTITY) == {"error": "corrupt"}
                assert a.evaluate("id => call('initialize', id, new Uint8Array([42]))", IDENTITY) == {"error": "already-initialized"}
                print("PASS corrupted record fails closed")
                a.evaluate("storage.close()")
                assert a.evaluate("id => call('read', id)", IDENTITY) == {"error": "closed"}
                a.evaluate("""name => new Promise((resolve, reject) => {
                    const request = indexedDB.deleteDatabase(name);
                    request.onsuccess = () => resolve();
                    request.onblocked = () => reject(new Error('test deletion blocked'));
                    request.onerror = reject;
                })""", DB)
                a = new_page(context, url)
                assert a.evaluate("id => call('read', id)", IDENTITY) == {"error": "missing"}
                assert a.evaluate("id => call('commit', id, 3, new Uint8Array([43]))", IDENTITY) == {"error": "missing"}
                print("PASS deleted storage blocks continuation")
            finally:
                context.close()
            print("PASS browser storage prototype; no payment or wallet operations")
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


if __name__ == "__main__":
    run()
