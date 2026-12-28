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

## Espace Données, même jour

Avec le Host beta.98 et l'image `1dd16037…`, le locataire a ouvert l'espace Données depuis le PC 2. L'exemple a démarré
seul et il a envoyé son résultat : prix trouvé 2979 par m² pour une vraie valeur de 3000, qualité 0.97, image
`resultat.png` enregistrée. Conteneur `0eb1fddd93f6`. Aucune coupure de liaison dans le journal du PC 1.

## Espace IA, même jour

Même Host et même image. L'espace s'est ouvert sur le PC 2, l'entraînement a démarré seul et le locataire a envoyé :
`Carte utilisée : NVIDIA GeForce GTX 1650`, erreur de 0.9480 à 0.0010 en 100 étapes,
`Entraînement terminé en 14.0 s sur NVIDIA GeForce GTX 1650`. Conteneur `66dcd6038861`, vu aussi sur le PC 1.
Aucune coupure de liaison, alors que l'essai du matin en avait eu deux.

## Espace Vidéo, même jour

Même Host et même image. Texte envoyé par le locataire depuis le PC 2 : `resultat.webm : vp9,640,360,48` et
`resultat-av1.webm : av1,640,360,48`. Conteneur `254ad335d897`, fichiers vus aussi sur le PC 1. Aucune coupure de liaison.
