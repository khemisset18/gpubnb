#!/usr/bin/env python3
"""The first window of the Gaming space: two buttons and what the renter must know."""
import os
import shutil
import subprocess
import tkinter as tk
from tkinter import messagebox

BACKGROUND, TEXT, ACCENT = "#101820", "#f2f5f7", "#2bb673"
SPACE_MB = int(os.environ.get("GPUBNB_SPACE_MB", 10 * 1024))  # the owner's computer stops the space beyond
NOTICE = (
    "Steam est un logiciel de Valve, pas de GPUunion.\n\n"
    "• Il sera téléchargé depuis le site officiel de Valve.\n"
    "• Vous acceptez vous-même les règles de Steam : usage personnel et non commercial.\n"
    "• Utilisez seulement votre propre compte et vos propres jeux.\n"
    "• Votre mot de passe est tapé sur l'ordinateur du propriétaire : ne continuez que si vous lui faites confiance.\n"
    "• Tout est effacé à la fin de la location.\n\n"
    "Télécharger et installer Steam ?"
)


def start(*command: str) -> None:
    subprocess.Popen(command, start_new_session=True, cwd=os.environ["HOME"])


def play(tries: int = 8) -> None:
    """This game's library is refused its 3D window about every second time: ask again until it opens."""
    game = subprocess.Popen(["/usr/games/etr"], start_new_session=True, cwd=os.environ["HOME"])

    def again(checks: int) -> None:
        if game.poll() is None:
            if checks:
                root.after(500, again, checks - 1)
        elif game.returncode != 0 and tries > 1:
            play(tries - 1)

    root.after(500, again, 120)  # one minute: on a busy computer the refusal comes late


def steam_installed() -> bool:
    return os.path.exists(os.path.expanduser("~/steam-valve/usr/bin/steam"))


def install_steam() -> None:
    if steam_installed():
        start("gpubnb-install-steam")
    elif messagebox.askyesno("Installer Steam", NOTICE):
        start("xterm", "-T", "Installation de Steam", "-fa", "DejaVu Sans Mono", "-fs", "11", "-geometry", "90x14+40+440",
              "-e", "bash", "-c", "gpubnb-install-steam || { echo; echo \"L'installation a échoué.\"; read -r _; }")


root = tk.Tk()
root.title("Espace Gaming GPUunion")
root.configure(bg=BACKGROUND, padx=36, pady=28)
root.geometry("+40+40")
tk.Label(root, text="Espace Gaming", font=("DejaVu Sans", 24, "bold"), fg=TEXT, bg=BACKGROUND).pack(anchor="w")
tk.Label(root, text="Installez Steam avec votre compte, ou essayez d'abord le jeu libre.", font=("DejaVu Sans", 12),
         fg=TEXT, bg=BACKGROUND).pack(anchor="w", pady=(4, 18))
buttons = []
for label, action in (("Installer Steam", install_steam), ("Jouer au jeu d'essai (gratuit)", play)):
    buttons.append(tk.Button(root, text=label, command=action, font=("DejaVu Sans", 14, "bold"), bg=ACCENT, fg="#06130c",
              activebackground="#58d39a", relief="flat", padx=18, pady=10, width=28))
    buttons[-1].pack(anchor="w", pady=5)
space = tk.Label(root, font=("DejaVu Sans", 11), fg=TEXT, bg=BACKGROUND)
space.pack(anchor="w", pady=(10, 0))


def windows_game(note: str = "/tmp/gpubnb-windows-game") -> None:
    """Written by gpubnb-game-box when Steam started a Windows game without Proton."""
    if os.path.exists(note):
        with open(note, encoding="utf-8") as source:
            app, game = source.read().splitlines()[:2]
        root.lift()
        if messagebox.askyesno("Jeu Windows", f"{game} est un jeu Windows : il lui faut Proton, l'outil de Steam.\n\n"
                               "Activer Proton et relancer le jeu ? Steam va redémarrer, et le premier lancement prend "
                               "plusieurs minutes. Certains jeux Windows ne marcheront pas."):
            start("gpubnb-proton", app)
        os.unlink(note)  # after the answer: Steam tries twice, one question is enough
    root.after(1000, windows_game)


def refresh() -> None:
    buttons[0].configure(text="Ouvrir Steam" if steam_installed() else "Installer Steam")
    used = int(subprocess.run(["du", "-sm", os.environ["HOME"]], capture_output=True, text=True, check=False).stdout.split()[0] or 0)
    free = min(shutil.disk_usage(os.environ["HOME"]).free // 2**20, max(0, SPACE_MB - used))
    space.configure(text=f"Place libre pour vos jeux : {free / 1024:.1f} Go. Choisissez un jeu plus petit.")
    root.after(20000, refresh)


def forgotten() -> None:
    if not root.winfo_ismapped():
        print("gpubnb-launcher: window never shown, starting again", flush=True)
        root.destroy()  # space.sh keeps this program alive


root.after(3000, forgotten)
refresh()
windows_game()
root.mainloop()
