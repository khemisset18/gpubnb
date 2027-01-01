"""Programs that the renter downloads from their own publisher, like Steam: none is part of the image.

Every file comes over HTTPS from the publisher's own address and must match the SHA-256 that the publisher
gives. No administrator right is used, everything stays in the renter's home and is erased with the rental.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import urllib.request
from pathlib import Path
from typing import Any, Callable, Iterator

AGENT = "GPUbnb-space"
HEXADECIMAL = re.compile(r"\b[0-9a-f]{64}\b", re.IGNORECASE)
CHUNK = 1 << 20
LARGEST_PAGE = 4 << 20


class StoreError(Exception):
    """Its text is shown to the renter."""


def _open(url: str) -> Any:
    if not url.startswith("https://"):
        raise StoreError("Adresse non sécurisée : téléchargement refusé.")
    answer = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": AGENT}), timeout=30)
    if not answer.geturl().startswith("https://"):  # a mirror must be secure too
        answer.close()
        raise StoreError("Adresse non sécurisée : téléchargement refusé.")
    return answer


def _text(url: str) -> str:
    with _open(url) as answer:
        return str(answer.read(LARGEST_PAGE).decode("utf-8", "replace"))


def _newest(names: Iterator[str] | list[str]) -> str:
    found = sorted(set(names), key=lambda name: [int(number) for number in re.findall(r"\d+", name)])
    if not found:
        raise StoreError("L'éditeur a changé sa page de téléchargement : ce logiciel n'est pas disponible pour l'instant.")
    return found[-1]


def _sum_of(name: str, listing: str) -> str:
    """The sum of this very file, in a list that may name many."""
    lines = [line for line in listing.splitlines() if line.split()[1:2] and line.split()[1].lstrip("*") == name]
    sums = HEXADECIMAL.findall(lines[0]) if lines else []
    if not sums:
        raise StoreError("L'éditeur ne donne pas l'empreinte de ce fichier : téléchargement refusé.")
    return str(sums[0]).lower()


def _github(source: dict[str, str], read: Callable[[str], str]) -> list[tuple[str, str]]:
    release = json.loads(read(f"https://api.github.com/repos/{source['project']}/releases/latest"))
    for asset in release.get("assets", []):
        if re.fullmatch(source["file"], asset["name"]):
            kind, _, value = (asset.get("digest") or "").partition(":")
            if kind != "sha256" or not HEXADECIMAL.fullmatch(value):
                raise StoreError("L'éditeur ne donne pas l'empreinte de ce fichier : téléchargement refusé.")
            return [(asset["browser_download_url"], value.lower())]
    raise StoreError("L'éditeur n'a pas de version pour cet espace en ce moment.")


def _mozilla(source: dict[str, str], read: Callable[[str], str]) -> list[tuple[str, str]]:
    product = source["product"]
    versions = json.loads(read(f"https://product-details.mozilla.org/1.0/{product}_versions.json"))
    version = versions["LATEST_FIREFOX_VERSION" if product == "firefox" else "LATEST_THUNDERBIRD_VERSION"]
    folder = f"https://ftp.mozilla.org/pub/{product}/releases/{version}/"
    name = f"linux-x86_64/fr/{product}-{version}.tar.xz"
    return [(folder + name, _sum_of(name, read(folder + "SHA256SUMS")))]


def _folder(source: dict[str, str], read: Callable[[str], str]) -> list[tuple[str, str]]:
    """A publisher's own folder, one sub-folder for each version."""
    version = _newest(re.findall(source["version"], read(source["base"])))
    folder = source["base"] + version + source.get("below", "")
    page, files = read(folder), []
    for pattern in source["files"]:
        name = _newest(re.findall(pattern, page))
        sums = source["sums"].replace("{name}", name).replace("{release}", re.sub(r"-linux.*", "", name))
        files.append((folder + name, _sum_of(name, read(folder + sums))))
    return files


SOURCES = {"github": _github, "mozilla": _mozilla, "folder": _folder}


def find(program: dict[str, Any], read: Callable[[str], str] = _text) -> list[tuple[str, str]]:
    """The official files of the newest version, each with the sum that its publisher gives."""
    try:
        files = SOURCES[program["source"]["kind"]](program["source"], read)
    except (OSError, ValueError, KeyError) as error:
        raise StoreError("Le site de l'éditeur ne répond pas. Réessayez dans un instant.") from error
    return files


def download(url: str, wanted: str, target: Path, tell: Callable[[int, int], None], stopped: Callable[[], bool],
             room: int, opener: Callable[[str], Any] = _open) -> None:
    partial, digest, done = target.with_suffix(".partiel"), hashlib.sha256(), 0
    try:
        with opener(url) as answer, open(partial, "wb") as output:
            size = int(answer.headers.get("Content-Length") or 0)
            if size > room:
                raise StoreError("Pas assez de place dans votre espace pour ce logiciel.")
            while piece := answer.read(CHUNK):
                if stopped():
                    raise StoreError("Installation annulée.")
                done += len(piece)
                if done > room:
                    raise StoreError("Pas assez de place dans votre espace pour ce logiciel.")
                output.write(piece)
                digest.update(piece)
                tell(done, size)
        if digest.hexdigest() != wanted:
            raise StoreError("Le fichier reçu n'est pas celui de l'éditeur : il a été effacé.")
        partial.replace(target)
    except OSError as error:
        raise StoreError("Le téléchargement s'est arrêté. Réessayez.") from error
    finally:
        partial.unlink(missing_ok=True)


def _run(*command: str, folder: Path) -> None:
    done = subprocess.run(command, cwd=folder, capture_output=True, text=True, check=False)
    if done.returncode:
        print(f"gpubnb-store: {command[0]} {done.returncode} {done.stderr[-500:]}", flush=True)
        raise StoreError("Ce logiciel n'a pas pu être préparé.")


def unpack(file: Path, folder: Path) -> None:
    """No privilege, and nothing of the publisher's is run but the AppImage that opens itself."""
    if file.name.endswith(".AppImage"):
        file.chmod(0o755)
        _run(str(file), "--appimage-extract", folder=folder)
    elif ".tar." in file.name:
        _run("tar", "-xf", str(file), "--no-same-owner", "--no-same-permissions", folder=folder)
        for package in sorted(folder.rglob("*.deb")):
            _run("dpkg-deb", "-x", str(package), str(folder), folder=folder)
            package.unlink()
    else:
        raise StoreError("Ce logiciel n'a pas pu être préparé.")


class Store:
    def __init__(self, catalogue: Path, home: Path) -> None:
        self.programs: list[dict[str, Any]] = json.loads(catalogue.read_text(encoding="utf-8"))["programs"]
        self.home = home / "logiciels"

    def of(self, space: str) -> list[dict[str, Any]]:
        return [program for program in self.programs if space in program["spaces"]]

    def command(self, program: dict[str, Any]) -> list[str] | None:
        """How to open it, once it is installed."""
        for path in sorted((self.home / program["id"]).glob(program["open"])):
            if path.is_file() and os.access(path, os.X_OK):
                # Mozilla's programs: the space allows namespaces (Steam) but not chroot, so they use their sandbox without them.
                settings = [f"{name}={value}" for name, value in program.get("env", {}).items()]
                if path.name == "AppRun":  # what an AppImage that runs unpacked is told of its own place: Krita needs it
                    settings.append(f"APPDIR={path.parent}")
                return [*(["env", *settings] if settings else []), str(path), *program.get("options", [])]
        return None

    def install(self, program: dict[str, Any], tell: Callable[[str, int, int], None], stopped: Callable[[], bool],
                room: Callable[[], int]) -> None:
        final, work = self.home / program["id"], self.home / f".{program['id']}"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        try:
            tell("Recherche de la version officielle…", 0, 0)
            for url, wanted in find(program):
                file = work / url.rsplit("/", 1)[-1]
                download(url, wanted, file, lambda done, size: tell("Téléchargement…", done, size), stopped, room())
                tell("Préparation…", 0, 0)
                unpack(file, work)
                file.unlink()
            if stopped():
                raise StoreError("Installation annulée.")
            shutil.rmtree(final, ignore_errors=True)
            work.rename(final)
            if self.command(program) is None:
                shutil.rmtree(final, ignore_errors=True)
                raise StoreError("Ce logiciel a changé de forme : il n'est pas disponible pour l'instant.")
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def remove(self, program: dict[str, Any]) -> None:
        shutil.rmtree(self.home / program["id"], ignore_errors=True)
