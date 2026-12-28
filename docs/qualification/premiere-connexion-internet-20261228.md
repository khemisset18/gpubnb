# Première location VS Code par Internet, 28 décembre 2026

Le locataire, sur le PC 2, a loué la GTX 1650 du PC 1 par Internet, à 0 SOL. Dans l'espace ouvert dans son navigateur,
il a lancé `nvidia-smi` et envoyé ce résultat :

```
coder@b0183e7a04e6:/workspace$ nvidia-smi
Mon Dec 28 08:25:59 2026
NVIDIA-SMI 610.59    KMD Version: 610.91    CUDA UMD Version: 13.3
GPU 0  NVIDIA GeForce GTX 1650    Bus-Id 00000000:01:00.0
67C  P8  5W / 30W    0MiB / 4096MiB    0 %
No running processes found
```

(Tableau de `nvidia-smi` remis en lignes ; valeurs inchangées. Heure en UTC.)

Vérifié le même jour sur le PC 1 : `b0183e7a04e6` était bien le numéro du conteneur qui tournait sur cet ordinateur.
Après l'arrêt, conteneurs et fichiers étaient effacés et la carte de nouveau disponible.

Ce que cela prouve : la connexion, l'accès à la bonne carte et le nettoyage, pour l'espace VS Code. Cela ne prouve ni la
tenue dans la durée, ni les autres espaces.
