import json
import unittest
from pathlib import Path

from catalogue import status
from closure import ROYALTY
from gpubnb_apps import Apps, InstallError

CATALOGUE = json.loads(Path(__file__).with_name("catalogue.json").read_text(encoding="utf-8"))
FREE = {"licences": [{"spdx": "MIT", "name": "MIT", "free": True}], "broken": False, "insecure": False}
CLEAN = {"available": True, "royalty": []}


class CatalogueTests(unittest.TestCase):
    def test_every_doubt_keeps_an_application_out(self):
        closed = {**FREE, "licences": [{"spdx": None, "name": "Unfree", "free": False}]}
        self.assertEqual(status("window", FREE, CLEAN), ("installable", None))
        for kind, facts, closure, expected in (
            ("window", None, CLEAN, "not_packaged"), ("window", closed, CLEAN, "licence_not_free"),
            ("window", {**FREE, "licences": []}, CLEAN, "licence_not_free"), ("window", {**FREE, "insecure": True}, CLEAN, "known_problem"),
            ("window", FREE, {"available": False}, "no_official_build"), ("python", FREE, CLEAN, "needs_integration"),
            ("window", FREE, {"available": True, "royalty": ["x264"]}, "royalty_formats"), ("host", FREE, CLEAN, "prepared_by_gpubnb")):
            state, reason = status(kind, facts, closure)
            self.assertNotEqual(state, "installable")
            self.assertEqual(reason, expected)

    def test_the_committed_catalogue_keeps_its_promises(self):
        self.assertEqual(len({app["id"] for app in CATALOGUE["apps"]}), len(CATALOGUE["apps"]))
        for app in CATALOGUE["apps"]:
            self.assertEqual(app["status"] == "installable", bool(app["path"]), app["id"])
            self.assertEqual([p for p in app["packages"] if ROYALTY.search(p)], [], app["id"])
            if app["status"] == "installable":
                self.assertIn(app["path"].removeprefix("/nix/store/"), app["packages"])
                self.assertTrue(app["command"] and app["licences"] and app["downloadBytes"] and app["diskBytes"], app["id"])
            else:
                self.assertTrue(app["reason"], app["id"])

    def test_nothing_else_can_be_installed(self):
        apps = Apps(CATALOGUE)
        for name in ("steam", "firefox", "../../bin/sh", "", "--help"):
            with self.assertRaisesRegex(InstallError, "not_installable"):
                apps.install(name)


if __name__ == "__main__":
    unittest.main()
