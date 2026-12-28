#!/usr/bin/env python3
"""Installs, removes and follows applications inside one workspace, without administrator rights.

gpubnb-apps list | install ID | remove ID | run ID
Packages come through the depot, carry the publisher's signature, and live in /nix, a volume
erased with the session.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path

SIGNED_BY = "cache.nixos.org-1:6NCHdD59X431o0gWypbMrAURkbJ16ZPMQFGspcDShjY="
MARGIN = 512 << 20


class InstallError(Exception):
    """Its text is a stable code; the page shows the sentence in the renter's language."""


class Apps:
    def __init__(self, catalogue: dict, store: Path = Path("/nix/store"), roots: Path | None = None,
                 depot: str = "http://depot:8080", keys: str = SIGNED_BY) -> None:
        self.apps = {app["id"]: app for app in catalogue["apps"]}
        self.store, self.roots = store, roots or Path.home() / ".gpubnb-apps"
        self.options = ["--option", "substituters", depot, "--option", "trusted-public-keys", keys, "--option", "require-sigs", "true",
                        "--option", "build-users-group", "", "--option", "sandbox", "false", "--option", "max-jobs", "0"]
        self.running: dict[str, subprocess.Popen] = {}
        self.lock = threading.Lock()

    def app(self, name: str) -> dict:
        app = self.apps.get(name)
        if not app or app["status"] != "installable":
            raise InstallError("not_installable")
        return app

    def installed(self, name: str) -> bool:
        return (self.roots / name).is_symlink() and (self.roots / name).exists()

    def progress(self, name: str) -> float:
        """Share of the packages already in place; a package appears only once it is complete."""
        packages = self.app(name)["packages"]
        return sum((self.store / package).exists() for package in packages) / len(packages)

    def install(self, name: str) -> None:
        app = self.app(name)
        missing = 1 - self.progress(name)
        if shutil.disk_usage(self.store).free < app["diskBytes"] * missing + MARGIN:
            raise InstallError("disk_full")
        self.roots.mkdir(parents=True, exist_ok=True)
        # Without this folder Nix silently uses another place, where programs do not start.
        (self.store.parent / "var/nix").mkdir(parents=True, exist_ok=True)
        with self.lock:
            if self.running:
                raise InstallError("another_install_running")
            process = subprocess.Popen(["nix-store", *self.options, "--realise", app["path"], "--add-root", str(self.roots / name), "--indirect"],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, start_new_session=True)
            self.running[name] = process
        try:
            errors = process.communicate()[1]
        finally:
            with self.lock:
                self.running.pop(name, None)
        if process.returncode < 0:
            raise InstallError("cancelled")
        if process.returncode:
            print(errors[-2000:], file=sys.stderr)
            raise InstallError("signature_refused" if "not signed by" in errors else "download_failed")
        if not self.installed(name):
            raise InstallError("download_failed")

    def cancel(self, name: str) -> bool:
        with self.lock:
            process = self.running.get(name)
        if not process:
            return False
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            return False
        return True

    def remove(self, name: str) -> None:
        self.app(name)
        (self.roots / name).unlink(missing_ok=True)
        subprocess.run(["nix-store", *self.options, "--gc"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def command(self, name: str) -> list[str]:
        app = self.app(name)
        if not self.installed(name) or not app["command"]:
            raise InstallError("not_installed")
        return [f"{app['path']}/bin/{app['command']}"]


def main() -> int:
    action, name = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else ""
    with open(os.environ.get("GPUBNB_CATALOGUE", "/opt/gpubnb/catalogue.json"), encoding="utf-8") as source:
        apps = Apps(json.load(source))
    try:
        if action == "list":
            for app in apps.apps.values():
                print(app["id"], app["status"], "installed" if apps.installed(app["id"]) else "-", sep="\t")
        elif action == "install":
            apps.install(name)
        elif action == "remove":
            apps.remove(name)
        elif action == "run":
            command = apps.command(name) + sys.argv[3:]
            os.execv(command[0], command)
        else:
            return 2
    except InstallError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
