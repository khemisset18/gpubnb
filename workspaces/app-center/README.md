# GPUbnb App Center : la base commune

Des images légères, et des logiciels installés à la demande dans l'espace du locataire, sans Internet et sans droits
d'administrateur. En construction : pas encore d'écran, relié à aucun espace du site.

| Fichier | Rôle |
|---|---|
| `applications.tsv` | La liste voulue, en français, par espace |
| `apps.nix`, `closure.py`, `catalogue.py` | Lisent licence, version, tailles et dépendances, puis écrivent `catalogue.json` |
| `depot.py` | La seule porte : paquets du catalogue uniquement, depuis `cache.nixos.org`, avec un quota par location |
| `gpubnb_apps.py` | Installe, annule, lance et retire dans l'espace ; la signature de l'éditeur des paquets est vérifiée |

Un logiciel n'est installable que si sa licence est libre, qu'une construction officielle existe et qu'aucun format à
redevance (H.264, H.265, AAC…) n'arrive avec lui. Sinon `catalogue.json` donne la raison.

État du 28 décembre 2026, sur 97 logiciels demandés : 35 installables, 32 libres mais avec un format à redevance (Blender,
GIMP, Firefox, Kdenlive…), 19 à intégrer (bibliothèques Python, serveurs), 6 sans construction officielle, 1 absent,
2 non libres (Steam, Android Studio), 2 préparés par le Host. La licence est celle déclarée par nixpkgs : ce n'est pas un avis juridique.

Essai réel sur le PC 1, dans un conteneur sans Internet, en lecture seule et sans privilège : radare2 installé en 5 s
(20 paquets, 25 Mo), lancé, puis retiré sans reste ; annulation en cours de route ; deux installations à la fois, logiciel
non approuvé et signature inconnue refusés.
