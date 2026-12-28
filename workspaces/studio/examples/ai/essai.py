"""Entraîne un petit réseau de neurones sur la carte graphique louée."""
import os
os.environ.setdefault("DEV", "CUDA:PTX")  # parle au pilote sans outil NVIDIA
os.environ.setdefault("TRAINING", "1")
import subprocess
import time
from tinygrad import Device, Tensor, nn

carte = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                       capture_output=True, text=True, check=True).stdout.strip()
print("Carte utilisée :", carte)
assert Device.DEFAULT.startswith("CUDA"), Device.DEFAULT
Tensor.manual_seed(1)
entrees = Tensor.randn(2048, 2).realize()
cible = (entrees[:, 0:1] * entrees[:, 1:2]).realize()  # apprendre à multiplier deux nombres


class Reseau:
    def __init__(self):
        self.a, self.b, self.c = nn.Linear(2, 64), nn.Linear(64, 64), nn.Linear(64, 1)

    def __call__(self, x):
        return self.c(self.b(self.a(x).relu()).relu())


reseau = Reseau()
optimiseur = nn.optim.Adam(nn.state.get_parameters(reseau), lr=0.01)
debut, erreurs = time.time(), []
for etape in range(101):
    optimiseur.zero_grad()
    perte = ((reseau(entrees) - cible) ** 2).mean().backward()
    optimiseur.step()
    if etape % 20 == 0:
        erreurs.append(perte.item())
        print(f"étape {etape:3d}   erreur {erreurs[-1]:.4f}")
print(f"Entraînement terminé en {time.time() - debut:.1f} s sur {carte}")
assert erreurs[-1] < erreurs[0] / 5
