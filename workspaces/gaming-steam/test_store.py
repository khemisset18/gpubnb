"""Programs downloaded from their publisher: nothing here touches the Internet."""
import hashlib
import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import gpubnb_store as store

HERE = Path(__file__).parent
SUM = "ab" * 32


class Answer(io.BytesIO):
    def __init__(self, data: bytes, size: int | None = None) -> None:
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data) if size is None else size)}


def archive() -> bytes:
    """A publisher's archive with one program inside."""
    box = io.BytesIO()
    with tarfile.open(fileobj=box, mode="w:xz") as pack:
        script = b"#!/bin/sh\n"
        entry = tarfile.TarInfo("outil/outil")
        entry.size, entry.mode = len(script), 0o755
        pack.addfile(entry, io.BytesIO(script))
    return box.getvalue()


class StoreTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def get(self, data: bytes, wanted: str, room: int = 10**9, stopped: bool = False, size: int | None = None) -> Path:
        target = self.folder / "fichier"
        store.download("https://x/f", wanted, target, lambda _done, _size: None, lambda: stopped, room,
                       lambda _url, _start: Answer(data, size))
        return target

    def test_a_download_that_is_cut_goes_on_where_it_stopped(self) -> None:
        data, asked, target = bytes(range(256)) * 40, [], self.folder / "fichier"
        for whole in (False, True):  # some sites only give whole files
            asked.clear()

            def site(_url: str, start: int, whole: bool = whole) -> Answer:
                asked.append(start)
                if len(asked) == 2:
                    raise TimeoutError
                start = 0 if whole else start
                answer = Answer(data[start:] if len(asked) > 2 else data[:3000], len(data) - start)
                answer.status = 206 if start else 200
                return answer

            with mock.patch.object(store.time, "sleep"):
                store.download("https://x/f", hashlib.sha256(data).hexdigest(), target, lambda _done, _size: None, lambda: False, 10**9, site)
            self.assertEqual(target.read_bytes(), data)
            self.assertEqual(asked, [0, 3000, 3000])
            target.unlink()
        with mock.patch.object(store.time, "sleep") as waited, self.assertRaises(store.StoreError):
            store.download("https://x/f", SUM, target, lambda _done, _size: None, lambda: False, 10**9, mock.Mock(side_effect=TimeoutError))
        self.assertEqual(waited.call_count, (store.TRIES - 1) * store.PAUSE_SECONDS)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_only_the_publisher_s_own_file_is_kept(self) -> None:
        data = b"programme"
        self.assertEqual(self.get(data, hashlib.sha256(data).hexdigest()).read_bytes(), data)
        (self.folder / "fichier").unlink()
        for asked in ({"wanted": SUM}, {"wanted": hashlib.sha256(data).hexdigest(), "room": 3},
                      {"wanted": hashlib.sha256(data).hexdigest(), "room": 3, "size": 0},  # a size that is not told
                      {"wanted": hashlib.sha256(data).hexdigest(), "stopped": True}):
            with self.subTest(asked), self.assertRaises(store.StoreError):
                self.get(data, **asked)
            self.assertEqual(list(self.folder.iterdir()), [])

    def test_an_address_that_is_not_secure_is_refused(self) -> None:
        with self.assertRaises(store.StoreError):
            store._open("http://example.com/f")
        with mock.patch.object(store.urllib.request, "urlopen") as opened:
            opened.return_value.geturl.return_value = "http://mirror.example/f"
            with self.assertRaises(store.StoreError):
                store._open("https://example.com/f")

    def test_a_file_without_a_sum_is_refused(self) -> None:
        source = {"kind": "github", "project": "a/b", "file": r"outil-.*\.AppImage"}
        def release(digest: str | None) -> str:
            return json.dumps({"assets": [{"name": "autre.txt"}, {"name": "outil-2.AppImage", "digest": digest,
                                                                 "browser_download_url": "https://x/outil-2.AppImage"}]})
        self.assertEqual(store.find({"source": source}, lambda _url: release("sha256:" + SUM)), [("https://x/outil-2.AppImage", SUM)])
        for digest in (None, "", "md5:12", "sha256:12"):
            with self.subTest(digest), self.assertRaises(store.StoreError):
                store.find({"source": source}, lambda _url, digest=digest: release(digest))

    def test_the_newest_version_and_the_sum_of_the_right_file(self) -> None:
        pages = {"https://x/": 'href="9.2/" href="10.1/"', "https://x/10.1/": 'href="o-10.1.9.AppImage" href="o-10.1.12.AppImage"',
                 "https://x/10.1/SUMS": f"{'cd' * 32}  o-10.1.9.AppImage\n{SUM} *o-10.1.12.AppImage\n"}
        source = {"kind": "folder", "base": "https://x/", "version": r'href="([0-9.]+/)"', "files": [r'o-[0-9.]+\.AppImage(?=")'], "sums": "SUMS"}
        self.assertEqual(store.find({"source": source}, pages.__getitem__), [("https://x/10.1/o-10.1.12.AppImage", SUM)])
        pages["https://x/10.1/SUMS"] = f"{'cd' * 32}  o-10.1.9.AppImage\n"
        with self.assertRaises(store.StoreError):
            store.find({"source": source}, pages.__getitem__)

    def test_install_open_and_remove(self) -> None:
        program = {"id": "outil", "name": "Outil", "spaces": ["bureau"], "source": {}, "open": "outil/outil", "options": ["-a"], "env": {"X": "0"}}
        listing = self.folder / "programs.json"
        listing.write_text(json.dumps({"programs": [program]}), encoding="utf-8")
        one, data = store.Store(listing, self.folder), archive()
        def install(wanted: str) -> None:
            with mock.patch.object(store, "find", return_value=[("https://x/outil.tar.xz", wanted)]), \
                    mock.patch.object(store.download, "__defaults__", (lambda _url, _start: Answer(data),)):
                one.install(program, lambda *_told: None, lambda: False, lambda: 10**9)
        with self.assertRaises(store.StoreError):
            install(SUM)
        self.assertIsNone(one.command(program))
        install(hashlib.sha256(data).hexdigest())
        self.assertEqual(one.command(program), ["env", "X=0", str(one.home / "outil" / "outil" / "outil"), "-a"])
        self.assertEqual([path.name for path in one.home.iterdir()], ["outil"])
        boxed = {**program, "env": {}, "open": "squashfs-root/AppRun"}
        run = one.home / "outil" / "squashfs-root" / "AppRun"
        run.parent.mkdir()
        run.write_bytes(b"#!/bin/sh\n")
        run.chmod(0o755)
        self.assertEqual(one.command(boxed), ["env", f"APPDIR={run.parent}", str(run), "-a"])
        one.remove(program)
        self.assertIsNone(one.command(program))

    def test_the_catalogue_is_complete(self) -> None:
        programs = store.Store(HERE / "programs.json", self.folder).programs
        self.assertEqual(len({program["id"] for program in programs}), len(programs))
        for program in programs:
            with self.subTest(program["id"]):
                self.assertTrue(all(program[name] for name in ("name", "what", "publisher", "licence", "spaces", "open")))
                self.assertEqual(program["source"]["kind"] == "image", program["open"].startswith("/"))
                if program["source"]["kind"] == "image":
                    continue
                self.assertIn(program["source"]["kind"], store.SOURCES)
                self.assertTrue(program["source"].get("base", "https://").startswith("https://"))


if __name__ == "__main__":
    unittest.main()
