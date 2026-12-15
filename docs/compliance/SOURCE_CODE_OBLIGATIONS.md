# Obligations de code source

| Contexte | Composants sous copyleft | Obligation | État |
|---|---|---|---|
| Host Desktop (installateurs) | 5 crates MPL-2.0 : cssparser 0.36.0, cssparser-macros 0.6.1, dtoa-short 0.3.5, option-ext 0.2.0, selectors 0.36.1 | Notice et accès au source des fichiers MPL | Notices générées dans `apps/host-desktop/THIRD-PARTY-NOTICES.rust.txt`, désormais embarquées par l'installateur (`bundle.resources` de tauri.conf.json). La liste donne l'URL de l'archive crates.io vérifiée par somme de contrôle. Obligation remplie si GPUbnb ne modifie pas ces crates. |
| Host Desktop | XMRig 6.26.0 (GPL-3.0-or-later), téléchargé par l'application | Source correspondante et licence pour chaque binaire transmis | Non rempli : aucune archive source n'est conservée par GPUbnb. Sans objet de toute façon : XMRig est refusé (frais de donation). |
| GPUbnb OS (ISO) | Noyau Linux, systemd, coreutils, Docker Engine et paquets GPL/LGPL de Debian main | Source correspondante de chaque binaire GPL/LGPL distribué, au moment de la distribution ou par offre écrite | **Non rempli.** L'ISO est construite sans image source. Correctif : `lb config --source true --source-images iso`, ou archive des paquets source Debian exacts (snapshot.debian.org) publiée avec chaque ISO. Les notices sont présentes : `/usr/share/doc/*/copyright`, vérifié par `os-sbom-compare.mjs`. |
| Images Workspace distribuées | Paquets GPL des images (Debian/Ubuntu, conda-forge) | Source correspondante | Non rempli pour toutes les images ; les images sont refusées ou inconnues pour d'autres raisons (WORKSPACE_LICENSE_MATRIX.md). |
| API et passerelle de contrôle (services opérés) | aucune dépendance AGPL inventoriée | Offre de source réseau (AGPL) | Sans objet aujourd'hui ; la règle `network-source-offer` refuse tout composant AGPL servi sans offre. |
| Agent (PyPI chez le fournisseur) | certifi (MPL-2.0) | Aucune pour GPUbnb : `pip` télécharge l'archive depuis PyPI sur la machine du fournisseur | Rempli. GPUbnb ne redistribue pas les archives. |

Le garde (`scripts/zero-royalty.mjs`) applique ces règles. Un composant copyleft distribué sans archive source conservée reçoit `MISSING_SOURCE`. Un composant AGPL servi sans offre de source reçoit `MISSING_SOURCE:network-source-offer`.
