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

## Espace Jeux, même jour

Host beta.99 (`39fc72b6`), serveur `7ea7bc0d`, image `gpubnb-gaming@sha256:fd333155…`. Le locataire a demandé 60 minutes à
0 SOL, le propriétaire a accepté, et l'espace s'est ouvert sur le PC 2 par Internet. Relevé sur le PC 1 pendant la session,
en lecture seulement (heures UTC) :

| Vérification | Résultat |
|---|---|
| Espace prêt, puis ouvert par le locataire | 17:45:35, puis 17:46:32 ; session `RUNNING` |
| Dessin dans l'espace | `D3D12 (NVIDIA GeForce GTX 1650)`, accéléré, OpenGL 4.6 |
| Isolation | système en lecture seule, aucun privilège, aucune capacité ; 4,4 Gio de mémoire et 6 processeurs au plus |
| Réseau du propriétaire | deux adresses de box courantes, Docker et métadonnées : connexion refusée ou sans réponse |
| Internet | dépôt de Valve joignable (200) |
| Écran, image, souris et son | un canal chacun ; ni saturation ni refus HTTP dans le journal du Host |
| Steam | téléchargement lancé par le locataire : environ 600 Mo reçus, 1,5 Go installés à 17:51:58 |

Le locataire a écrit : « ça fonctionne bien, ça rame un peu ». Les images par seconde et le retard qu'il voit ne sont pas
encore notés. La mémoire de la carte affichée par `nvidia-smi` reste à 0 Mo sous WSL et ne prouve rien.

La première acceptation avait échoué (HTTP 500) : la carte était restée retenue par une location Audio arrêtée pendant sa
préparation. Corrigé par la PR #459 ; la carte s'est ensuite libérée seule.

### Suite et fin de la session

| Heure (UTC) | Fait |
|---|---|
| 17:55 | Steam se referme seul après sa mise à jour (« already running »). Le locataire clique une seconde fois. |
| 17:59 | Fenêtre de connexion de Steam ouverte, puis compte du locataire connecté par lui-même. |
| 18:12:05 | Canal du son saturé (256 paquets en attente) pendant un gros téléchargement : les quatre canaux se ferment. |
| 18:13:24 | La page se reconnecte ; écran, image et souris reviennent. |
| 18:14 | Téléchargement de Counter-Strike 2 : 466 Mo sur 6,4 Go. Jamais terminé, jamais lancé. |
| 18:17:52 | Arrêt demandé par le locataire. |
| 18:18:28 | Nettoyage prouvé par le Host ; session `COMPLETED`, raison `USER_STOP`. |

Après l'arrêt, sur le PC 1 : aucun conteneur, volume ni réseau de la session ; aucune location ne tient la carte. Sur le
serveur : carte `STOPPED`, sans location, sans quarantaine ; annonce de nouveau « Disponible ». Le fichier disque de Docker,
lui, ne rétrécit pas tout seul : il restait 7,8 Go libres sur C: contre 15 Go avant la session.

### Ce qui n'allait pas

- **Fluidité** : 17 048 images envoyées en 25 min 32 s, soit **environ 11 par seconde en moyenne**, bureau immobile compris,
  contre 20 à 30 en local. Les premiers envois par le serveur relais ont pris de 0,4 à 1,3 seconde.
- **Vulkan dans Steam** : `vkCreateInstance failed with error -9`, `VK_KHR_surface` absent. Les jeux qui l'exigent ne
  démarreront pas.
- **Place** : 9,2 Go utilisés dans l'espace, pour une limite d'environ 10 Go. Trop peu pour un gros jeu.
- Quatre bureaux virtuels au lieu d'un, et aucun bouton « Ouvrir Steam ».

### Pas encore prouvé

Un vrai jeu Steam lancé, une manette, un jeu Windows, une session d'une heure entière. Les images par seconde affichées sur
le PC 2 n'ont pas été relevées.
