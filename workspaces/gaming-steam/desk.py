#!/usr/bin/env python3
"""The window of the spaces with a screen: programs to install from their publisher, and the files to take home."""
import os
import queue
import shutil
import socket
import subprocess
import threading
import tkinter as tk
import zipfile
from pathlib import Path
from tkinter import messagebox
from urllib.parse import quote

from gpubnb_files import PORT, saved
from gpubnb_store import Store, StoreError

BACKGROUND, CARD, TEXT, SOFT, ACCENT = "#101820", "#1a2530", "#f2f5f7", "#a9b7c3", "#2bb673"
TITLES = {"bureau": "Espace Bureau", "creation": "Espace Création", "video": "Espace Vidéo", "audio": "Espace Audio",
          "code": "Espace Code", "donnees": "Espace Données", "ia": "Espace IA", "securite": "Espace Sécurité",
          "mobile": "Espace Mobile", "plans": "Espace Plans 3D"}
SPACE = os.environ.get("GPUBNB_SPACE", "bureau")
SPACE_MB = int(os.environ.get("GPUBNB_SPACE_MB", 10 * 1024))  # the owner's computer stops the space beyond
KEEP_MB = 500  # unpacking and the renter's own files need room too
HOME = Path(os.environ["HOME"])
SAVED = HOME / "Enregistrer"
ALL = HOME / ".gpubnb-Mes fichiers GPUunion.zip"  # the page drops the hidden part of the name
SENT = {"ok": "Envoyé. Cliquez sur « Enregistrer sur cet ordinateur », en haut à droite.", "page": "La page de l'espace n'est pas prête. Réessayez dans un instant.",
        "refused": "Trop gros sans la liaison directe. Réessayez quand elle est revenue.",
        "absent": "Ce fichier n'existe plus.", "changed": "Ce fichier est en cours d'enregistrement. Réessayez."}
# A project is only the recipe of the work: it was taken for the finished video in a real rental.
PROJECTS = {".mlt": "la vidéo", ".kdenlive": "la vidéo", ".osp": "la vidéo", ".aup3": "le son"}
NOTICE = ("{name} est un logiciel de {publisher}, pas de GPUunion.\n\n"
          "• Il sera téléchargé depuis le site officiel de son éditeur, puis vérifié.\n"
          "• Sa licence : {licence}. En l'installant, vous acceptez ses règles.\n"
          "• Tout est effacé à la fin de la location : téléchargez vos fichiers avant, avec la colonne « Enregistrer ».\n\n"
          "Installer {name} ?")

store = Store(Path(os.environ.get("GPUBNB_PROGRAMS", "/usr/local/share/gpubnb-programs.json")), HOME)
told: "queue.Queue[tuple[str, str, int, int]]" = queue.Queue()
stop = threading.Event()
working: str | None = None
free_mb = 0
cards: dict[str, tuple[tk.Label, tk.Button, tk.Button]] = {}
mine: list[tuple[Path, int, float]] = []
drawn: object = None
sending = False
news: "queue.Queue[str]" = queue.Queue()


def weight(size: int) -> str:
    return f"{size / 1e9:.1f} Go" if size >= 1e9 else f"{size / 1e6:.1f} Mo" if size >= 1e5 else f"{max(1, size // 1000)} Ko"


def give(path: Path) -> str:
    with socket.create_connection(("127.0.0.1", PORT)) as line:
        line.sendall(f"p {quote(str(path))}\n".encode())
        return line.makefile().readline().strip()


def pack() -> Path:
    """Every file of the renter in one, for the browser to receive once."""
    if sum(size for _, size, _ in mine) > room():
        raise OSError("place")
    with zipfile.ZipFile(ALL, "w", strict_timestamps=False) as whole:
        for path, _, _ in mine:
            whole.write(path, path.relative_to(HOME))
    return ALL


def send(path: Path | None) -> None:
    """path: one file, or None for all of them."""
    global sending
    if sending:
        return
    sending = True
    fate.configure(text="Envoi en cours…")

    def go() -> None:
        try:
            news.put(SENT.get(give(path or pack()), "L'envoi a été coupé. Réessayez."))
        except OSError as error:
            print(f"gpubnb-desk: {type(error).__name__}: {error}", flush=True)
            news.put("Pas assez de place pour tout réunir : téléchargez un fichier à la fois." if not path else "L'envoi n'a pas pu se faire. Réessayez.")
        finally:
            ALL.unlink(missing_ok=True)

    threading.Thread(target=go, daemon=True).start()
    draw()


def draw() -> None:
    """The renter's files, newest first."""
    global drawn
    if drawn == (mine, sending):
        return
    drawn = (mine, sending)
    for row in rows.winfo_children():
        row.destroy()
    state = "disabled" if sending else "normal"
    for path, size, _ in mine:
        row = tk.Frame(rows, bg=CARD)
        row.pack(fill="x", pady=2)
        tk.Button(row, text="Télécharger", state=state, command=lambda p=path: send(p), font=("DejaVu Sans", 9, "bold"), bg=ACCENT,
                  fg="#06130c", activebackground="#58d39a", relief="flat", pady=3).pack(side="right", padx=6, pady=6)
        name = path.name if len(path.name) < 24 else f"{path.name[:13]}…{path.name[-8:]}"
        result = PROJECTS.get(path.suffix.lower())
        note = f"\nProjet : pour {result},\nfaites « Exporter »." if result else ""
        tk.Label(row, text=f"{name}\n{weight(size)}{note}", font=("DejaVu Sans", 9), fg=TEXT, bg=CARD, justify="left").pack(side="left", padx=8)
    if not mine:
        tk.Label(rows, text="Aucun fichier pour l'instant.\n\nDans vos logiciels, enregistrez\ndans le dossier « Enregistrer » :\nvos fichiers apparaîtront ici.",
                 font=("DejaVu Sans", 10), fg=SOFT, bg=BACKGROUND, justify="left").pack(anchor="w", pady=8)
    every.configure(state=state if mine else "disabled")


def look() -> None:
    global mine, free_mb
    mine = saved(HOME)
    free_mb = room() // 2**20


def room() -> int:
    used = int(subprocess.run(["du", "-sm", str(HOME)], capture_output=True, text=True, check=False).stdout.split()[0] or 0)
    return max(0, min(shutil.disk_usage(HOME).free // 2**20, SPACE_MB - used) - KEEP_MB) * 2**20


def work(program: dict) -> None:
    try:
        store.install(program, lambda text, done, size: told.put((program["id"], text, done, size)), stop.is_set, room)
        told.put((program["id"], "fini", 0, 0))
    except StoreError as error:
        told.put((program["id"], f"erreur:{error}", 0, 0))
    except Exception as error:  # the window must never stay on "Préparation" for good
        print(f"gpubnb-desk: {type(error).__name__}: {error}", flush=True)
        told.put((program["id"], "erreur:Ce logiciel n'a pas pu être installé.", 0, 0))


def press(program: dict) -> None:
    global working
    command = store.command(program)
    if working == program["id"]:
        stop.set()
    elif command:
        with open(f"/tmp/{program['id']}.log", "ab") as log:
            subprocess.Popen(command, start_new_session=True, cwd=SAVED if SAVED.is_dir() else HOME, stdout=log, stderr=log)
        cards[program["id"]][0].configure(text="Ouverture… La première fois peut prendre une minute.")
        root.after(15000, show)
    elif working is None and messagebox.askyesno(f"Installer {program['name']}", NOTICE.format(**program)):
        working = program["id"]
        stop.clear()
        threading.Thread(target=work, args=(program,), daemon=True).start()
        show()


def remove(program: dict) -> None:
    if working is None and messagebox.askyesno("Retirer", f"Retirer {program['name']} ? Vos documents restent."):
        store.remove(program)
        show()


def show() -> None:
    for program in store.of(SPACE):
        text, button, bin_ = cards[program["id"]]
        here = store.command(program) is not None
        busy = working == program["id"]
        if not busy:
            text.configure(text=program["what"], fg=SOFT)
        button.configure(text="Annuler" if busy else "Ouvrir" if here else "Installer",
                         state="normal" if busy or here or working is None else "disabled")
        if here and not busy and not program["open"].startswith("/"):
            bin_.pack(side="right", padx=(0, 8))
        else:
            bin_.pack_forget()


def listen() -> None:
    global working, sending
    while not news.empty():
        fate.configure(text=news.get())
        sending = False
    draw()
    last: dict[str, tuple[str, int, int]] = {}
    while not told.empty():
        name, text, done, size = told.get()
        last[name] = (text, done, size)
    for name, (text, done, size) in last.items():
        if text == "fini" or text.startswith("erreur:"):
            working = None
            show()
            if text != "fini":
                cards[name][0].configure(text=text.partition(":")[2], fg="#ffb09d")
        elif size:
            cards[name][0].configure(text=f"{text} {done * 100 // size} % de {size / 1e6:.0f} Mo", fg=TEXT)
        else:
            cards[name][0].configure(text=text, fg=TEXT)
    root.after(300, listen)


def measure() -> None:
    threading.Thread(target=look, daemon=True).start()
    place.configure(text=f"Place libre : {free_mb / 1024:.1f} Go. Tout est effacé à la fin de la location." if free_mb else "")
    root.after(5000, measure)


def forgotten() -> None:
    if not root.winfo_ismapped():
        print("gpubnb-desk: window never shown, starting again", flush=True)
        root.destroy()  # space.sh keeps this program alive


root = tk.Tk()
root.title(f"{TITLES.get(SPACE, 'Espace')} GPUunion")
root.configure(bg=BACKGROUND, padx=24, pady=12)
root.geometry("1120x600+30+38")
side = tk.Frame(root, bg=BACKGROUND, width=330)
side.pack(side="right", fill="y", padx=(22, 0))
side.pack_propagate(False)
tk.Label(side, text="Enregistrer", font=("DejaVu Sans", 16, "bold"), fg=TEXT, bg=BACKGROUND).pack(anchor="w")
tk.Label(side, text="Vos fichiers. « Télécharger » les envoie sur votre ordinateur.", font=("DejaVu Sans", 10), fg=SOFT, bg=BACKGROUND,
         wraplength=320, justify="left").pack(anchor="w", pady=(2, 8))
fate = tk.Label(side, font=("DejaVu Sans", 10), fg=TEXT, bg=BACKGROUND, wraplength=320, justify="left")
fate.pack(side="bottom", anchor="w", pady=(6, 0))
every = tk.Button(side, text="Tout télécharger", command=lambda: send(None), font=("DejaVu Sans", 11, "bold"), bg="#2a3947", fg=TEXT,
                  relief="flat", pady=6, state="disabled")
every.pack(side="bottom", fill="x", pady=(8, 0))
slide = tk.Scrollbar(side)
slide.pack(side="right", fill="y")
view = tk.Canvas(side, bg=BACKGROUND, highlightthickness=0, yscrollcommand=slide.set)
view.pack(side="left", fill="both", expand=True)
slide.configure(command=view.yview)
rows = tk.Frame(view, bg=BACKGROUND)
inside = view.create_window(0, 0, window=rows, anchor="nw")
rows.bind("<Configure>", lambda _event: view.configure(scrollregion=view.bbox("all")))
view.bind("<Configure>", lambda event: view.itemconfigure(inside, width=event.width))
for button, way in (("<Button-4>", -1), ("<Button-5>", 1)):
    root.bind_all(button, lambda _event, step=way: rows.winfo_height() > view.winfo_height() and view.yview_scroll(step, "units"))
tk.Label(root, text=TITLES.get(SPACE, "Espace"), font=("DejaVu Sans", 22, "bold"), fg=TEXT, bg=BACKGROUND).pack(anchor="w")
tk.Label(root, text="Choisissez vos logiciels. Chacun vient du site officiel de son éditeur.", font=("DejaVu Sans", 11),
         fg=TEXT, bg=BACKGROUND).pack(anchor="w", pady=(2, 10))
place = tk.Label(root, font=("DejaVu Sans", 10), fg=SOFT, bg=BACKGROUND)
place.pack(side="bottom", anchor="w", pady=(8, 0))
for one in store.of(SPACE):
    card = tk.Frame(root, bg=CARD, padx=14, pady=3)
    card.pack(fill="x", pady=2)
    words = tk.Frame(card, bg=CARD)
    words.pack(side="left", fill="x", expand=True)
    tk.Label(words, text=one["name"], font=("DejaVu Sans", 13, "bold"), fg=TEXT, bg=CARD).pack(anchor="w")
    line = tk.Label(words, font=("DejaVu Sans", 10), fg=SOFT, bg=CARD, wraplength=440, justify="left")
    line.pack(anchor="w")
    main = tk.Button(card, command=lambda p=one: press(p), font=("DejaVu Sans", 11, "bold"), bg=ACCENT, fg="#06130c",
                     activebackground="#58d39a", relief="flat", width=10, pady=3)
    main.pack(side="right")
    away = tk.Button(card, text="Retirer", command=lambda p=one: remove(p), font=("DejaVu Sans", 10), bg="#2a3947", fg=TEXT, relief="flat", pady=5)
    cards[one["id"]] = (line, main, away)
show()
listen()
measure()
root.after(3000, forgotten)
# The programs live as long as this window: closing it only hides it, and the bar at the bottom brings it back.
root.protocol("WM_DELETE_WINDOW", root.iconify)
root.mainloop()
