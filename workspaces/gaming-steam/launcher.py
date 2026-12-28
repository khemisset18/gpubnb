#!/usr/bin/env python3
"""The first window of the Gaming space: two buttons and what the renter must know."""
import os
import subprocess
import tkinter as tk
from tkinter import messagebox

BACKGROUND, TEXT, ACCENT = "#101820", "#f2f5f7", "#2bb673"
NOTICE = (
    "Steam est un logiciel de Valve, pas de GPUbnb.\n\n"
    "• Il sera téléchargé depuis le site officiel de Valve.\n"
    "• Vous acceptez vous-même les règles de Steam : usage personnel et non commercial.\n"
    "• Utilisez seulement votre propre compte et vos propres jeux.\n"
    "• Votre mot de passe est tapé sur l'ordinateur du propriétaire : ne continuez que si vous lui faites confiance.\n"
    "• Tout est effacé à la fin de la location.\n\n"
    "Télécharger et installer Steam ?"
)


def start(*command: str) -> None:
    subprocess.Popen(command, start_new_session=True, cwd=os.environ["HOME"])


def play() -> None:
    """The very first 3D window of a space is sometimes refused: ask a second time."""
    def again() -> None:
        if game.poll() not in (None, 0):
            start("/usr/games/etr")

    game = subprocess.Popen(["/usr/games/etr"], start_new_session=True, cwd=os.environ["HOME"])
    root.after(4000, again)


def install_steam() -> None:
    if messagebox.askyesno("Installer Steam", NOTICE):
        start("xterm", "-T", "Installation de Steam", "-fa", "DejaVu Sans Mono", "-fs", "11", "-geometry", "90x14+40+440",
              "-e", "bash", "-c", "gpubnb-install-steam || { echo; echo \"L'installation a échoué.\"; read -r _; }")


root = tk.Tk()
root.title("Espace Gaming GPUbnb")
root.configure(bg=BACKGROUND, padx=36, pady=28)
root.geometry("+40+40")
tk.Label(root, text="Espace Gaming", font=("DejaVu Sans", 24, "bold"), fg=TEXT, bg=BACKGROUND).pack(anchor="w")
tk.Label(root, text="Installez Steam avec votre compte, ou essayez d'abord le jeu libre.", font=("DejaVu Sans", 12),
         fg=TEXT, bg=BACKGROUND).pack(anchor="w", pady=(4, 18))
for label, action in (("Installer Steam", install_steam), ("Jouer au jeu d'essai (gratuit)", play)):
    tk.Button(root, text=label, command=action, font=("DejaVu Sans", 14, "bold"), bg=ACCENT, fg="#06130c",
              activebackground="#58d39a", relief="flat", padx=18, pady=10, width=28).pack(anchor="w", pady=5)
root.mainloop()
