#!/usr/bin/env python3
"""The window of the spaces with a screen: programs to install from their publisher, then to open."""
import os
import queue
import shutil
import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

from gpubnb_store import Store, StoreError

BACKGROUND, CARD, TEXT, SOFT, ACCENT = "#101820", "#1a2530", "#f2f5f7", "#a9b7c3", "#2bb673"
TITLES = {"bureau": "Espace Bureau", "creation": "Espace Création"}
SPACE = os.environ.get("GPUBNB_SPACE", "bureau")
SPACE_MB = int(os.environ.get("GPUBNB_SPACE_MB", 10 * 1024))  # the owner's computer stops the space beyond
KEEP_MB = 500  # unpacking and the renter's own files need room too
HOME = Path(os.environ["HOME"])
NOTICE = ("{name} est un logiciel de {publisher}, pas de GPUbnb.\n\n"
          "• Il sera téléchargé depuis le site officiel de son éditeur, puis vérifié.\n"
          "• Sa licence : {licence}. En l'installant, vous acceptez ses règles.\n"
          "• Tout est effacé à la fin de la location : enregistrez votre travail ailleurs avant.\n\n"
          "Installer {name} ?")

store = Store(Path(os.environ.get("GPUBNB_PROGRAMS", "/usr/local/share/gpubnb-programs.json")), HOME)
told: "queue.Queue[tuple[str, str, int, int]]" = queue.Queue()
stop = threading.Event()
working: str | None = None
free_mb = 0
cards: dict[str, tuple[tk.Label, tk.Button, tk.Button]] = {}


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
            subprocess.Popen(command, start_new_session=True, cwd=HOME, stdout=log, stderr=log)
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
        if here and not busy:
            bin_.pack(side="right", padx=(0, 8))
        else:
            bin_.pack_forget()


def listen() -> None:
    global working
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
    threading.Thread(target=lambda: globals().__setitem__("free_mb", room() // 2**20), daemon=True).start()
    place.configure(text=f"Place libre : {free_mb / 1024:.1f} Go. Tout est effacé à la fin de la location." if free_mb else "")
    root.after(5000, measure)


def forgotten() -> None:
    if not root.winfo_ismapped():
        print("gpubnb-desk: window never shown, starting again", flush=True)
        root.destroy()  # space.sh keeps this program alive


root = tk.Tk()
root.title(f"{TITLES.get(SPACE, 'Espace')} GPUbnb")
root.configure(bg=BACKGROUND, padx=24, pady=18)
root.geometry("760x660+30+20")
tk.Label(root, text=TITLES.get(SPACE, "Espace"), font=("DejaVu Sans", 22, "bold"), fg=TEXT, bg=BACKGROUND).pack(anchor="w")
tk.Label(root, text="Choisissez vos logiciels. Chacun vient du site officiel de son éditeur.", font=("DejaVu Sans", 11),
         fg=TEXT, bg=BACKGROUND).pack(anchor="w", pady=(2, 10))
place = tk.Label(root, font=("DejaVu Sans", 10), fg=SOFT, bg=BACKGROUND)
place.pack(side="bottom", anchor="w", pady=(8, 0))
for one in store.of(SPACE):
    card = tk.Frame(root, bg=CARD, padx=14, pady=5)
    card.pack(fill="x", pady=2)
    words = tk.Frame(card, bg=CARD)
    words.pack(side="left", fill="x", expand=True)
    tk.Label(words, text=one["name"], font=("DejaVu Sans", 13, "bold"), fg=TEXT, bg=CARD).pack(anchor="w")
    line = tk.Label(words, font=("DejaVu Sans", 10), fg=SOFT, bg=CARD, wraplength=440, justify="left")
    line.pack(anchor="w")
    main = tk.Button(card, command=lambda p=one: press(p), font=("DejaVu Sans", 11, "bold"), bg=ACCENT, fg="#06130c",
                     activebackground="#58d39a", relief="flat", width=10, pady=5)
    main.pack(side="right")
    away = tk.Button(card, text="Retirer", command=lambda p=one: remove(p), font=("DejaVu Sans", 10), bg="#2a3947", fg=TEXT, relief="flat", pady=5)
    cards[one["id"]] = (line, main, away)
show()
listen()
measure()
root.after(3000, forgotten)
# The programs live as long as this window: closing it puts it behind them, and it never disappears for good.
root.protocol("WM_DELETE_WINDOW", root.lower)
root.bind("<Unmap>", lambda event: event.widget is root and root.after(200, lambda: (root.deiconify(), root.lower())))
root.mainloop()
